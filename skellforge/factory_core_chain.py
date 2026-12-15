"""Opt-in frame-chain generator using existing, pinned SkellCore engines.

Unlike the channel-local graph ABI, this chain processes stereo frames together
for linked dynamics, stereo reverb and pitch correction. It is a portable
component integration checkpoint, not a new production VST3 wrapper.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import pathlib
from .factory_identity import canonical_uuid, class_ids, parameter_id
from .factory_v2 import token

CORE_REV = '6d3fd06b82225ab8f831510b7e46e7349526bcc6'
FLANG_REV = '029d888a9efc80ddb1653b7d8053ae5d45fb8fdb'
# Physical min/max/default/unit. No unsupported controls are advertised.
COMPONENTS = {
    'gain': {'db': (-60.,24.,0.,'dB')},
    'compressor': {'amount': (0.,1.,.5,'ratio'), 'attack': (1.,100.,8.,'ms'),
                   'release': (20.,1000.,110.,'ms'), 'threshold': (-60.,-3.,-26.,'dB'),
                   'ratio': (1.,20.,3.6,'x')},
    'low-shelf': {'frequency': (20.,2000.,115.,'Hz'), 'db': (-12.,12.,0.,'dB')},
    'high-shelf': {'frequency': (1000.,20000.,8200.,'Hz'), 'db': (-12.,12.,0.,'dB')},
    'reverb': {'decay': (.15,20.,2.5,'s'), 'damping': (0.,.98,.3,'ratio'), 'mix': (0.,1.,.25,'ratio')},
    'delay': {'time': (10.,1000.,200.,'ms'), 'feedback': (-.8,.8,.25,'ratio'), 'mix': (0.,1.,.3,'ratio')},
    'chorus': {'speed': (.04,5.12,.4,'Hz'), 'depth': (0.,1.,.45,'ratio'),
               'spread': (0.,1.,.5,'ratio'), 'mix': (0.,1.,.35,'ratio')},
    'pitch': {'speed': (0.,200.,25.,'ms'), 'amount': (0.,1.,1.,'ratio'), 'mix': (0.,1.,1.,'ratio')},
}
# Attack/release are creation-time settings: the existing compressor prepare()
# resets state. Do not pretend they are live automation controls.
FIXED = {'compressor': {'attack','release'}}
ADAPTERS = r'''
#include <SkellCore/Core.h>
#include <SkellCore/backends/master/MasteringEngine.h>
#include <SkellCore/backends/SkellyTuneBackend.h>
#include <FlangDSP.h>
#include <array>
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <new>
using Frame=std::array<double,2>;
using Smooth=skellcore::master::detail::Smoother;
inline double clean(double v) noexcept {
    return std::isfinite(v)&&std::abs(v)>=1e-30?v:0.;
}
inline float narrow(double v) noexcept {
    return std::isfinite(v)&&std::abs(v)<=std::numeric_limits<float>::max()?static_cast<float>(v):0.f;
}
struct Gain {
    Smooth amp;
    void prepare(double r,double db) noexcept {amp.prepare(r,15.,std::pow(10.,db/20.));}
    void db(double v) noexcept {amp.setTarget(std::pow(10.,v/20.));}
    Frame process(Frame f) noexcept {const auto g=amp.next();return {f[0]*g,f[1]*g};}
};
struct Compressor {
    skellcore::master::detail::Compressor engine;
    Smooth strength,thresholdDb,ratioValue;
    void prepare(double r,double amount,double attack,double release,double threshold,double ratio) noexcept {
        engine.prepare(r,attack,release);
        strength.prepare(r,15.,amount);thresholdDb.prepare(r,15.,threshold);ratioValue.prepare(r,15.,ratio);
    }
    void amount(double v) noexcept {strength.setTarget(v);}
    void threshold(double v) noexcept {thresholdDb.setTarget(v);}
    void ratio(double v) noexcept {ratioValue.setTarget(v);}
    Frame process(Frame f) noexcept {
        const auto g=engine.next(std::max(std::abs(f[0]),std::abs(f[1])),strength.next(),thresholdDb.next(),ratioValue.next());
        return {f[0]*g,f[1]*g};
    }
};
template<bool High> struct Shelf {
    std::array<skellcore::master::detail::Biquad,2> filters;
    Smooth hz,gain; double rate=48000.,lastHz=0.,lastGain=0.;unsigned tick=0;
    void prepare(double r,double f,double db) noexcept {
        rate=r;hz.prepare(r,20.,f);gain.prepare(r,20.,db);update(f,db);
    }
    void frequency(double v) noexcept {hz.setTarget(v);}
    void db(double v) noexcept {gain.setTarget(v);}
    void update(double f,double db) noexcept {
        for(auto& b:filters)b.setShelf(rate,f,db,High);
        lastHz=f;lastGain=db;
    }
    Frame process(Frame f) noexcept {
        const double nextHz=hz.next(),nextGain=gain.next();
        if((tick++&15u)==0u&&(std::abs(nextHz-lastHz)>1e-6||std::abs(nextGain-lastGain)>1e-8))update(nextHz,nextGain);
        return {filters[0].process(f[0]),filters[1].process(f[1])};
    }
};
struct Reverb {
    skellcore::FDNReverb engine;
    Smooth wet;float decayValue=2.5f,dampingValue=.3f;
    void prepare(double rate,double decay,double damping,double mix) {
        engine.prepare(rate);wet.prepare(rate,20.,mix);
        decayValue=static_cast<float>(decay);dampingValue=static_cast<float>(damping);
        engine.setParameters(decayValue,dampingValue,1.f);
    }
    void decay(double v) noexcept {decayValue=static_cast<float>(v);engine.setParameters(decayValue,dampingValue,1.f);}
    void damping(double v) noexcept {dampingValue=static_cast<float>(v);engine.setParameters(decayValue,dampingValue,1.f);}
    void mix(double v) noexcept {wet.setTarget(v);}
    Frame process(Frame f) noexcept {
        const auto y=engine.processFrame(narrow(f[0]),narrow(f[1]));const double w=wet.next();
        return {f[0]+w*(y[0]-f[0]),f[1]+w*(y[1]-f[1])};
    }
};
// Uses the existing fractional-delay primitive, not the private Skellay DSP.
struct Echo {
    std::array<skellflang::Delay,2> lines;
    Smooth delaySamples,fb,wet;double rate=48000.;
    void prepare(double r,double time,double feedback,double mix){
        rate=r;for(auto& line:lines)line.prepare(r,1.001);
        delaySamples.prepare(r,20.,time*r*.001);fb.prepare(r,15.,feedback);wet.prepare(r,15.,mix);
    }
    void time(double v)noexcept{delaySamples.setTarget(v*rate*.001);}
    void feedback(double v)noexcept{fb.setTarget(v);}
    void mix(double v)noexcept{wet.setTarget(v);}
    Frame process(Frame f)noexcept{
        const double lag=delaySamples.next(),g=fb.next(),w=wet.next();
        for(unsigned c=0;c<2;++c){
            const double delayed=lines[c].read(lag);
            lines[c].write(narrow(f[c]+g*delayed));
            f[c]+=w*(delayed-f[c]);
        }
        return f;
    }
};
// Exact existing SkellFlang chorus engine; no duplicate modulation algorithm.
// EngineBank prepares all its modes. Memory optimization is a separate gate.
struct Chorus {
    skellflang::EngineBank engine;
    skellflang::ControlSmoother smoother;
    skellflang::Controls target;
    Smooth wet;
    void prepare(double r,double speed,double depth,double spread,double mix){
        engine.prepare(r);smoother.prepare(r);wet.prepare(r,15.,mix);
        target.mode=0;target.order=3;target.feedback=0.f;target.cross=0.f;
        this->speed(speed);this->depth(depth);this->spread(spread);
        (void)smoother.next(target);
    }
    void speed(double v)noexcept{target.speed=static_cast<float>(std::clamp(std::log2(v/.04)/7.,0.,1.));}
    void depth(double v)noexcept{target.depth=static_cast<float>(v);}
    void spread(double v)noexcept{target.spread=static_cast<float>(v);}
    void mix(double v)noexcept{wet.setTarget(v);}
    Frame process(Frame f)noexcept{
        const auto control=smoother.next(target);
        const auto y=engine.process(0,narrow(f[0]),narrow(f[1]),control);
        const double w=wet.next();return {f[0]+w*(y[0]-f[0]),f[1]+w*(y[1]-f[1])};
    }
};
struct Pitch {
    skellcore::backends::SkellyTuneBackend engine;
    skelly::Parameters p{};
    void prepare(double rate,double speed,double amount,double mix) {
        p.speedMs=static_cast<float>(speed);p.amount=static_cast<float>(amount);p.mix=static_cast<float>(mix);
        engine.setParameters(p);engine.prepare(rate,2);
    }
    void speed(double v) noexcept {p.speedMs=static_cast<float>(v);engine.setParameters(p);}
    void amount(double v) noexcept {p.amount=static_cast<float>(v);engine.setParameters(p);}
    void mix(double v) noexcept {p.mix=static_cast<float>(v);engine.setParameters(p);}
    unsigned latency() const noexcept {return static_cast<unsigned>(engine.latencySamples());}
    Frame process(Frame f) noexcept {
        float in[2]{narrow(f[0]),narrow(f[1])},out[2]{};
        engine.processFrame(in,out,2);return {out[0],out[1]};
    }
};
'''
TYPES = {'gain':'Gain','compressor':'Compressor','low-shelf':'Shelf<false>',
         'high-shelf':'Shelf<true>','reverb':'Reverb','delay':'Echo','chorus':'Chorus','pitch':'Pitch'}


def generate(spec):
    if not isinstance(spec,dict) or set(spec)!={'schema','product_uuid','variant','chain'} or type(spec['schema']) is not int or spec['schema']!=1:
        raise ValueError('Expected core chain schema 1')
    product=canonical_uuid(spec['product_uuid']); variant=token(spec['variant'])
    chain=spec['chain']
    if not isinstance(chain,list) or not 1<=len(chain)<=8:
        raise ValueError('Chain requires 1..8 stereo components')
    if sum(isinstance(n,dict) and n.get('kind')=='pitch' for n in chain)>1:
        raise ValueError('Only one serial pitch backend is supported')
    names=set();ids=set();params=[];static=[];members=[];setup=[];process=[];cases=[];latency=[]
    for i,node in enumerate(chain):
        if not isinstance(node,dict) or set(node)!={'id','kind','values'}:
            raise ValueError('Invalid component')
        key=token(node['id']);kind=token(node['kind'])
        if key in names or kind not in COMPONENTS or not isinstance(node['values'],dict) or set(node['values'])-COMPONENTS[kind].keys():
            raise ValueError('Duplicate or unsupported component')
        names.add(key);member=f'c{i}';members.append(f'{TYPES[kind]} {member};')
        args=[]
        for field,(lo,hi,default,unit) in COMPONENTS[kind].items():
            value=node['values'].get(field,default)
            if type(value) not in (int,float) or not math.isfinite(value) or not lo<=value<=hi:
                raise ValueError('Parameter outside contract: '+key+'/'+field)
            value=float(value);args.append(repr(value))
            name=key+'--'+field
            if field in FIXED.get(kind,()):
                static.append({'key':name,'value':value,'unit':unit});continue
            number=parameter_id(product,name)
            if not number or number in ids:raise ValueError('Parameter ID collision')
            ids.add(number)
            params.append({'key':name,'id':number,'minimum':lo,'maximum':hi,'default':value,'unit':unit})
            cases.append(f'case {number}u: if(v<{lo!r}||v>{hi!r})return false; {member}.{field}(v);return true;')
        setup.append(f'{member}.prepare(rate,{",".join(args)});')
        process.append(f'f={member}.process(f); f={{clean(f[0]),clean(f[1])}};')
        if kind=='pitch':latency.append(f'{member}.latency()')
    if len(params)>32:raise ValueError('Too many active controls')
    proc,ctrl=class_ids(product,variant)
    manifest={'schema':1,'source_kind':'pinned_skellcore_frame_chain','product_uuid':product,'variant':variant,
              'processor_fuid':proc,'controller_fuid':ctrl,'skellcore_revision':CORE_REV,
              'skellflang_revision':FLANG_REV,'parameters':params,'creation_settings':static,'channels':2,'supported_rates':[8000,192000],
              'latency_contract':'runtime sum of backend declared latency; serial only',
              'host_automation_verified':False,'vst3_export_verified':False}
    manifest['contract_sha256']=hashlib.sha256(json.dumps(manifest,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    # Source uses numeric member names only. No project-supplied C++ or paths.
    source=ADAPTERS+'\nstruct State {\n'+'\n'.join(members)+'\nexplicit State(double rate){\n'+'\n'.join(setup)+'\n}\n'
    source+='bool set(std::uint32_t id,double v) noexcept {if(!std::isfinite(v))return false;switch(id){\n'+'\n'.join(cases)+'\ndefault:return false;}}\n'
    source+='Frame process(Frame f) noexcept { f={clean(f[0]),clean(f[1])};\n'+'\n'.join(process)+'\nreturn f;}\n'
    source+='unsigned latency()const noexcept{return '+('+'.join(latency) if latency else '0u')+';}\n};\n'
    source+=r'''
extern "C" void* forge_core_create(double r) noexcept {
    if(!std::isfinite(r)||r<8000.||r>192000.)return nullptr;
    try{return new State(r);}catch(...){return nullptr;}
}
extern "C" void forge_core_destroy(void* p) noexcept {delete static_cast<State*>(p);}
extern "C" unsigned forge_core_latency(void* p) noexcept {return p?static_cast<State*>(p)->latency():0u;}
extern "C" int forge_core_set(void* p,std::uint32_t id,double v) noexcept {
    return p&&static_cast<State*>(p)->set(id,v)?1:0;
}
// Per-instance serialized control and process access. Set before each span;
// no host queue or concurrent preset restore is claimed by this ABI.
template<class T> int render(void* p,const T* const* in,T* const* out,std::size_t n) noexcept {
    if(!p||n>1048576)return 0;
    if(!n)return 1;
    if(!in||!out||!in[0]||!in[1]||!out[0]||!out[1]||out[0]==out[1]||
       out[0]==in[1]||out[1]==in[0])return 0;
    auto& s=*static_cast<State*>(p);
    for(std::size_t i=0;i<n;++i){
        const auto f=s.process({static_cast<double>(in[0][i]),static_cast<double>(in[1][i])});
        for(unsigned c=0;c<2;++c)out[c][i]=std::abs(f[c])>static_cast<double>(std::numeric_limits<T>::max())?T(0):static_cast<T>(f[c]);
    }
    return 1;
}
extern "C" int forge_core_process32(void* p,const float* const* i,float* const* o,std::size_t n) noexcept{return render(p,i,o,n);}
extern "C" int forge_core_process64(void* p,const double* const* i,double* const* o,std::size_t n) noexcept{return render(p,i,o,n);}
'''
    return source,manifest


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--spec',type=pathlib.Path,required=True)
    p.add_argument('--out',type=pathlib.Path,required=True)
    a=p.parse_args()
    try:
        from .factory_project import load
        source,manifest=generate(load(a.spec))
        a.out.mkdir()
        (a.out/'graph.cpp').write_text(source,encoding='utf-8',newline='\n')
        (a.out/'manifest.json').write_text(json.dumps(manifest,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    except (ValueError,TypeError,KeyError,OSError) as exc:p.error(str(exc))
    return 0


if __name__=='__main__':raise SystemExit(main())
