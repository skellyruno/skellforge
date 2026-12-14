"""Independent temporal DSP and monophonic pitch research kernels.

Bounded settings, generated C++17, no external DSP dependencies. The pitch
prototype is not a production pitch corrector: dual read-head modulation has
time-varying delay, no formant preservation and no certified PDC.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
from pathlib import Path

FAMILIES={
    'delay':('linear','cubic'),
    'chorus':('sine','quadrature'),
    'reverb':('hadamard','householder'),
    'pitch':('yin-dual-head','yin-period-aligned','yin-streaming'),
}
# min, max, default
SETTINGS={
    'delay':{'time':(10.,1000.,100.),'feedback':(-.8,.8,.5),'mix':(0.,1.,.4),'cross':(0.,1.,0.)},
    'chorus':{'speed':(.05,5.,.4),'depth':(.1,8.,2.),'mix':(0.,1.,.35)},
    'reverb':{'decay':(.3,8.,1.5),'damping':(0.,.9,.25),'mix':(0.,1.,.3)},
    'pitch':{'speed':(5.,200.,25.),'amount':(0.,1.,1.),'mix':(0.,1.,1.)},
}
CPP=r'''
#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <limits>
#include <vector>
using Frame=std::array<double,2>;
constexpr double pi=3.14159265358979323846;
inline double clean(double x) noexcept {
    return std::isfinite(x)&&std::abs(x)>=1e-30?std::clamp(x,-32.,32.):0.;
}
struct Ring {
    std::vector<double> data;std::size_t head=0;
    void prepare(std::size_t n){data.assign(n+8,0.);head=0;}
    double at(std::size_t lag)const noexcept {
        return data[(head+data.size()-lag)%data.size()];
    }
    double read(double lag,bool cubic=false)const noexcept {
        lag=std::clamp(lag,2.,double(data.size()-3));
        const auto i=static_cast<std::size_t>(lag);const double t=lag-double(i);
        const double a=at(i),b=at(i+1);
        if(!cubic)return a+(b-a)*t;
        const double p=at(i-1),q=at(i+2);
        return a+.5*t*(b-p+t*(2.*p-5.*a+4.*b-q+t*(3.*(a-b)+q-p)));
    }
    void write(double x)noexcept{data[head]=clean(x);if(++head==data.size())head=0;}
};
struct Echo {
    std::array<Ring,2> lines;double lag;
    explicit Echo(double rate):lag(rate*cfg_time*.001){
        for(auto& r:lines)r.prepare(static_cast<std::size_t>(std::ceil(lag)));
    }
    Frame process(Frame f)noexcept{
        const double a=lines[0].read(lag,variant==1),b=lines[1].read(lag,variant==1);
        lines[0].write(f[0]+cfg_feedback*((1.-cfg_cross)*a+cfg_cross*b));
        lines[1].write(f[1]+cfg_feedback*((1.-cfg_cross)*b+cfg_cross*a));
        return {f[0]+cfg_mix*(a-f[0]),f[1]+cfg_mix*(b-f[1])};
    }
};
struct Chorus {
    std::array<Ring,2> lines;double rate,phase=0.;
    explicit Chorus(double r):rate(r){
        for(auto& line:lines)line.prepare(static_cast<std::size_t>(std::ceil(r*.04)));
    }
    Frame process(Frame f)noexcept{
        const double a=std::sin(phase),b=variant==0?a:std::cos(phase);
        phase+=2.*pi*cfg_speed/rate;if(phase>=2.*pi)phase-=2.*pi;
        const double left=lines[0].read(rate*.001*(15.+cfg_depth*a),true);
        const double right=lines[1].read(rate*.001*(15.+cfg_depth*b),true);
        lines[0].write(f[0]);lines[1].write(f[1]);
        return {f[0]+cfg_mix*(left-f[0]),f[1]+cfg_mix*(right-f[1])};
    }
};
struct Reverb {
    std::array<Ring,4> lines;
    std::array<double,4> delays{},gain{},low{};
    explicit Reverb(double rate){
        constexpr double seconds[]{.0297,.0371,.0411,.0437};
        for(unsigned i=0;i<4;++i){
            delays[i]=std::max(3.,std::round(rate*seconds[i]));
            lines[i].prepare(static_cast<std::size_t>(delays[i]));
            gain[i]=std::pow(10.,-3.*delays[i]/(rate*cfg_decay));
        }
    }
    Frame process(Frame f)noexcept{
        std::array<double,4> y{},m{};
        for(unsigned i=0;i<4;++i){
            y[i]=lines[i].read(delays[i]);
            low[i]=clean(cfg_damping*low[i]+(1.-cfg_damping)*y[i]);
        }
        const auto a=low[0],b=low[1],c=low[2],d=low[3];
        if constexpr(variant==0)m={.5*(a+b+c+d),.5*(a-b+c-d),.5*(a+b-c-d),.5*(a-b-c+d)};
        else{const double sum=.5*(a+b+c+d);m={a-sum,b-sum,c-sum,d-sum};}
        const std::array<double,4> send{.5*f[0],.5*f[1],.5*f[0],-.5*f[1]};
        for(unsigned i=0;i<4;++i)lines[i].write(send[i]+gain[i]*m[i]);
        const double left=.5*(y[0]+y[1]-y[2]+y[3]),right=.5*(y[0]-y[1]+y[2]+y[3]);
        return {f[0]+cfg_mix*(left-f[0]),f[1]+cfg_mix*(right-f[1])};
    }
};
// Bounded YIN-style difference tracker on low-pass decimated mono input.
// Search uses a fixed analysis window and cumulative mean normalized difference.
struct Tracker {
    static constexpr unsigned window=256,capacity=768,maxLag=240;
    std::array<double,capacity> ring{};
    std::array<double,maxLag+2> diff{},rolling{},compensation{};
    unsigned head=0,count=0,clock=0,stride,dec=0,hop,hi=0,peakWork=0;
    double rate,analysisRate,lp=0.,alpha,frequency=0.,confidence=0.;
    explicit Tracker(double sr):stride(static_cast<unsigned>(std::ceil(sr/12000.))),
        hop(0),rate(sr),analysisRate(sr/stride),alpha(1.-std::exp(-2.*pi*2500./sr)){
        hop=std::max(1u,static_cast<unsigned>(analysisRate*.015));
        hi=std::min(maxLag,static_cast<unsigned>(std::ceil(analysisRate/65.)));
    }
    double at(unsigned lag)const noexcept{return ring[(head+capacity-1-lag)%capacity];}
    void push(double input)noexcept{
        lp=clean(lp+alpha*(input-lp));
        if(++dec<stride)return;
        dec=0;ring[head]=lp;head=(head+1)%capacity;
        if(count<capacity)++count;
        if constexpr(variant==2){
            // Sliding difference recurrence over the same analysis window.
            // Compensated accumulation limits cancellation drift.
            const double newest=at(0),oldest=at(window);
            for(unsigned lag=1;lag<=hi+1;++lag){
                const double a=newest-at(lag),b=oldest-at(window+lag);
                const double delta=(a*a-b*b)-compensation[lag];
                const double next=rolling[lag]+delta;
                compensation[lag]=(next-rolling[lag])-delta;
                rolling[lag]=next;
            }
            peakWork=std::max(peakWork,2*(hi+1));
        }
        if(++clock<hop)return;
        clock=0;analyze();
    }
    void analyze()noexcept{
        const unsigned lo=std::max(2u,static_cast<unsigned>(analysisRate/900.));
        if(count<window+hi+2){frequency=confidence=0.;return;}
        double energy=0.;for(unsigned j=0;j<window;++j)energy+=at(j)*at(j);
        if(energy/window<1e-7){frequency=confidence=0.;return;}
        double sum=0.;diff[0]=1.;
        for(unsigned lag=1;lag<=hi+1;++lag){
            double v=0.;
            if constexpr(variant==2)v=std::max(0.,rolling[lag]);
            else{
                for(unsigned j=0;j<window;++j){const double d=at(j)-at(j+lag);v+=d*d;}
                peakWork=std::max(peakWork,window*(hi+1));
            }
            sum+=v;diff[lag]=sum>1e-20?v*lag/sum:1.;
        }
        unsigned best=0;
        for(unsigned i=lo;i<=hi;++i)if(diff[i]<.16&&diff[i]<=diff[i+1]){
            best=i;break;
        }
        if(!best){frequency=confidence=0.;return;}
        const double a=diff[best-1],b=diff[best],c=diff[best+1],den=a-2.*b+c;
        const double delta=std::abs(den)>1e-12?std::clamp(.5*(a-c)/den,-.5,.5):0.;
        frequency=analysisRate/(best+delta);confidence=std::clamp(1.-b,0.,1.);
    }
};
struct Pitch {
    Tracker tracker;std::array<Ring,2> lines;
    double span,nominalSpan,phase=.25,ratio=1.,smooth,wetGate=0.,targetRatio=1.,targetSpan,previousFrequency=-1.,previousConfidence=-1.;
    explicit Pitch(double rate):tracker(rate),span(std::round(rate*.035)),
        nominalSpan(span),smooth(1.-std::exp(-1000./(rate*cfg_speed))),targetSpan(span){
        for(auto& line:lines)line.prepare(static_cast<std::size_t>(std::ceil(rate*.07))+8);
    }
    Frame process(Frame f)noexcept{
        tracker.push(.5*(f[0]+f[1]));
        double target=1.;
        if(tracker.frequency>0.&&tracker.confidence>.8&&
           (variant==0||tracker.frequency!=previousFrequency||tracker.confidence!=previousConfidence)){
            const double note=69.+12.*std::log2(tracker.frequency/440.);
            target=std::exp2(cfg_amount*(std::round(note)-note)/12.);
        }
        if constexpr(variant!=0){
            // Align overlapping taps to an integer number of detected
            // periods; bypass correction smoothly for unvoiced/no-shift.
            if(tracker.frequency!=previousFrequency||tracker.confidence!=previousConfidence){
                previousFrequency=tracker.frequency;previousConfidence=tracker.confidence;
                targetRatio=target;
                if(tracker.frequency>0.&&tracker.confidence>.8){
                    const double period=tracker.rate/tracker.frequency;
                    targetSpan=2.*period*std::max(1.,std::round(nominalSpan/(2.*period)));
                    targetSpan=std::clamp(targetSpan,tracker.rate*.015,tracker.rate*.065);
                }
            }
            span+=smooth*(targetSpan-span);
            ratio+=smooth*(targetRatio-ratio);
            const double desired=(tracker.confidence>.8&&cfg_amount>0.&&std::abs(targetRatio-1.)>.0005)?1.:0.;
            wetGate+=smooth*(desired-wetGate);
        }else ratio+=smooth*(target-ratio);
        phase+=(1.-ratio)/span;phase-=std::floor(phase);
        double other=phase+.5;other-=std::floor(other);
        const double w=.5-.5*std::cos(2.*pi*phase);
        for(unsigned c=0;c<2;++c){
            const double wet=w*lines[c].read(3.+phase*span,true)+(1.-w)*lines[c].read(3.+other*span,true);
            const double dry=lines[c].read(3.+.5*nominalSpan,true);
            lines[c].write(f[c]);f[c]=dry+cfg_mix*(variant!=0?wetGate:1.)*(wet-dry);
        }
        return f;
    }
};
'''
ABI=r'''
extern "C" void* lab_create(double r) noexcept {
    if(!std::isfinite(r)||r<8000.||r>192000.)return nullptr;
    try{return new Engine(r);}catch(...){return nullptr;}
}
extern "C" void lab_destroy(void* p)noexcept{delete static_cast<Engine*>(p);}
template<class T> int render(void* p,const T* const* in,T* const* out,std::size_t n)noexcept{
    if(!p||n>1048576)return 0;
    if(!n)return 1;
    if(!in||!out||!in[0]||!in[1]||!out[0]||!out[1]||out[0]==out[1]||out[0]==in[1]||out[1]==in[0])return 0;
    auto& s=*static_cast<Engine*>(p);
    for(std::size_t i=0;i<n;++i){
        auto f=s.process({clean(in[0][i]),clean(in[1][i])});
        for(unsigned c=0;c<2;++c)out[c][i]=static_cast<T>(clean(f[c]));
    }
    return 1;
}
extern "C" int lab_process32(void* p,const float* const* in,float* const* out,std::size_t n)noexcept{return render(p,in,out,n);}
extern "C" int lab_process64(void* p,const double* const* in,double* const* out,std::size_t n)noexcept{return render(p,in,out,n);}
'''
PITCH_ABI=r'''
extern "C" double lab_pitch_frequency(void* p)noexcept{return p?static_cast<Engine*>(p)->tracker.frequency:0.;}
extern "C" double lab_pitch_confidence(void* p)noexcept{return p?static_cast<Engine*>(p)->tracker.confidence:0.;}
extern "C" double lab_pitch_ratio(void* p)noexcept{return p?static_cast<Engine*>(p)->ratio:1.;}
extern "C" unsigned lab_pitch_peak_pair_work(void* p)noexcept{return p?static_cast<Engine*>(p)->tracker.peakWork:0u;}
'''
def generate(effect,candidate,settings=None):
    if effect not in FAMILIES or candidate not in FAMILIES[effect]:
        raise ValueError('Unknown temporal candidate')
    settings={} if settings is None else settings
    if not isinstance(settings,dict) or set(settings)-SETTINGS[effect].keys():
        raise ValueError('Invalid settings')
    config={k:v[2] for k,v in SETTINGS[effect].items()}
    config.update(settings)
    for k,v in config.items():
        lo,hi,_=SETTINGS[effect][k]
        if type(v) not in (int,float) or not math.isfinite(v) or not lo<=v<=hi:
            raise ValueError('Invalid setting: '+k)
        config[k]=float(v)
    constants={k:v[2] for group in SETTINGS.values() for k,v in group.items()}
    constants.update(config)
    source='constexpr unsigned variant='+str(FAMILIES[effect].index(candidate))+'u;\n'
    source+=''.join(f'constexpr double cfg_{k}={v!r};\n' for k,v in sorted(constants.items()))
    source+=CPP+'\nusing Engine='+{'delay':'Echo','chorus':'Chorus','reverb':'Reverb','pitch':'Pitch'}[effect]+';\n'+ABI
    if effect=='pitch':source+=PITCH_ABI
    manifest={'schema':1,'effect':effect,'candidate':candidate,'settings':config,
              'source_sha256':hashlib.sha256(source.encode()).hexdigest(),
              'origin':'forge-independent-temporal-research','release_qualified':False,
              'latency_contract':'variable wet delay; not PDC-qualified' if effect=='pitch' else 'zero added dry latency'}
    return source,manifest

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--effect',choices=FAMILIES,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();a.out.mkdir()
    for candidate in FAMILIES[a.effect]:
        src,m=generate(a.effect,candidate);dest=a.out/candidate;dest.mkdir()
        (dest/'graph.cpp').write_text(src,encoding='utf-8',newline='\n')
        (dest/'manifest.json').write_text(json.dumps(m,indent=2)+'\n',encoding='utf-8')
    return 0

if __name__=='__main__':raise SystemExit(main())
