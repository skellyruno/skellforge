"""Adjustable independent research DSP. Existing fixed battle winners remain unchanged."""
from __future__ import annotations
import math
from .factory_identity import parameter_id
from .factory_v2 import token

CONTROLS={
    ('bell-eq','tpt'):{'frequency':(20.,20000.,1000.,'Hz'),'gain':(-18.,18.,0.,'dB'),'q':(.25,8.,1.,'x')},
    ('compressor','peak'):{'threshold':(-60.,-3.,-24.,'dB'),'ratio':(1.,20.,4.,'x'),'attack':(1.,100.,8.,'ms'),'release':(20.,1000.,110.,'ms')},
    ('saturation','adaa'):{'drive':(.1,8.,1.7,'x')},
}
CPP=r'''
#include <array>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstddef>
#include <limits>
#include <new>
using Frame=std::array<double,2>;
constexpr double pi=3.14159265358979323846;
inline double clean(double x) noexcept {
    return std::isfinite(x)&&std::abs(x)>=1e-30?std::clamp(x,-32.,32.):0.;
}
struct Smooth {
    double value=0.,target=0.,alpha=1.;
    void prepare(double rate,double v) noexcept {value=target=v;alpha=-std::expm1(-1./(.015*rate));}
    double next() noexcept {
        if(std::abs(target-value)<1e-10)value=target;
        else value+=alpha*(target-value);
        return value;
    }
};
struct State {
    double rate;std::array<Smooth,count> controls;
    std::array<double,2> z1{},z2{},previous{};
    double env=0.,gain=1.,a1=1.,a2=0.,a3=0.,m1=0.;
    unsigned tick=0;
    explicit State(double r) noexcept:rate(r){
        for(unsigned i=0;i<count;++i)controls[i].prepare(r,defaults[i]);
        if constexpr(kind==0)updateEq();
    }
    void updateEq() noexcept {
        const auto f=std::min(controls[0].value,.45*rate);
        const auto A=std::pow(10.,controls[1].value/40.);
        const auto g=std::tan(pi*f/rate),k=1./(controls[2].value*A);
        a1=1./(1.+g*(g+k));a2=g*a1;a3=g*a2;m1=k*(A*A-1.);
    }
    Frame process(Frame f) noexcept {
        for(auto& p:controls)p.next();
        if constexpr(kind==0){
            // Smooth physical parameters, update stable TPT coefficients at
            // fixed sample intervals, independent of host block partition.
            if((tick++&15u)==0)updateEq();
            for(unsigned c=0;c<2;++c){
                const auto x=f[c],v3=x-z2[c],v1=a1*z1[c]+a2*v3,v2=z2[c]+a2*z1[c]+a3*v3;
                z1[c]=clean(2.*v1-z1[c]);z2[c]=clean(2.*v2-z2[c]);f[c]=x+m1*v1;
            }
        }else if constexpr(kind==1){
            const auto peak=std::max(std::abs(f[0]),std::abs(f[1]));
            const auto ms=peak>env?controls[2].value:controls[3].value;
            const auto a=-std::expm1(-1000./(rate*ms));
            env=clean(env+a*(peak-env));
            const auto over=20.*std::log10(std::max(env,1e-12))-controls[0].value;
            const auto slope=1.-1./controls[1].value;
            const auto reduction=over<=-3.?0.:over>=3.?slope*over:slope*(over+3.)*(over+3.)/12.;
            const auto target=std::pow(10.,-reduction/20.);
            gain+=(-std::expm1(-1000./(rate*(target<gain?3.:70.))))*(target-gain);
            f={f[0]*gain,f[1]*gain};
        }else{
            // Both antiderivative endpoints use the SAME smoothed drive.
            // A cached old-drive integral would cause automation artifacts.
            const auto drive=controls[0].value,norm=std::tanh(drive);
            auto integral=[&](double x){const auto v=std::abs(drive*x);return (v+std::log1p(std::exp(-2.*v)))/(drive*norm);};
            for(unsigned c=0;c<2;++c){
                const auto x=f[c],p=previous[c],d=x-p;
                f[c]=std::abs(d)<1e-5?std::tanh(drive*(x+p)*.5)/norm:(integral(x)-integral(p))/d;
                previous[c]=x;
            }
        }
        return {clean(f[0]),clean(f[1])};
    }
};
extern "C" void* forge_core_create(double r)noexcept{
    if(!std::isfinite(r)||r<8000.||r>192000.)return nullptr;
    return new(std::nothrow)State(r);
}
extern "C" void forge_core_destroy(void* p)noexcept{delete static_cast<State*>(p);}
extern "C" unsigned forge_core_latency(void*)noexcept{return 0;}
extern "C" int forge_core_set(void* p,std::uint32_t id,double v)noexcept{
    if(!p||!std::isfinite(v))return 0;
    for(unsigned i=0;i<count;++i)if(ids[i]==id){
        if(v<minimum[i]||v>maximum[i])return 0;
        static_cast<State*>(p)->controls[i].target=v;return 1;
    }
    return 0;
}
template<class T> int render(void* p,const T* const* in,T* const* out,std::size_t n)noexcept{
    if(!p||n>1048576)return 0;
    if(!n)return 1;
    if(!in||!out||!in[0]||!in[1]||!out[0]||!out[1]||out[0]==out[1]||out[0]==in[1]||out[1]==in[0])return 0;
    auto& s=*static_cast<State*>(p);
    for(std::size_t i=0;i<n;++i){auto f=s.process({clean(in[0][i]),clean(in[1][i])});out[0][i]=static_cast<T>(f[0]);out[1][i]=static_cast<T>(f[1]);}
    return 1;
}
extern "C" int forge_core_process32(void* p,const float* const* in,float* const* out,std::size_t n)noexcept{return render(p,in,out,n);}
extern "C" int forge_core_process64(void* p,const double* const* in,double* const* out,std::size_t n)noexcept{return render(p,in,out,n);}
'''

def optimized_cpp():
    source=CPP
    def replace(old,new):
        nonlocal source
        if source.count(old)!=1:raise RuntimeError('Live optimization baseline changed')
        source=source.replace(old,new)
    replace('    unsigned tick=0;', '''    unsigned tick=0;
    double lastF=-1.,lastG=-99.,lastQ=-1.;
    double lastAttack=-1.,lastRelease=-1.,attackPole=0.,releasePole=0.;
    double gainAttack=0.,gainRelease=0.;
    double lastDrive=-1.,normal=1.;
    std::array<double,2> previousIntegral{};
    std::array<bool,2> integralValid{};''')
    replace('        if constexpr(kind==0)updateEq();','''        if constexpr(kind==0)updateEq();
        if constexpr(kind==1){
            gainAttack=-std::expm1(-1000./(rate*3.));
            gainRelease=-std::expm1(-1000./(rate*70.));
        }''')
    replace('        const auto A=std::pow(10.,controls[1].value/40.);','''        const auto db=controls[1].value,q=controls[2].value;
        if(f==lastF&&db==lastG&&q==lastQ)return;
        lastF=f;lastG=db;lastQ=q;
        const auto A=std::pow(10.,db/40.);''')
    replace('            const auto ms=peak>env?controls[2].value:controls[3].value;\n            const auto a=-std::expm1(-1000./(rate*ms));','''            const bool rising=peak>env;
            const auto ms=rising?controls[2].value:controls[3].value;
            auto& cachedMs=rising?lastAttack:lastRelease;
            auto& cachedPole=rising?attackPole:releasePole;
            if(ms!=cachedMs){cachedMs=ms;cachedPole=-std::expm1(-1000./(rate*ms));}
            const auto a=cachedPole;''')
    replace('            gain+=(-std::expm1(-1000./(rate*(target<gain?3.:70.))))*(target-gain);',
            '            gain+=(target<gain?gainAttack:gainRelease)*(target-gain);')
    replace('            const auto drive=controls[0].value,norm=std::tanh(drive);','''            const auto drive=controls[0].value;
            if(drive!=lastDrive){
                lastDrive=drive;normal=std::tanh(drive);integralValid.fill(false);
            }
            const auto norm=normal;''')
    replace('                f[c]=std::abs(d)<1e-5?std::tanh(drive*(x+p)*.5)/norm:(integral(x)-integral(p))/d;', '''                if(std::abs(d)<1e-5){
                    f[c]=std::tanh(drive*(x+p)*.5)/norm;
                    if(x!=p)integralValid[c]=false;
                }else{
                    const auto now=integral(x);
                    const auto before=integralValid[c]?previousIntegral[c]:integral(p);
                    f[c]=(now-before)/d;
                    previousIntegral[c]=now;integralValid[c]=true;
                }''')
    return source

def generate(product,node,*,optimized=True):
    name=token(node['id']);key=(node['kind'],node['candidate'])
    if key not in CONTROLS:raise ValueError('No adjustable original candidate for '+str(key))
    fields=CONTROLS[key];values=node['values']
    if not isinstance(values,dict) or set(values)-fields.keys():raise ValueError('Unknown live parameter')
    params=[]
    for field,(lo,hi,default,unit) in fields.items():
        v=values.get(field,default)
        if type(v) not in (int,float) or not math.isfinite(v) or not lo<=v<=hi:raise ValueError('Invalid value: '+field)
        k=name+'--'+field
        params.append({'key':k,'id':parameter_id(product,k),'minimum':lo,'maximum':hi,'default':float(v),'unit':unit})
    if not all(p['id'] for p in params) or len({p['id'] for p in params})!=len(params):raise ValueError('Parameter identity collision')
    # All inactive compile-time branches remain syntactically valid. Arrays
    # are accessed only by their selected algorithm.
    source='#include <cstdint>\nconstexpr unsigned kind='+str(list(CONTROLS).index(key))+'u;\n'
    source+=f'constexpr unsigned count={len(params)}u;\n'
    for field,member,typ in (('id','ids','std::uint32_t'),('minimum','minimum','double'),('maximum','maximum','double'),('default','defaults','double')):
        source+=f'constexpr {typ} {member}[]={{'+','.join(repr(p[field]) for p in params)+'};\n'
    return source+(optimized_cpp() if optimized else CPP),{'schema':1,'origin':'forge-independent-adjustable','parameters':params,'creation_settings':[],
                       'smoothing_ms':15,'optimization':'cached-exact' if optimized else 'reference','release_qualified':False}
