"""Quality-constrained native saturation search (offline periodic blocks).

A bounded finite search over math kernel, internal precision and sampling
factor. Full prepared kernel timing includes base-rate interpolation,
nonlinearity and decimation. No streaming/latency or VST3 claim.
"""
from __future__ import annotations
import itertools
import math
import statistics
from .factory_audio_quality import measure_tone_output
from .factory_generalization import _hash

CANDIDATES=tuple(itertools.product(('tanh','rational'),(32,64),(1,2,4)))
WIDE_CANDIDATES=tuple(c+('wide',) for c in CANDIDATES if c[2]>1)
FLOORS=(-25.,-45.,-65.)
N=512

def _rows(fixtures):
    rows=tuple(tuple(r) for r in fixtures)
    if not 2<=len(rows)<=8 or len(set(rows))!=len(rows):
        raise ValueError('Need distinct fixtures')
    for rate,k,a,d in rows:
        if rate not in (44100,48000) or not isinstance(k,int) or not 0<k<N//2 or not 0<a<=1 or not 1<=d<=5:
            raise ValueError('Invalid fixture')
    return rows

def _measure(render,candidate,row):
    rate,k,a,d=row
    x=[a*math.sin(2*math.pi*k*i/N) for i in range(N)]
    output,elapsed=render(candidate,x,d)
    if len(elapsed)!=5 or any(not math.isfinite(v) or v<=0 for v in elapsed):
        raise ValueError('Require five measured costs')
    m=measure_tone_output(output,rate,k,a,d,candidate[2],n=N)
    return {**m,'cost_ns_per_frame':list(elapsed),'median_ns_per_frame':statistics.median(elapsed)}

def _quality(metrics):
    return max(max(x['reference_error_db'],x['out_of_harmonic_energy_db']) for x in metrics)

def _cost(metrics):
    return max(x['median_ns_per_frame'] for x in metrics)

def discover(render,training,*,candidates=CANDIDATES):
    rows=_rows(training)
    candidates=tuple(tuple(c) for c in candidates)
    if not candidates or len(set(candidates))!=len(candidates) or any(c not in CANDIDATES+WIDE_CANDIDATES for c in candidates):
        raise ValueError('Invalid candidate pool')
    trials=[]
    for c in candidates:
        m=[_measure(render,c,row) for row in rows]
        trials.append({'candidate':list(c),'metrics':m,'worst_quality_db':_quality(m),'worst_median_cost':_cost(m)})
    # A fixed 3 dB development guard. A failed holdout never silently
    # changes the frozen candidate. Reject rather than use an unsafe fallback.
    choices=[]
    for floor in FLOORS:
        feasible=[v for v in trials if v['worst_quality_db']<=floor-3.]
        winner=min(feasible,key=lambda v:(v['worst_median_cost'],v['worst_quality_db'],v['candidate'])) if feasible else None
        choices.append({'floor_db':floor,'selected':winner['candidate'] if winner else None})
    plan={'schema':1,'protocol':'native-periodic-cost-v1','training':[list(r) for r in rows],
          'guard_db':3.,'choices':choices,'trials':trials,'candidates':[list(c) for c in candidates]}
    return {'plan':plan,'sha256':_hash(plan)}

def qualify(render,frozen,holdout):
    p=frozen['plan']
    if frozen['sha256']!=_hash(p) or p['protocol']!='native-periodic-cost-v1':
        raise ValueError('Changed plan')
    rows=_rows(holdout)
    if set(rows)&{tuple(r) for r in p['training']} or {r[1] for r in rows}&{r[1] for r in p['training']}:
        raise ValueError('Require previously unused tone bins')
    if len({r[0] for r in rows})<2:raise ValueError('Need two sample rates')
    # Full audit, isolated from discovery: quantify regret versus the
    # cheapest feasible candidate on holdout. Never use oracle to retune.
    pool=tuple(tuple(c) for c in p.get('candidates',CANDIDATES))
    if not pool or len(set(pool))!=len(pool) or any(c not in CANDIDATES+WIDE_CANDIDATES for c in pool):raise ValueError('Invalid frozen pool')
    audit=[]
    for c in pool:
        m=[_measure(render,c,r) for r in rows]
        audit.append({'candidate':list(c),'metrics':m,'worst_quality_db':_quality(m),'worst_median_cost':_cost(m)})
    results=[]
    for choice in p['choices']:
        floor=choice['floor_db'];selected=choice['selected']
        row=next((v for v in audit if v['candidate']==selected),None)
        feasible=[v for v in audit if v['worst_quality_db']<=floor]
        oracle=min(feasible,key=lambda v:(v['worst_median_cost'],v['worst_quality_db'],v['candidate'])) if feasible else None
        ok=row is not None and row['worst_quality_db']<=floor
        results.append({'floor_db':floor,'selected':selected,'accepted':selected if ok else None,
                        'holdout_quality_db':row['worst_quality_db'] if row else None,
                        'holdout_cost_ns_frame':row['worst_median_cost'] if row else None,
                        'oracle':oracle['candidate'] if oracle else None,
                        'oracle_cost_ns_frame':oracle['worst_median_cost'] if oracle else None,
                        'cost_regret_ratio':row['worst_median_cost']/oracle['worst_median_cost']-1 if ok and oracle else None})
    return {'plan_sha256':frozen['sha256'],'holdout':[list(r) for r in rows],
            'results':results,'audit':audit,'release_qualified':False,'listening_approved':False}

CPP=r'''
#include <array>
#include <cmath>
#include <cstddef>
#include <algorithm>
#include <new>
#include <cstdint>
constexpr unsigned N=512,Max=4*N,Radius=16,MaxDec=96*4;
constexpr double pi=3.14159265358979323846;
static double sinc(double x){return x==0.?1.:std::sin(pi*x)/(pi*x);}
static double window(double x){return .42+.5*std::cos(pi*x)+.08*std::cos(2*pi*x);}
struct Base {virtual ~Base()=default;virtual bool run(const double*,double*,double)noexcept=0;};
template<class T> struct Kernel final:Base{
    unsigned factor,kind,decRadius;
    std::array<std::array<T,2*Radius>,4> phase{};
    std::array<T,2*MaxDec+1> dec{};
    std::array<T,Max> wet{};
    Kernel(unsigned f,unsigned k,unsigned profile):factor(f),kind(k),decRadius((profile?96:24)*f){
        for(unsigned p=1;p<f;++p){
            std::array<double,2*Radius> coeff{};double total=0.;
            for(int j=0;j<int(2*Radius);++j){
                double x=double(p)/f-(j-int(Radius)+1);
                coeff[j]=sinc(x)*window(x/Radius);total+=coeff[j];
            }
            for(unsigned j=0;j<2*Radius;++j)phase[p][j]=T(coeff[j]/total);
        }
        std::array<double,2*MaxDec+1> coeff{};double total=0.,fc=(profile?.49:.46)/f;
        for(int j=-int(decRadius);j<=int(decRadius);++j){
            const unsigned i=j+decRadius;
            coeff[i]=2*fc*sinc(2*fc*j)*window(double(j)/decRadius);total+=coeff[i];
        }
        for(unsigned i=0;i<=2*decRadius;++i)dec[i]=T(coeff[i]/total);
    }
    T shape(T x)const noexcept{
        if(kind==0)return std::tanh(x);
        // Bounded competing approximation, not an exact tanh replacement.
        x=std::clamp(x,T(-3),T(3));const T s=x*x;
        return x*(T(27)+s)/(T(27)+T(9)*s);
    }
    bool run(const double* in,double* out,double drive)noexcept override{
        if(!in||!out||!std::isfinite(drive)||drive<1||drive>5)return false;
        for(unsigned i=0;i<N;++i)if(!std::isfinite(in[i])||std::abs(in[i])>1.)return false;
        const T d=T(drive);
        if(factor==1){
            for(unsigned i=0;i<N;++i)out[i]=double(shape(T(in[i])*d));
            return true;
        }
        // Periodic centered interpolation on the SAME 512 base samples.
        // Not a real-time causal kernel: wrap-around is the lab boundary.
        for(unsigned i=0;i<N;++i){
            wet[i*factor]=shape(T(in[i])*d);
            for(unsigned p=1;p<factor;++p){
                T a=0;
                for(int j=0;j<int(2*Radius);++j)
                    a+=phase[p][j]*T(in[(i+N+j-Radius+1)%N]);
                wet[i*factor+p]=shape(a*d);
            }
        }
        const unsigned high=N*factor;
        for(unsigned i=0;i<N;++i){
            T y=0;
            for(unsigned j=0;j<=2*decRadius;++j)
                y+=dec[j]*wet[(i*factor+high+j-decRadius)%high];
            out[i]=double(y);
        }
        return true;
    }
};
#if defined(_WIN32)
#define EXPORT extern "C" __declspec(dllexport)
#else
#define EXPORT extern "C"
#endif
EXPORT void* quality_create(unsigned factor,unsigned bits,unsigned kind,unsigned profile)noexcept{
    if((factor!=1&&factor!=2&&factor!=4)||(bits!=32&&bits!=64)||kind>1||profile>1||(factor==1&&profile))return nullptr;
    try{return bits==32?static_cast<Base*>(new(std::nothrow)Kernel<float>(factor,kind,profile)):
        static_cast<Base*>(new(std::nothrow)Kernel<double>(factor,kind,profile));}catch(...){return nullptr;}
}
EXPORT void quality_destroy(void* p)noexcept{delete static_cast<Base*>(p);}
EXPORT int quality_run(void* p,const double* in,double* out,double drive,unsigned repetitions)noexcept{
    if(!p||!repetitions||repetitions>256)return 0;
    for(unsigned i=0;i<repetitions;++i)if(!static_cast<Base*>(p)->run(in,out,drive))return 0;
    return 1;
}
'''
