"""Experimental independent DSP generation and reproducible algorithm battles.

No user-supplied C++, no arbitrary code execution, no automatic promotion.
Candidate settings are immutable during a run. These are research kernels,
not production plugin adapters. The SkellCore comparator is the real pinned
master compressor, never an approximation of its code.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from .factory_core_chain import CORE_REV

VARIANTS = {
    'saturation': ('direct', 'adaa', 'quadrature', 'adaa-cached'),
    'compressor': ('skellcore', 'peak', 'rms', 'peak-lut', 'rms-lut'),
    'bell-eq': ('tpt', 'rbj'),
}
DEFAULTS = {
    'saturation': {'drive': 4.0},
    'compressor': {'threshold': -24.0, 'ratio': 4.0, 'attack': 8.0, 'release': 110.0},
    'bell-eq': {'frequency': 1000.0, 'gain': 6.0, 'q': 1.0},
}
BOUNDS = {'drive': (.1,8.), 'threshold': (-60.,-3.), 'ratio': (1.,20.),
          'attack': (1.,100.), 'release': (20.,1000.),
          'frequency': (20.,20000.), 'gain': (-18.,18.), 'q': (.25,8.)}

CPP = r'''
#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#include <new>
#include <type_traits>
using Frame = std::array<double,2>;
constexpr double pi = 3.14159265358979323846;
inline double clean(double x) noexcept {
    // Restrict pathological host samples; preserve ordinary floating headroom.
    return std::isfinite(x)&&std::abs(x)>=1e-30?std::clamp(x,-32.,32.):0.;
}
inline double db(double x) noexcept {return 20.*std::log10(std::max(x,1e-12));}
inline double linear(double x) noexcept {return std::pow(10.,x/20.);}
inline double pole(double rate,double ms) noexcept {return std::exp(-1000./(rate*ms));}
inline double knee(double level,double threshold,double ratio) noexcept {
    const double over=level-threshold, slope=1.-1./ratio;
    if(over<=-3.)return 0.;
    if(over>=3.)return slope*over;
    return slope*(over+3.)*(over+3.)/12.;
}
struct Saturation {
    double drive,normal; std::array<double,2> previous{},previousIntegral{};
    explicit Saturation(double) noexcept:drive(cfg_drive),normal(std::tanh(drive)){
        if constexpr(variant==3)previousIntegral.fill(integral(0.));
    }
    double shape(double x)const noexcept{return std::tanh(drive*x)/normal;}
    double integral(double x)const noexcept {
        const double v=std::abs(drive*x);
        return (v+std::log1p(std::exp(-2.*v)))/(drive*normal);
    }
    Frame process(Frame f)noexcept {
        for(unsigned c=0;c<2;++c){
            const double x=f[c],p=previous[c],d=x-p;
            if constexpr(variant==0)f[c]=shape(x);
            else if constexpr(variant==1){
                // First-order antiderivative antialiasing. The midpoint limit
                // avoids cancellation when consecutive samples coincide.
                f[c]=std::abs(d)<1e-5?shape((x+p)*.5):(integral(x)-integral(p))/d;
            }else if constexpr(variant==3){
                // Reuse the exact previous antiderivative evaluation. Cache
                // remains in step even on the small-difference fallback.
                const double now=x==p?previousIntegral[c]:integral(x);
                f[c]=std::abs(d)<1e-5?shape((x+p)*.5):(now-previousIntegral[c])/d;
                previousIntegral[c]=now;
            }else{
                // Four-point Gauss-Legendre integration over the input segment.
                // An independent numerical challenger to the analytic integral.
                const double m=(x+p)*.5,h=d*.5;
                f[c]=.1739274225687269*(shape(m-h*.8611363115940526)+shape(m+h*.8611363115940526))
                    +.3260725774312731*(shape(m-h*.3399810435848563)+shape(m+h*.3399810435848563));
            }
            previous[c]=x;
        }
        return f;
    }
};
// Exact same curve sampled at binary exponent/mantissa knots. Interpolate
// in the positive detector domain. Table is initialized only in prepare.
struct ReductionTable {
    static_assert(sizeof(double)==8 && std::numeric_limits<double>::is_iec559);
    static constexpr int mantissaBits=6, shift=52-mantissaBits;
    static constexpr std::uint64_t mask=(std::uint64_t{1}<<shift)-1;
    static constexpr std::uint64_t first=std::uint64_t(1023-32)<<mantissaBits;
    static constexpr std::uint64_t last=std::uint64_t(1023+11)<<mantissaBits;
    std::array<double,last-first+1> values{};
    void prepare(bool squared)noexcept{
        for(std::uint64_t i=first;i<=last;++i){
            const std::uint64_t bits=i<<shift;double x=0.;
            std::memcpy(&x,&bits,8);
            const double level=squared?10.*std::log10(x):db(x);
            values[i-first]=linear(-knee(level,cfg_threshold,cfg_ratio));
        }
    }
    double read(double x)const noexcept{
        std::uint64_t bits=0;std::memcpy(&bits,&x,8);
        const auto key=bits>>shift;
        if(key<first)return 1.;
        if(key>=last)return values.back();
        const auto i=key-first;
        const double fraction=static_cast<double>(bits&mask)/static_cast<double>(std::uint64_t{1}<<shift);
        return values[i]+fraction*(values[i+1]-values[i]);
    }
};
struct Dynamics {
    static constexpr bool squared=variant==2||variant==4;
    static constexpr bool lut=variant==3||variant==4;
    struct Empty {};
    std::conditional_t<lut,ReductionTable,Empty> table;
    double a,r,ga,gr,env=0.,gain=1.;
    explicit Dynamics(double sr)noexcept:a(pole(sr,cfg_attack)),r(pole(sr,cfg_release)),
        ga(pole(sr,3.)),gr(pole(sr,70.)){if constexpr(lut)prepareTable(table);}
    template<class Table>static void prepareTable(Table& t)noexcept{if constexpr(lut)t.prepare(squared);}
    template<class Table>static double reduction(const Table& t,double x)noexcept{
        if constexpr(lut)return t.read(x);
        else{
            (void)t;
            const double level=squared?10.*std::log10(std::max(x,1e-24)):db(x);
            return linear(-knee(level,cfg_threshold,cfg_ratio));
        }
    }
    Frame process(Frame f)noexcept {
        const double peak=std::max(std::abs(f[0]),std::abs(f[1]));
        const double detector=squared?peak*peak:peak;
        const double p=detector>env?a:r;
        env=p*env+(1.-p)*detector;
        if(env<1e-30)env=0.;
        const double target=reduction(table,env);
        const double g=target<gain?ga:gr;
        gain=g*gain+(1.-g)*target;
        return {f[0]*gain,f[1]*gain};
    }
};
struct Bell {
    // Independent topology-preserving state-variable and RBJ biquad candidates.
    double A,g,k,a1,a2,a3,b0,b1,b2,d1,d2,m1;
    std::array<double,2> z1{},z2{};
    explicit Bell(double rate)noexcept {
        const double f=std::min(cfg_frequency,.45*rate);
        A=std::pow(10.,cfg_gain/40.);
        g=std::tan(pi*f/rate);k=1./(cfg_q*A);
        a1=1./(1.+g*(g+k));a2=g*a1;a3=g*a2;m1=k*(A*A-1.);
        const double w=2.*pi*f/rate,c=std::cos(w),alpha=std::sin(w)/(2.*cfg_q);
        const double d=1.+alpha/A;
        b0=(1.+alpha*A)/d;b1=-2.*c/d;b2=(1.-alpha*A)/d;
        d1=b1;d2=(1.-alpha/A)/d;
    }
    Frame process(Frame f)noexcept {
        for(unsigned c=0;c<2;++c){
            const auto x=f[c];
            if constexpr(variant==0){
                const auto v3=x-z2[c],v1=a1*z1[c]+a2*v3,v2=z2[c]+a2*z1[c]+a3*v3;
                z1[c]=2.*v1-z1[c];z2[c]=2.*v2-z2[c];f[c]=x+m1*v1;
            }else{
                const auto y=b0*x+z1[c];z1[c]=b1*x-d1*y+z2[c];z2[c]=b2*x-d2*y;f[c]=y;
            }
            if(std::abs(z1[c])<1e-30)z1[c]=0.;
            if(std::abs(z2[c])<1e-30)z2[c]=0.;
        }
        return f;
    }
};
'''
BASELINE = r'''
#include <SkellCore/backends/master/MasteringEngine.h>
struct CoreCompressor {
    skellcore::master::detail::Compressor engine;
    explicit CoreCompressor(double rate)noexcept{engine.prepare(rate,cfg_attack,cfg_release);}
    Frame process(Frame f)noexcept{
        const auto g=engine.next(std::max(std::abs(f[0]),std::abs(f[1])),1.,cfg_threshold,cfg_ratio);
        return {f[0]*g,f[1]*g};
    }
};
'''
ABI = r'''
extern "C" void* lab_create(double rate) noexcept {
    if(!std::isfinite(rate)||rate<8000.||rate>192000.)return nullptr;
    return new(std::nothrow) Engine(rate);
}
extern "C" void lab_destroy(void* p) noexcept {delete static_cast<Engine*>(p);}
template<class T> int render(void* p,const T* const* in,T* const* out,std::size_t n)noexcept {
    if(!p||n>1048576)return 0;
    if(!n)return 1;
    if(!in||!out||!in[0]||!in[1]||!out[0]||!out[1]||
        out[0]==out[1]||out[0]==in[1]||out[1]==in[0])return 0;
    auto& s=*static_cast<Engine*>(p);
    for(std::size_t i=0;i<n;++i){
        const auto f=s.process({clean(in[0][i]),clean(in[1][i])});
        for(unsigned c=0;c<2;++c)out[c][i]=std::isfinite(f[c])&&std::abs(f[c])<=std::numeric_limits<T>::max()?static_cast<T>(f[c]):T(0);
    }
    return 1;
}
extern "C" int lab_process32(void* p,const float* const* i,float* const* o,std::size_t n)noexcept{return render(p,i,o,n);}
extern "C" int lab_process64(void* p,const double* const* i,double* const* o,std::size_t n)noexcept{return render(p,i,o,n);}
'''


def generate(effect, candidate, settings=None):
    if effect not in VARIANTS or candidate not in VARIANTS[effect]:
        raise ValueError('Unknown algorithm candidate')
    settings = {} if settings is None else settings
    if not isinstance(settings,dict) or set(settings)-DEFAULTS[effect].keys():
        raise ValueError('Unsupported settings')
    config = dict(DEFAULTS[effect])
    config.update(settings)
    for key,value in config.items():
        lo,hi=BOUNDS[key]
        if type(value) not in (int,float) or not math.isfinite(value) or not lo<=value<=hi:
            raise ValueError('Invalid setting '+key)
        config[key]=float(value)
    # All class definitions are compiled; inactive defaults are harmless.
    constants={k:v for d in DEFAULTS.values() for k,v in d.items()}
    constants.update(config)
    src='constexpr unsigned variant='+str(VARIANTS[effect].index(candidate))+'u;\n'
    src+=''.join(f'constexpr double cfg_{k}={v!r};\n' for k,v in sorted(constants.items()))
    src+=CPP
    is_core=effect=='compressor' and candidate=='skellcore'
    if is_core:src+=BASELINE
    engine='CoreCompressor' if is_core else {'compressor':'Dynamics','saturation':'Saturation','bell-eq':'Bell'}[effect]
    src+=f'\nusing Engine={engine};\n'+ABI
    manifest={'schema':1,'effect':effect,'candidate':candidate,'settings':config,
              'source_sha256':hashlib.sha256(src.encode()).hexdigest(),
              'skellcore_revision':CORE_REV if is_core else None,
              'origin':'existing-core-comparator' if is_core else 'forge-research',
              'processing':'segment-average coloration/half-sample phase' if effect=='saturation' and candidate!='direct' else 'causal',
              'release_qualified':False}
    return src,manifest


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--effect',choices=VARIANTS,required=True)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    a.out.mkdir()
    for name in VARIANTS[a.effect]:
        src,m=generate(a.effect,name)
        dest=a.out/name;dest.mkdir()
        (dest/'graph.cpp').write_text(src,encoding='utf-8',newline='\n')
        (dest/'manifest.json').write_text(json.dumps(m,indent=2)+'\n',encoding='utf-8')
    return 0


if __name__=='__main__':raise SystemExit(main())
