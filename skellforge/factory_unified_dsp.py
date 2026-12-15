"""Native stereo graph capsules combining the existing signal and spectral IR.

Serial chains and latency-compensated parallel dry paths, offline compilation,
bounded prepared buffers, stable stage identifiers, no graph edits in render.
"""
from __future__ import annotations
from dataclasses import dataclass
import hashlib
import itertools
import math
import re
import struct
import zlib
from .factory_signal_ir import compile_signal, RUNTIME
from .factory_spectral_program import capsule as spectral_capsule, design_spectral, NATIVE as FFT
from .factory_signal_design import design as signal_design

@dataclass(frozen=True)
class Stage:
    key: str
    kind: str
    source: str
    defaults: tuple=(0.,0.,0.,0.)
    size: int=512
    wet: float=1.

def compile_graph(stages):
    stages=tuple(stages)
    if not 1<=len(stages)<=8:raise ValueError('Use one to eight stages')
    if any(not isinstance(s,Stage) or not isinstance(s.key,str) or not re.fullmatch('[a-z][a-z0-9_]{0,31}',s.key) for s in stages):
        raise ValueError('Invalid stable stage identifier')
    if len({s.key for s in stages})!=len(stages):raise ValueError('Duplicate stage identifier')
    # Stable control IDs depend on the explicit stage key, never its position.
    controls=[];ids=set();parts=[];latency=0
    for s in stages:
        p=tuple(s.defaults)
        if len(p)!=4 or any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1 for v in p):
            raise ValueError('Invalid normalized defaults')
        if type(s.wet) not in (int,float) or not math.isfinite(s.wet) or not 0<=s.wet<=1:
            raise ValueError('Invalid stage wet mix')
        if s.kind=='signal':
            blob=compile_signal(s.source);kind=1;n=0
        elif s.kind=='spectral':
            blob=spectral_capsule(s.source,p,s.size);kind=2;n=s.size
        else:raise ValueError('Unknown stage kind')
        latency+=n
        parts.append(struct.pack('<II5d',kind,len(blob),*p,s.wet)+blob)
        for i in range(5):
            name=s.key+'.'+('wet' if i==4 else 'p'+str(i))
            pid=int.from_bytes(hashlib.sha256(name.encode('ascii')).digest()[:4],'little')&0x7fffffff
            if pid in ids:raise ValueError('Parameter ID collision')
            ids.add(pid);controls.append({'key':name,'id':pid,'stage':s.key,'slot':i,
                                           'default':s.wet if i==4 else p[i]})
    data=struct.pack('<8sI',b'SKFUG001',len(stages))+b''.join(parts)
    data+=struct.pack('<I',zlib.crc32(data)&0xffffffff)
    return {'capsule':data,'sha256':hashlib.sha256(data).hexdigest(),'latency_samples':latency,
            'controls':controls,'stages':stages}

def design_graph(description,*,size=512):
    """Explicit offline clauses, not unrestricted natural language."""
    if not isinstance(description,str) or not 1<=len(description)<=4096:
        raise ValueError('Invalid graph description')
    clauses=re.split(r'\s*;\s*',description.strip())
    stages=[]
    for i,clause in enumerate(clauses):
        prefix,sep,text=clause.partition(':')
        if not sep:raise ValueError('Use spectral: or signal: before each stage')
        kind=prefix.strip().lower()
        if kind=='spectral':
            d=design_spectral(text.strip())
            stages.append(Stage('stage_'+str(i+1),kind,d['source'],d['defaults'],size))
        elif kind=='signal':
            d=signal_design(text.strip())
            stages.append(Stage('stage_'+str(i+1),kind,d.source,d.defaults))
        else:raise ValueError('Unsupported graph domain')
    return compile_graph(stages)

def battle_graph(render,stages,train,holdout,*,max_latency_ms):
    """Compare complete native chain orderings and FFT resolutions.

    Baseline is the supplied graph; all training candidates are evaluated
    before a single holdout comparison. Max eight stages, but order search
    restricted to at most three to bound cost. Controls travel with stages.
    """
    stages=tuple(stages)
    if not 1<=len(stages)<=3:raise ValueError('Battle supports one to three stages')
    if type(max_latency_ms) not in (int,float) or not math.isfinite(max_latency_ms) or max_latency_ms<=0:
        raise ValueError('Invalid latency budget')
    def check(items):
        out=[]
        for rate,x,y in items:
            if not math.isfinite(rate) or not 8000<=rate<=192000 or not 16<=len(x)<=48000 or len(x)!=len(y):
                raise ValueError('Invalid fixture')
            x,y=tuple(x),tuple(y)
            if not any(x) or any(not math.isfinite(v) or abs(v)>32 for v in x+y):raise ValueError('Invalid audio')
            out.append((rate,x,y))
            if len(out)>4:raise ValueError('Too many fixtures')
        if not out:raise ValueError('Empty fixture split')
        return out
    train,holdout=check(train),check(holdout)
    if {x for _,x,_ in train}&{x for _,x,_ in holdout}:raise ValueError('Reused input')
    min_rate=min(r for r,_,_ in train+holdout)
    def score(graph,fixtures):
        n=graph['latency_samples'];errors=[]
        for rate,x,y in fixtures:
            a=render(graph['capsule'],rate,list(x)+[0.]*n)
            if len(a)!=len(x)+n or any(not math.isfinite(v) or abs(v)>32 for v in a):
                raise ValueError('Invalid native graph render')
            den=max(math.fsum(v*v for v in y),1e-6*math.fsum(v*v for v in x),1e-30)
            errors.append(math.sqrt(math.fsum((u-v)**2 for u,v in zip(a[n:],y))/den))
        return tuple(errors)
    baseline=compile_graph(stages)
    if 1000*baseline['latency_samples']/min_rate>max_latency_ms:raise ValueError('Baseline exceeds budget')
    rows=[];seen=set()
    from dataclasses import replace
    def add(g):
        if g['sha256'] in seen or 1000*g['latency_samples']/min_rate>max_latency_ms:return
        seen.add(g['sha256']);rows.append((g,score(g,train)))
    add(baseline)
    for order in itertools.permutations(stages):
        for sizes in itertools.product(*[(512,1024,2048) if s.kind=='spectral' else (s.size,) for s in order]):
            add(compile_graph(replace(s,size=n) for s,n in zip(order,sizes)))
    best=min(rows,key=lambda row:(max(row[1]),row[0]['sha256']!=baseline['sha256'],
                                   row[0]['latency_samples'],row[0]['sha256']))[0]
    old=score(baseline,holdout);new=old if best['sha256']==baseline['sha256'] else score(best,holdout)
    accepted=best['sha256']!=baseline['sha256'] and max(new)<.95*max(old) and all(b<=a+1e-9 for a,b in zip(old,new))
    return {'baseline':baseline,'selected':best,'accepted':best if accepted else baseline,
            'baseline_holdout_errors':old,'candidate_holdout_errors':new,
            'accepted_holdout_errors':new if accepted else old,'promoted':accepted,
            'candidate_count':len(rows),'trials':[(g['sha256'],e) for g,e in rows],
            'listening_verified':False,'release_qualified':False}

GRAPH=r'''
namespace unified {
struct Stage {
    unsigned kind=0,latency=0;
    void* handle=nullptr;
    double wet=1.;
    std::array<std::vector<double>,2> dry;
    unsigned cursor=0;
    Stage()=default;
    Stage(const Stage&)=delete;
    Stage& operator=(const Stage&)=delete;
    ~Stage(){if(kind==1)forge_signal_destroy(handle);else if(kind==2)forge_spectral_destroy(handle);}
};
struct Graph {
    std::array<Stage,8> stages;
    unsigned count=0,latency=0,capacity=0;
    std::array<std::vector<double>,2> scratch;
};
}
extern "C" void* forge_graph_create(double rate,unsigned capacity,const unsigned char* p,std::size_t n)noexcept{
    using namespace unified;
    if(!p||n<16||n>16384||!std::isfinite(rate)||rate<8000||rate>192000||
       !capacity||capacity>8192||std::memcmp(p,"SKFUG001",8)||crc(p,n-4)!=u32(p+n-4))return nullptr;
    const unsigned count=u32(p+8);if(!count||count>8)return nullptr;
    try{
        std::unique_ptr<Graph> g(new Graph);g->count=count;g->capacity=capacity;
        std::size_t offset=12;
        for(unsigned j=0;j<count;++j){
            if(offset>n-4||n-4-offset<48)return nullptr;
            auto& s=g->stages[j];s.kind=u32(p+offset);const auto bytes=u32(p+offset+4);
            if((s.kind!=1&&s.kind!=2)||bytes>n-4-offset-48)return nullptr;
            std::array<double,5> values{};
            for(unsigned i=0;i<5;++i){
                values[i]=f64(p+offset+8+8*i);
                if(!std::isfinite(values[i])||values[i]<0||values[i]>1)return nullptr;
            }
            s.wet=values[4];const auto* blob=p+offset+48;
            s.handle=s.kind==1?forge_signal_create_at_rate(rate,blob,bytes):forge_spectral_create(rate,blob,bytes);
            if(!s.handle)return nullptr;
            for(unsigned i=0;i<4;++i){
                if(!(s.kind==1?forge_signal_set(s.handle,i,values[i]):forge_spectral_set(s.handle,i,values[i])))return nullptr;
            }
            if(s.kind==2)s.latency=forge_spectral_latency(s.handle);
            g->latency+=s.latency;
            for(auto& x:s.dry)x.assign(s.latency,0.);
            offset+=48+bytes;
        }
        if(offset!=n-4)return nullptr;
        for(auto& x:g->scratch)x.resize(capacity);
        return g.release();
    }catch(...){return nullptr;}
}
extern "C" void forge_graph_destroy(void* h)noexcept{delete static_cast<unified::Graph*>(h);}
extern "C" unsigned forge_graph_latency(void* h)noexcept{return h?static_cast<unified::Graph*>(h)->latency:0;}
extern "C" int forge_graph_set(void* h,unsigned stage,unsigned slot,double v)noexcept{
    if(!h||!std::isfinite(v)||v<0||v>1||slot>4)return 0;
    auto& g=*static_cast<unified::Graph*>(h);if(stage>=g.count)return 0;
    auto& s=g.stages[stage];
    if(slot==4){s.wet=v;return 1;}
    return s.kind==1?forge_signal_set(s.handle,slot,v):forge_spectral_set(s.handle,slot,v);
}
namespace unified {
template<class T> int render(void* h,const T*const* in,T*const* out,std::size_t n)noexcept{
    if(!h)return 0;
    auto& g=*static_cast<Graph*>(h);
    if(n>g.capacity)return 0;if(!n)return 1;
    if(!in||!out||!in[0]||!in[1]||!out[0]||!out[1]||
        out[0]==out[1]||out[0]==in[1]||out[1]==in[0])return 0;
    double* buf[2]={g.scratch[0].data(),g.scratch[1].data()};
    for(unsigned ch=0;ch<2;++ch)for(std::size_t i=0;i<n;++i)buf[ch][i]=clean(in[ch][i]);
    for(unsigned j=0;j<g.count;++j){
        auto& s=g.stages[j];
        // One native sample at a time only for parallel wet/dry alignment.
        // Full wet path uses a whole-span call but still updates the dry ring
        // so later wet changes remain time aligned.
        if(s.wet==1.){
            if(s.latency)for(std::size_t i=0;i<n;++i){
                for(unsigned ch=0;ch<2;++ch)s.dry[ch][s.cursor]=buf[ch][i];
                if(++s.cursor==s.latency)s.cursor=0;
            }
            const double* input[2]={buf[0],buf[1]};
            if(s.kind==1)forge_signal_process64(s.handle,input,buf,n);
            else forge_spectral_process64(s.handle,input,buf,n);
        }else{
            for(std::size_t i=0;i<n;++i){
                double dry[2]={buf[0][i],buf[1][i]};
                if(s.latency){
                    for(unsigned ch=0;ch<2;++ch){const double a=s.dry[ch][s.cursor];s.dry[ch][s.cursor]=dry[ch];dry[ch]=a;}
                    if(++s.cursor==s.latency)s.cursor=0;
                }
                const double* input[2]={buf[0]+i,buf[1]+i};double* output[2]={buf[0]+i,buf[1]+i};
                if(s.kind==1)forge_signal_process64(s.handle,input,output,1);
                else forge_spectral_process64(s.handle,input,output,1);
                for(unsigned ch=0;ch<2;++ch)buf[ch][i]=clean(dry[ch]*(1-s.wet)+buf[ch][i]*s.wet);
            }
        }
    }
    for(unsigned ch=0;ch<2;++ch)for(std::size_t i=0;i<n;++i)out[ch][i]=static_cast<T>(buf[ch][i]);
    return 1;
}
}
extern "C" int forge_graph_process32(void* h,const float*const* in,float*const* out,std::size_t n)noexcept{return unified::render(h,in,out,n);}
extern "C" int forge_graph_process64(void* h,const double*const* in,double*const* out,std::size_t n)noexcept{return unified::render(h,in,out,n);}
'''
def emit(folder):
    from pathlib import Path
    p=Path(folder);p.mkdir()
    (p/'unified.cpp').write_text('#include <memory>\n'+RUNTIME+FFT+GRAPH,encoding='utf-8')
    (p/'unified.def').write_text('EXPORTS\n'+''.join('    forge_graph_'+s+'\n' for s in ('create','destroy','latency','set','process32','process64')),encoding='ascii')
    (p/'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.20)\nproject(ForgeUnified LANGUAGES CXX)\nadd_library(forge-unified SHARED unified.cpp)\ntarget_compile_features(forge-unified PRIVATE cxx_std_17)\nif(MSVC)\n target_sources(forge-unified PRIVATE unified.def)\n target_compile_options(forge-unified PRIVATE /O2 /fp:strict)\nelse()\n target_compile_options(forge-unified PRIVATE -O3 -fno-fast-math -ffp-contract=off)\nendif()\n',encoding='utf-8')
