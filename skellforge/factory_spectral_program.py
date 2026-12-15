"""Original streaming spectral mask compiler and native FFT engine.

This research ABI is separate from time-domain capsules. A mask is a bounded
stateless equation evaluated per positive FFT bin; phase is preserved.
"""
from __future__ import annotations
import ast
import math
import re
import struct
import zlib
from .factory_signal_ir import compile_signal,RUNTIME

HEADER=struct.Struct('<8sIII4d')
SIZES=(512,1024,2048)
def compile_mask(source):
    if not isinstance(source,str) or len(source)>4096:raise ValueError('Invalid mask source')
    try:tree=ast.parse(source,mode='exec')
    except (SyntaxError,RecursionError) as exc:raise ValueError('Invalid spectral mask expression') from exc
    if len(tree.body)!=1 or not isinstance(tree.body[0],ast.Assign) or len(tree.body[0].targets)!=1 or not isinstance(tree.body[0].targets[0],ast.Name) or tree.body[0].targets[0].id!='out':
        raise ValueError('Expected one mask output equation')
    # f is physical frequency / 100000 Hz, m is coherent amplitude.
    # Reuse only the pure portion of the existing arithmetic compiler.
    class Map(ast.NodeTransformer):
        def visit_Name(self,node):
            if isinstance(node.ctx,ast.Load):
                if node.id=='f':node.id='x'
                elif node.id=='m':node.id='s0'
                elif node.id not in ('p0','p1','p2','p3','abs','min','max','sqrt','exp','tanh'):
                    raise ValueError('Unsupported spectral symbol '+node.id)
            return node
    tree=Map().visit(tree)
    program=compile_signal(ast.unparse(tree))
    return program

def capsule(source,defaults=(.5,)*4,size=1024):
    if type(size)!=int or size not in SIZES:raise ValueError('Unsupported FFT size')
    defaults=tuple(defaults)
    if len(defaults)!=4 or any(type(v) not in (float,int) or not math.isfinite(v) or not 0<=v<=1 for v in defaults):
        raise ValueError('Invalid normalized parameters')
    p=compile_mask(source)
    data=HEADER.pack(b'SKFSP001',size,4,len(p),*defaults)+p
    return data+struct.pack('<I',zlib.crc32(data)&0xffffffff)

NUMBER=r'([0-9]+(?:\.[0-9]+)?|\.[0-9]+)'
def design_spectral(prompt):
    """Strict offline description → adjustable spectral-bin equation."""
    if not isinstance(prompt,str) or len(prompt)>512:raise ValueError('Invalid spectral description')
    text=re.sub(r'\s+',' ',prompt.strip().lower())
    text=re.sub(r'^spectral:\s*','',text)
    m=re.fullmatch(r'(?:reduce|attenuate) frequencies (above|below) '+NUMBER+r' hz by '+NUMBER+r' db with '+NUMBER+r' hz transition',text)
    if m:
        direction,cut,db,width=m.groups();cut,db,width=map(float,(cut,db,width))
        if not 100<=cut<=20000 or not 0<=db<=48 or not 100<=width<=5000:raise ValueError('Frequency, reduction or transition out of range')
        edge='(f-(.001+.199*p0))' if direction=='above' else '((.001+.199*p0)-f)'
        source=f'out = 1-p3*min(1,max(0,{edge}/(.001+.049*p1)))*(1-exp(-5.52620422318571*p2))'
        defaults=((cut-100)/19900,(width-100)/4900,db/48,1.)
        labels=('Cutoff Hz','Transition Hz','Reduction dB','Wet')
    else:
        m=re.fullmatch(r'(?:reduce|attenuate) quiet spectral bins below '+NUMBER+r' amplitude by '+NUMBER+r' db',text)
        if not m:return design_spectral_intent(prompt)
        threshold,db=map(float,m.groups())
        if not .0001<=threshold<=.1 or not 0<=db<=48:raise ValueError('Threshold or reduction out of range')
        source='out = 1-p3*min(1,max(0,((.0001+.0999*p0)-m)/(.0001+.0999*p0)))*(1-exp(-5.52620422318571*p2))'
        defaults=((threshold-.0001)/.0999,0.,db/48,1.)
        labels=('Threshold','Reserved','Reduction dB','Wet')
    return {'source':source,'defaults':defaults,'labels':labels,'prompt':prompt}


# Independent intent clauses compile into one bounded, adjustable spectral
# program. This is an explicit offline vocabulary, not unrestricted NLP.
_INTENTS = {
    'rumble': (('remove rumble','reduce rumble','cut rumble','clean up low end'),
               'min(1,max(0,(.0014-f)/.0008))','Rumble reduction dB'),
    'mud': (('reduce muddiness','remove mud','clean up muddy vocals','reduce muddy lows'),
            'max(0,1-abs(f-.003)/.0022)','Mud reduction dB'),
    'harsh': (('tame harshness','tame harsh highs','reduce harshness','soften harsh highs'),
              'max(0,1-abs(f-.04)/.025)','Harshness reduction dB'),
    'sibilance': (('reduce sibilance','tame sibilance','de-ess vocals','soften s sounds'),
                  'max(0,1-abs(f-.075)/.035)','Sibilance reduction dB'),
    'quiet': (('reduce quiet spectral bins','reduce background noise','suppress quiet bins'),
              'min(1,max(0,(.015-m)/.015))','Quiet-bin reduction dB'),
}

def design_spectral_intent(prompt):
    """Translate one to three supported sound goals into a single mask.

    Strength controls span 0..24 dB; goal frequencies are documented defaults,
    not automatically inferred from a recording. The final control is wet mix.
    """
    if not isinstance(prompt,str) or not 1<=len(prompt)<=512:
        raise ValueError('Invalid spectral intent')
    text=re.sub(r'\s+',' ',prompt.strip().lower())
    text=re.sub(r'^spectral:\s*','',text)
    clauses=re.split(r'\s*,\s*(?:and\s+)?|\s+and\s+',text.rstrip('.'))
    if not 1<=len(clauses)<=3:
        raise ValueError('Use one to three distinct supported sound goals')
    found={}
    for clause in clauses:
        strength=.5
        for modifier,value in (('gently ',.25),('strongly ',.75)):
            if clause.startswith(modifier):
                strength=value;clause=clause[len(modifier):];break
        key=next((key for key,(aliases,_,_) in _INTENTS.items() if clause in aliases),None)
        if key is None or key in found:
            raise ValueError('Unsupported or repeated spectral goal: '+clause)
        found[key]=strength
    # Canonical order ensures equivalent descriptions create identical programs.
    goals=tuple(key for key in _INTENTS if key in found)
    terms=[];defaults=[0.]*3+[1.];labels=['Reserved']*3+['Wet']
    for i,key in enumerate(goals):
        _,shape,label=_INTENTS[key]
        # 24 dB maximum attenuation per goal, with continuous wet interpolation.
        terms.append(f'(1-({shape})*(1-exp(-2.763102111592855*p{i})))')
        defaults[i]=found[key];labels[i]=label
    source='out = 1-p3*(1-'+'*'.join(terms)+')'
    compile_mask(source)  # Fail closed if the generated program exceeds the IR.
    return {'source':source,'defaults':tuple(defaults),'labels':tuple(labels),
            'prompt':prompt,'goals':goals,'active_parameters':tuple(range(len(goals)))}

def optimize_spectral_intent(render,prompt,train,holdout,*,max_latency_ms,baseline_size=512):
    """Bounded native-render search; never use held-out audio to choose a winner.

    Each fixture is (sample_rate, input_samples, independent_target_samples).
    Only one selected configuration is compared with the original design on
    holdout. Returned acceptance is experimental, not a production promotion.
    """
    from itertools import product
    if type(max_latency_ms) not in (float,int) or not math.isfinite(max_latency_ms) or max_latency_ms<=0:
        raise ValueError('A finite positive latency budget in milliseconds is required')
    if type(baseline_size)!=int or baseline_size not in SIZES:
        raise ValueError('Unsupported baseline FFT size')
    design=design_spectral_intent(prompt)
    def fixtures(items):
        items=tuple(items)
        if not 1<=len(items)<=4:raise ValueError('Use one to four fixtures per split')
        checked=[]
        for rate,x,target in items:
            if not math.isfinite(rate) or not 8000<=rate<=192000 or not 1<=len(x)<=48000 or len(x)!=len(target):
                raise ValueError('Invalid optimization fixture')
            x,target=tuple(x),tuple(target)
            if any(not math.isfinite(v) or abs(v)>32 for seq in (x,target) for v in seq):
                raise ValueError('Invalid fixture samples')
            if not any(x):raise ValueError('Silent optimization input')
            checked.append((rate,x,target))
        return tuple(checked)
    train,holdout=fixtures(train),fixtures(holdout)
    if {x for _,x,_ in train}&{x for _,x,_ in holdout}:
        raise ValueError('Training and holdout must use distinct input audio')
    min_rate=min(rate for rate,_,_ in train+holdout)
    latency=lambda size:1000.*size/min_rate
    sizes=[size for size in SIZES if latency(size)<=max_latency_ms]
    if baseline_size not in sizes:
        raise ValueError('Baseline exceeds latency budget; choose a compatible baseline explicitly')
    defaults=design['defaults'];source=design['source']
    def score(size,params,data):
        blob=capsule(source,params,size)
        errors=[]
        for rate,x,target in data:
            y=render(blob,rate,list(x)+[0.]*size)
            if len(y)!=len(x)+size or any(not math.isfinite(v) or abs(v)>32 for v in y):
                raise ValueError('Invalid native spectral render')
            denominator=max(math.fsum(v*v for v in target),1e-6*math.fsum(v*v for v in x),1e-30)
            errors.append(math.sqrt(math.fsum((a-b)**2 for a,b in zip(y[size:],target))/denominator))
        return max(errors)
    axes=[tuple(sorted({max(0.,min(1.,defaults[i]*k)) for k in (.5,1.,1.5)}))
          for i in design['active_parameters']]
    rows=[]
    for size in sizes:
        for values in product(*axes):
            params=list(defaults)
            for i,value in zip(design['active_parameters'],values):params[i]=value
            params=tuple(params)
            rows.append((score(size,params,train),size,params))
    # Deterministic tie break: retain baseline on equal error, otherwise prefer
    # lower latency, then smallest parameter displacement.
    best=min(rows,key=lambda row:(row[0],(row[1],row[2])!=(baseline_size,defaults),
                                  row[1],sum(abs(a-b) for a,b in zip(row[2],defaults)),row[2]))
    train_error,size,params=best
    baseline_error=score(baseline_size,defaults,holdout)
    candidate_error=baseline_error if (size,params)==(baseline_size,defaults) else score(size,params,holdout)
    promoted=(size,params)!=(baseline_size,defaults) and candidate_error<.95*baseline_error
    accepted_size,accepted_params=(size,params) if promoted else (baseline_size,defaults)
    return {'design':design,'candidate_count':len(rows),'training':rows,
            'selected_size':size,'selected_defaults':params,'selected_train_error':train_error,
            'baseline_holdout_error':baseline_error,'candidate_holdout_error':candidate_error,
            'accepted_holdout_error':candidate_error if promoted else baseline_error,
            'accepted_size':accepted_size,'accepted_defaults':accepted_params,
            'latency_samples':accepted_size,'worst_case_latency_ms':latency(accepted_size),
            'promoted':promoted,'listening_verified':False,'release_qualified':False}

NATIVE=r'''
#include <complex>
namespace spectral {
using Complex=std::complex<double>;
constexpr double pi=3.1415926535897932384626433832795;
struct Channel {
    std::vector<double> input,output;
    std::vector<Complex> bins;
};
struct Engine{
    unsigned n=0,hop=0,cursor=0,phase=0;
    double rate=0.,amplitude=0.;
    Program mask;
    std::vector<double> window,gains;
    bool magnitudeDependent=false,dirty=true;
    std::vector<unsigned> reversal;
    std::vector<Complex> roots;
    std::array<Channel,2> channels;
    void prepare(unsigned size,double sr){
        n=size;hop=n/4;rate=sr;
        window.resize(n);reversal.resize(n);roots.resize(n/2);gains.resize(n/2+1);
        for(unsigned i=0;i<mask.n;++i)if(mask.code[i].op==3)magnitudeDependent=true;
        updateGains();
        double sum=0.;
        for(unsigned i=0;i<n;++i){
            window[i]=std::sqrt(.5-.5*std::cos(2.*pi*i/n));sum+=window[i];
            unsigned r=0,v=i;for(unsigned b=n;b>1;b>>=1){r=(r<<1)|(v&1);v>>=1;}reversal[i]=r;
        }
        amplitude=2./sum;
        for(unsigned i=0;i<n/2;++i){double a=-2.*pi*i/n;roots[i]={std::cos(a),std::sin(a)};}
        for(auto& c:channels){c.input.assign(n,0.);c.output.assign(n,0.);c.bins.assign(n,{});}
    }
    void fft(std::vector<Complex>& b,bool inverse)noexcept{
        for(unsigned i=0;i<n;++i)if(reversal[i]>i)std::swap(b[i],b[reversal[i]]);
        for(unsigned width=2;width<=n;width*=2){
            const unsigned half=width/2,step=n/width;
            for(unsigned i=0;i<n;i+=width)for(unsigned k=0;k<half;++k){
                const auto root=roots[k*step];const auto q=b[i+k+half]*(inverse?std::conj(root):root);
                const auto a=b[i+k];b[i+k]=a+q;b[i+k+half]=a-q;
            }
        }
    }
    void updateGains()noexcept{
        if(!dirty||magnitudeDependent)return;
        for(unsigned k=0;k<=n/2;++k){
            const double f=(double(k)*rate/n)*.00001;
            gains[k]=std::clamp(tick(mask,f,0),0.,2.);
        }
        dirty=false;
    }
    void frame(Channel& c)noexcept{
        // cursor points to the oldest input and next output sample.
        for(unsigned i=0;i<n;++i)c.bins[i]={c.input[(cursor+i)%n]*window[i],0.};
        fft(c.bins,false);
#ifndef FORGE_SPECTRAL_NO_CACHE
        updateGains();
#endif
        for(unsigned k=0;k<=n/2;++k){
            double gain;
#ifndef FORGE_SPECTRAL_NO_CACHE
            if(!magnitudeDependent)gain=gains[k];
            else
#endif
            {
                mask.states[0][0]=clean(std::abs(c.bins[k])*amplitude);
                const double f=(double(k)*rate/n)*.00001;
                gain=std::clamp(tick(mask,f,0),0.,2.);
            }
            c.bins[k]*=gain;
            if(k&&k<n/2)c.bins[n-k]=std::conj(c.bins[k]);
        }
        fft(c.bins,true);
        // sqrt-Hann analysis/synthesis, 75% overlap, exact COLA normalization.
        for(unsigned i=0;i<n;++i)c.output[(cursor+i)%n]+=c.bins[i].real()*window[i]*(.5/n);
    }
    template<class T> void render(const T*const* in,T*const* out,std::size_t frames)noexcept{
        for(std::size_t i=0;i<frames;++i){
            const double a=clean(in[0][i]),b=clean(in[1][i]);
            out[0][i]=static_cast<T>(clean(channels[0].output[cursor]));
            out[1][i]=static_cast<T>(clean(channels[1].output[cursor]));
            channels[0].output[cursor]=channels[1].output[cursor]=0.;
            channels[0].input[cursor]=a;channels[1].input[cursor]=b;
            if(++cursor==n)cursor=0;
            if(++phase==hop){phase=0;frame(channels[0]);frame(channels[1]);}
        }
    }
};
template<class T> int process(void* h,const T*const* in,T*const* out,std::size_t n)noexcept{
    if(!h||n>1048576)return 0;
    if(!n)return 1;
    if(!in||!out||!in[0]||!in[1]||!out[0]||!out[1]||out[0]==out[1]||out[0]==in[1]||out[1]==in[0])return 0;
    static_cast<Engine*>(h)->render(in,out,n);return 1;
}
}
extern "C" void* forge_spectral_create(double rate,const unsigned char* p,std::size_t n)noexcept{
    using namespace spectral;
    constexpr unsigned prefix=52;
    if(!p||n<prefix+32+4||n>prefix+16+12*96+8||!std::isfinite(rate)||rate<8000.||rate>192000.||
        std::memcmp(p,"SKFSP001",8)||crc(p,n-4)!=u32(p+n-4)||u32(p+12)!=4||u32(p+16)!=n-prefix-4)return nullptr;
    const auto size=u32(p+8);
    if(size!=512&&size!=1024&&size!=2048)return nullptr;
    try{
        std::unique_ptr<Engine> e(new Engine);
        if(!decode(e->mask,p+prefix,n-prefix-4))return nullptr;
        for(auto a:e->mask.updates)if(a!=no)return nullptr;
        for(unsigned i=0;i<e->mask.n;++i){const auto& r=e->mask.code[i];if(r.op==14||r.op>=16||(r.op==3&&r.slot!=0))return nullptr;}
        for(unsigned i=0;i<4;++i){const double v=f64(p+20+i*8);if(!std::isfinite(v)||v<0.||v>1.)return nullptr;e->mask.params[i]=v;}
        refresh(e->mask);e->prepare(size,rate);return e.release();
    }catch(...){return nullptr;}
}
extern "C" void forge_spectral_destroy(void* h)noexcept{delete static_cast<spectral::Engine*>(h);}
extern "C" unsigned forge_spectral_latency(void* h)noexcept{return h?static_cast<spectral::Engine*>(h)->n:0;}
extern "C" int forge_spectral_set(void* h,unsigned i,double v)noexcept{
    if(!h||i>=4||!std::isfinite(v)||v<0.||v>1.)return 0;
    auto& e=*static_cast<spectral::Engine*>(h);auto& m=e.mask;
    if(m.params[i]!=v){m.params[i]=v;refresh(m);e.dirty=true;}return 1;
}
extern "C" int forge_spectral_process32(void* h,const float*const* i,float*const* o,std::size_t n)noexcept{return spectral::process(h,i,o,n);}
extern "C" int forge_spectral_process64(void* h,const double*const* i,double*const* o,std::size_t n)noexcept{return spectral::process(h,i,o,n);}
'''
def emit(folder):
    from pathlib import Path
    folder=Path(folder);folder.mkdir()
    (folder/'spectral.cpp').write_text('#include <memory>\n'+RUNTIME+NATIVE,encoding='utf-8')
    (folder/'spectral.def').write_text('EXPORTS\n'+''.join('    forge_spectral_'+s+'\n' for s in ('create','destroy','latency','set','process32','process64')),encoding='ascii')
    (folder/'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.20)\nproject(ForgeSpectral LANGUAGES CXX)\nadd_library(forge-spectral SHARED spectral.cpp)\ntarget_compile_features(forge-spectral PRIVATE cxx_std_17)\nif(MSVC)\n target_sources(forge-spectral PRIVATE spectral.def)\n target_compile_options(forge-spectral PRIVATE /O2 /fp:strict)\nelse()\n target_compile_options(forge-spectral PRIVATE -O3 -fno-fast-math -ffp-contract=off)\nendif()\n',encoding='utf-8')

def choose_resolution(render,source,defaults,train,holdout,*,max_latency=2048):
    """Select once on training, then independently gate the chosen resolution.

    Fixtures are (rate,input,target) triples; targets must already describe
    the desired output, not the candidate's own generated audio.
    """
    def score(size,fixtures):
        errors=[]
        for rate,x,target in fixtures:
            if len(x)!=len(target) or not len(x) or len(x)>192000 or not math.isfinite(rate) or not 8000<=rate<=192000:raise ValueError('Invalid target fixture')
            if not all(math.isfinite(v) and abs(v)<=32 for seq in (x,target) for v in seq):raise ValueError('Invalid target samples')
            y=render(capsule(source,defaults,size),rate,list(x)+[0.]*size)
            if len(y)!=len(x)+size or not all(math.isfinite(v) for v in y):raise ValueError('Invalid native render')
            errors.append(math.sqrt(sum((a-b)**2 for a,b in zip(y[size:],target))/max(1e-30,sum(v*v for v in target))))
        return max(errors)
    train,holdout=tuple(train),tuple(holdout)
    if not 1<=len(train)<=8 or not 1<=len(holdout)<=8:raise ValueError('Use one to eight fixtures per split')
    if not train or not holdout:raise ValueError('Training and holdout required')
    sizes=[n for n in SIZES if n<=max_latency]
    if not sizes:raise ValueError('Latency budget too small')
    rows=[{'size':n,'train_relative_rms':score(n,train)} for n in sizes]
    best=min(rows,key=lambda r:(r['train_relative_rms'],r['size']))
    candidate=best['size'];test=score(candidate,holdout);baseline=score(sizes[0],holdout)
    promoted=candidate!=sizes[0] and test<baseline*.95
    accepted=candidate if promoted else sizes[0]
    return {'training':rows,'selected_size':candidate,'accepted_size':accepted,'holdout_relative_rms':test,'baseline_holdout_relative_rms':baseline,
            'promoted':promoted,'latency_samples':accepted,
            'listening_verified':False,'release_qualified':False}
