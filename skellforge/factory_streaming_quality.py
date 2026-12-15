"""Causal streaming saturation research: measured quality, CPU, latency, memory.

No production migration. Input is base-rate audio, not analytic high-rate
excitation. Fixed preparation-time rate factor; no live factor switching.
Direct and symmetric folded FIR schedules use identical coefficient designs.
"""
from __future__ import annotations
import itertools,math,statistics
from .factory_quality_cost import N,FLOORS,_rows,_quality,_cost
from .factory_audio_quality import measure_tone_output
from .factory_generalization import _hash

POOL=tuple((kind,bits,1,'base') for kind,bits in itertools.product(('tanh','rational'),(32,64)))+tuple(
    (kind,bits,factor,profile) for kind,bits,factor,profile in itertools.product(
        ('tanh','rational'),(32,64),(2,4),('wide-direct','wide-folded','ultra-folded')))
LATENCY_LIMIT=256
MEMORY_LIMIT=65536

def _measure(render,candidate,row):
    rate,k,a,d=row
    x=[a*math.sin(2*math.pi*k*i/N) for i in range(N)]
    output,times,latency,memory=render(candidate,x,d)
    if len(times)!=5 or any(not math.isfinite(v) or v<=0 for v in times):
        raise ValueError('Invalid native timing')
    if type(latency)!=int or latency<0 or type(memory)!=int or memory<=0:
        raise ValueError('Invalid native resources')
    return {**measure_tone_output(output,rate,k,a,d,candidate[2],n=N),
            'cost_ns_per_frame':list(times),'median_ns_per_frame':statistics.median(times),
            'latency_samples':latency,'prepared_bytes':memory}

def _audit(render,rows):
    trials=[]
    for candidate in POOL:
        m=[_measure(render,candidate,r) for r in rows]
        latency=max(x['latency_samples'] for x in m)
        memory=max(x['prepared_bytes'] for x in m)
        trials.append({'candidate':list(candidate),'metrics':m,'worst_quality_db':_quality(m),
                       'worst_median_cost':_cost(m),'latency_samples':latency,'prepared_bytes':memory})
    return trials

def _feasible(row,floor):
    return row['worst_quality_db']<=floor and row['latency_samples']<=LATENCY_LIMIT and row['prepared_bytes']<=MEMORY_LIMIT

def _best(rows,floor):
    return min((r for r in rows if _feasible(r,floor)),
               key=lambda r:(r['worst_median_cost'],r['latency_samples'],r['prepared_bytes'],r['candidate']),default=None)

def discover(render,training):
    rows=_rows(training);trials=_audit(render,rows)
    choices=[]
    for floor in FLOORS:
        b=_best(trials,floor-3.)
        choices.append({'floor_db':floor,'selected':b['candidate'] if b else None})
    p={'protocol':'causal-streaming-cost-v1','training':[list(r) for r in rows],
       'guard_db':3.,'latency_limit':LATENCY_LIMIT,'memory_limit':MEMORY_LIMIT,
       'choices':choices,'trials':trials}
    return {'plan':p,'sha256':_hash(p)}

def qualify(render,frozen,holdout):
    p=frozen['plan']
    if frozen['sha256']!=_hash(p) or p['protocol']!='causal-streaming-cost-v1' or p['latency_limit']!=LATENCY_LIMIT or p['memory_limit']!=MEMORY_LIMIT:
        raise ValueError('Invalid frozen plan')
    rows=_rows(holdout)
    if {r[1] for r in rows}&{r[1] for r in p['training']} or len({r[0] for r in rows})<2:
        raise ValueError('Require fresh tone bins and two rates')
    audit=_audit(render,rows);results=[]
    for choice in p['choices']:
        floor=choice['floor_db'];row=next((x for x in audit if x['candidate']==choice['selected']),None)
        oracle=_best(audit,floor);ok=row is not None and _feasible(row,floor)
        results.append({'floor_db':floor,'selected':choice['selected'],'accepted':row['candidate'] if ok else None,
                        'quality_db':row['worst_quality_db'] if row else None,
                        'cost_ns_frame':row['worst_median_cost'] if row else None,
                        'latency_samples':row['latency_samples'] if row else None,
                        'prepared_bytes':row['prepared_bytes'] if row else None,
                        'oracle':oracle['candidate'] if oracle else None,
                        'oracle_cost_ns_frame':oracle['worst_median_cost'] if oracle else None,
                        'cost_regret_ratio':row['worst_median_cost']/oracle['worst_median_cost']-1 if ok and oracle else None})
    return {'plan_sha256':frozen['sha256'],'holdout':[list(r) for r in rows],
            'results':results,'audit':audit,'release_qualified':False,'listening_approved':False}

CPP=r'''
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <vector>
#include <new>
constexpr double pi=3.14159265358979323846;
static double sinc(double x){return x==0.?1.:std::sin(pi*x)/(pi*x);}
static double window(double x){return .42+.5*std::cos(pi*x)+.08*std::cos(2*pi*x);}
// Mirrored ring: contiguous chronological history even at wrap. All
// storage allocated at construction, no allocation in tick/process.
template<class T> struct Ring{
    std::vector<T> data;
    unsigned cap=1,pos=0;
    explicit Ring(unsigned need){while(cap<need)cap*=2;data.resize(2*cap);}
    const T* push(T x)noexcept{
        data[pos]=data[pos+cap]=x;
        const T* last=data.data()+pos+cap;
        pos=(pos+1)&(cap-1);return last;
    }
    void clear()noexcept{std::fill(data.begin(),data.end(),T(0));pos=0;}
    std::size_t bytes()const noexcept{return data.capacity()*sizeof(T);}
};
struct Base{
    virtual ~Base()=default;
    virtual bool run(const double*,double*,std::size_t,double)noexcept=0;
    virtual void reset()noexcept=0;
    virtual unsigned latency()const noexcept=0;
    virtual std::size_t bytes()const noexcept=0;
};
template<class T> struct Kernel final:Base{
    unsigned factor,kind,R,D;
    bool folded;
    Ring<T> input,high;
    std::vector<T> phase,dec;
    Kernel(unsigned f,unsigned k,unsigned profile):factor(f),kind(k),
        R(f==1?0:profile==3?64:16),D(f==1?0:(profile==3?192:96)*f),
        folded(profile>=2),input(2*R+1),high(2*D+1),phase(f*2*R),dec(D?2*D+1:0){
        if(f==1)return;
        for(unsigned p=1;p<f;++p){
            std::vector<double> tmp(2*R);double sum=0.;
            for(int j=0;j<int(2*R);++j){
                const double x=double(p)/f-(j-int(R)+1);
                tmp[j]=sinc(x)*window(x/R);sum+=tmp[j];
            }
            for(unsigned j=0;j<2*R;++j)phase[p*2*R+j]=T(tmp[j]/sum);
        }
        // Enforce coefficient symmetry explicitly before quantization.
        std::vector<double> tmp(D+1);double total=0.,fc=(profile==3?.497:.49)/f;
        for(unsigned j=0;j<=D;++j){
            tmp[j]=2*fc*sinc(2*fc*j)*window(double(j)/D);
            total+=(j?2.:1.)*tmp[j];
        }
        for(unsigned j=0;j<=D;++j)dec[D-j]=dec[D+j]=T(tmp[j]/total);
    }
    unsigned latency()const noexcept override{return R+D/factor;}
    std::size_t bytes()const noexcept override{
        return sizeof(*this)+input.bytes()+high.bytes()+(phase.capacity()+dec.capacity())*sizeof(T);
    }
    void reset()noexcept override{input.clear();high.clear();}
    T shape(T x)const noexcept{
        if(kind==0)return std::tanh(x);
        x=std::clamp(x,T(-3),T(3));const T s=x*x;
        return x*(T(27)+s)/(T(27)+T(9)*s);
    }
    T tick(T x,T drive)noexcept{
        if(factor==1)return shape(x*drive);
        const T* last=input.push(x);
        const T* h=high.push(shape(last[-int(R)]*drive));
        T y=0;
        if(folded){
            const T* mid=h-D;
            y=dec[D]*mid[0];
            for(unsigned j=1;j<=D;++j)y+=dec[D+j]*(mid[-int(j)]+mid[j]);
        }else{
            const T* begin=h-2*D;
            for(unsigned j=0;j<=2*D;++j)y+=dec[j]*begin[j];
        }
        // These phases are later than the output's high-rate timestamp.
        // Generate only after reading the decimator output.
        const T* begin=last-2*R+1;
        for(unsigned p=1;p<factor;++p){
            T z=0;const T* taps=phase.data()+p*2*R;
            for(unsigned j=0;j<2*R;++j)z+=taps[j]*begin[j];
            high.push(shape(z*drive));
        }
        return y;
    }
    bool run(const double* in,double* out,std::size_t n,double drive)noexcept override{
        if(!in||!out||!n||n>65536||!std::isfinite(drive)||drive<1||drive>5)return false;
        // Validate before touching history. Bounded normalized research
        // domain, not the full signal IR domain.
        for(std::size_t i=0;i<n;++i)if(!std::isfinite(in[i])||std::abs(in[i])>1.)return false;
        for(std::size_t i=0;i<n;++i)out[i]=double(tick(T(in[i]),T(drive)));
        return true;
    }
};
#if defined(_WIN32)
#define EXPORT extern "C" __declspec(dllexport)
#else
#define EXPORT extern "C"
#endif
EXPORT void* stream_create(unsigned f,unsigned bits,unsigned kind,unsigned profile)noexcept{
    if((f!=1&&f!=2&&f!=4)||(bits!=32&&bits!=64)||kind>1||profile>3||(f==1?profile!=0:profile==0))return nullptr;
    try{return bits==32?static_cast<Base*>(new Kernel<float>(f,kind,profile)):static_cast<Base*>(new Kernel<double>(f,kind,profile));}
    catch(...){return nullptr;}
}
EXPORT void stream_destroy(void* h)noexcept{delete static_cast<Base*>(h);}
EXPORT unsigned stream_latency(void* h)noexcept{return h?static_cast<Base*>(h)->latency():0;}
EXPORT std::size_t stream_bytes(void* h)noexcept{return h?static_cast<Base*>(h)->bytes():0;}
EXPORT void stream_reset(void* h)noexcept{if(h)static_cast<Base*>(h)->reset();}
EXPORT int stream_run(void* h,const double* in,double* out,std::size_t n,double drive)noexcept{
    return h&&static_cast<Base*>(h)->run(in,out,n,drive);
}
'''
