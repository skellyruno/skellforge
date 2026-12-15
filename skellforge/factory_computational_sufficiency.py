"""Operation-level sufficiency search for a protected causal FIR schedule.

Proof concerns the *additional* real-arithmetic error from removing
symmetric tap pairs, not total error versus an ideal nonlinear processor.
No change to the existing streaming engine or production products.
"""
from __future__ import annotations
import math,statistics,hashlib,struct
from .factory_streaming_quality import CPP as STREAM_CPP,N
from .factory_audio_quality import measure_tone_output
from .factory_generalization import _hash

LIMITS=(1e-5,1e-4,1e-3)
BUDGETS=(1e-6,1e-5,1e-4,1e-3)
POOL=(('full',0.),)+tuple((mode,b) for mode in ('tail','sparse') for b in BUDGETS)
QUALITY_FLOORS=(-25.,-45.,-65.)
ROUNDING_MARGIN=2e-12
PROFILE=('tanh',64,2,'ultra-folded')

def plan_pairs(coeffs,mode,budget):
    """Center stays unchanged. Pair removal uses absolute coefficient mass.

    Given |wet[n]|<=1, removing both members of a symmetric pair adds
    at most 2|h[j]| pointwise real-arithmetic output error, regardless
    of the input. No cancellation credit. Budget is not an RMS estimate.
    """
    coeffs=tuple(coeffs)
    if (mode,budget) not in POOL or not 1<=len(coeffs)<=769 or any(not math.isfinite(v) for v in coeffs):
        raise ValueError('Invalid plan inputs')
    order=range(len(coeffs)-1,0,-1) if mode=='tail' else sorted(range(1,len(coeffs)),key=lambda j:(abs(coeffs[j]),j))
    removed=[]
    if mode!='full':
        for j in order:
            if math.fsum(2*abs(coeffs[k]) for k in (*removed,j))>budget:break
            removed.append(j)
    removed=tuple(sorted(removed))
    kept=tuple(j for j in range(1,len(coeffs)) if j not in set(removed))
    bound=math.fsum(2*abs(coeffs[j]) for j in removed)
    return {'mode':mode,'budget':budget,'removed':list(removed),'kept':list(kept),
            'analytic_error_bound':bound,'original_multiplications':len(coeffs),
            'retained_multiplications':1+len(kept),'coefficient_sha256':hashlib.sha256(struct.pack('<%dd'%len(coeffs),*coeffs)).hexdigest()}

def fixture(rate,seed,kind):
    if rate not in (44100,48000,96000) or type(seed)!=int or not 0<=seed<10000 or kind not in ('burst','noise','tones','steps'):
        raise ValueError('Invalid fixture')
    import random
    rng=random.Random(seed);n=4096
    x=[]
    for i in range(n):
        t=i/rate
        if kind=='burst':
            level=.85 if (i//173+seed)%4<2 else .04
            v=level*(.7*math.sin(2*math.pi*(177+seed)*t)+.3*math.cos(2*math.pi*3931*t))
        elif kind=='noise':v=.92*rng.uniform(-1,1)
        elif kind=='tones':v=.5*math.sin(2*math.pi*(237+seed)*t)+.31*math.sin(2*math.pi*.43*rate*t)
        else:v=(-.95 if (i//71)%2 else .95) if 300<i<n-300 else 0.
        x.append(v)
    return x

def _validate(rows):
    rows=tuple(tuple(r) for r in rows)
    if not 2<=len(rows)<=8 or len(set(rows))!=len(rows):raise ValueError('Distinct fixtures required')
    for rate,seed,kind,drive in rows:
        fixture(rate,seed,kind)
        if not math.isfinite(drive) or not 1<=drive<=5:raise ValueError('Invalid drive')
    return rows

def _measure(render,plan,rows):
    results=[]
    for rate,seed,kind,drive in rows:
        x=fixture(rate,seed,kind)
        reference,output,base_times,times,latency,memory=render(plan,x,drive)
        if len(reference)!=len(x) or len(output)!=len(x) or any(not math.isfinite(v) for v in reference+output):
            raise ValueError('Invalid native output')
        if len(base_times)!=5 or len(times)!=5 or any(not math.isfinite(v) or v<=0 for v in base_times+times):
            raise ValueError('Invalid native timings')
        if latency!=256 or not 0<memory<=65536:raise ValueError('Resource constraint')
        error=max(abs(a-b) for a,b in zip(reference,output))
        if error>plan['analytic_error_bound']+ROUNDING_MARGIN:
            raise ValueError('Observed error exceeds tap-removal bound plus rounding allowance')
        a=statistics.median(base_times);b=statistics.median(times)
        results.append({'fixture':[rate,seed,kind,drive],'max_error':error,'base_times':base_times,'times':times,
                        'cost_ratio':b/a,'median_ns_frame':b,'latency_samples':latency,'prepared_bytes':memory})
    return {'plan':plan,'metrics':results,'worst_ratio':max(v['cost_ratio'] for v in results),
            'worst_error':max(v['max_error'] for v in results)}

def discover(render,coeffs,training):
    rows=_validate(training)
    trials=[_measure(render,plan_pairs(coeffs,*c),rows) for c in POOL]
    choices=[]
    for limit in LIMITS:
        feasible=[v for v in trials if v['plan']['mode']!='full' and
                  v['plan']['analytic_error_bound']+ROUNDING_MARGIN<=limit and v['worst_ratio']<=.95]
        best=min(feasible,key=lambda v:(v['worst_ratio'],v['plan']['retained_multiplications'],v['plan']['mode']),default=None)
        choices.append({'additional_error_limit':limit,'selected':best['plan'] if best else None})
    p={'protocol':'bounded-tap-sufficiency-v1','training':[list(r) for r in rows],'choices':choices,'trials':trials,
       'profile':list(PROFILE),'absolute_quality_floors':list(QUALITY_FLOORS)}
    return {'plan':p,'sha256':_hash(p)}

def qualify(render,coeffs,frozen,holdout,tone_render,tones):
    p=frozen['plan']
    if frozen['sha256']!=_hash(p) or p['protocol']!='bounded-tap-sufficiency-v1':raise ValueError('Changed plan')
    rows=_validate(holdout)
    if {r[1] for r in rows}&{r[1] for r in p['training']} or len({r[0] for r in rows})<2:
        raise ValueError('Need fresh seeds and rates')
    if len(tones)<2 or len({v[1] for v in tones})!=len(tones):raise ValueError('Distinct tone fixtures required')
    audit=[_measure(render,plan_pairs(coeffs,*c),rows) for c in POOL]
    results=[]
    for choice in p['choices']:
        limit=choice['additional_error_limit'];selected=choice['selected']
        row=next((v for v in audit if v['plan']==selected),None)
        feasible=[v for v in audit if v['plan']['mode']!='full' and v['plan']['analytic_error_bound']+ROUNDING_MARGIN<=limit and v['worst_ratio']<=.95]
        oracle=min(feasible,key=lambda v:(v['worst_ratio'],v['plan']['retained_multiplications'],v['plan']['mode']),default=None)
        ok=row is not None and row in feasible
        results.append({'additional_error_limit':limit,'selected':selected,'accepted':selected if ok else None,
                        'worst_ratio':row['worst_ratio'] if row else None,'worst_error':row['worst_error'] if row else None,
                        'oracle_plan':oracle['plan'] if oracle else None,
                        'cost_regret_ratio':row['worst_ratio']/oracle['worst_ratio']-1 if ok and oracle else None})
    # Absolute nonlinear quality is independent of the incremental budget.
    # Never promote an approximation just because it resembles a poor base.
    absolute=[]
    plans=[plan_pairs(coeffs,'full',0.)]+[r['accepted'] for r in results if r['accepted']]
    for plan in plans:
        if any(v['plan']==plan for v in absolute):continue
        m=[]
        for rate,k,a,d in tones:
            x=[a*math.sin(2*math.pi*k*i/N) for i in range(N)]
            output=tone_render(plan,x,d)
            m.append(measure_tone_output(output,rate,k,a,d,2,n=N))
        worst=max(max(v['reference_error_db'],v['out_of_harmonic_energy_db']) for v in m)
        absolute.append({'plan':plan,'metrics':m,'worst_quality_db':worst,
                         'absolute_passes':[v for v in QUALITY_FLOORS if worst<=v]})
    return {'plan_sha256':frozen['sha256'],'holdout':[list(r) for r in rows],'audit':audit,'results':results,
            'absolute_quality':absolute,'release_qualified':False,'listening_approved':False}

def native_source():
    """Derive a separate experimental source from the exact R13 kernel."""
    s=STREAM_CPP
    def replace(a,b):
        nonlocal s
        if s.count(a)!=1:raise ValueError('Protected streaming source changed')
        s=s.replace(a,b)
    replace('    virtual std::size_t bytes()const noexcept=0;',
        '    virtual std::size_t bytes()const noexcept=0;\n    virtual unsigned pairs()const noexcept=0;\n    virtual double coefficient(unsigned)const noexcept=0;\n    virtual bool configure(const unsigned*,unsigned,unsigned)noexcept=0;')
    replace('    std::vector<T> phase,dec;',
        '    std::vector<T> phase,dec;\n    std::vector<unsigned> active;\n    unsigned mode=0,lastPair=0;')
    replace('        if(f==1)return;',
        '        if(f==1)return;\n        lastPair=D;active.reserve(D);')
    replace('    unsigned latency()const noexcept override{return R+D/factor;}',
        '''    unsigned pairs()const noexcept override{return D;}
    double coefficient(unsigned j)const noexcept override{return j<=D&&D?double(dec[D+j]):0.;}
    bool configure(const unsigned* ids,unsigned n,unsigned method)noexcept override{
        if(method>2||n>D||(n&&!ids)||!folded)return false;
        for(unsigned j=0;j<n;++j)if(!ids[j]||ids[j]>D||(j&&ids[j]<=ids[j-1]))return false;
        if(method==0&&n!=D)return false;
        if(method<=1)for(unsigned j=0;j<n;++j)if(ids[j]!=j+1)return false;
        active.clear();
        if(method==2)for(unsigned j=0;j<n;++j)active.push_back(ids[j]);
        mode=method;lastPair=n;return true;
    }
    unsigned latency()const noexcept override{return R+D/factor;}''')
    replace('(phase.capacity()+dec.capacity())*sizeof(T);','(phase.capacity()+dec.capacity())*sizeof(T)+active.capacity()*sizeof(unsigned);')
    replace('            for(unsigned j=1;j<=D;++j)y+=dec[D+j]*(mid[-int(j)]+mid[j]);',
        '''            if(mode==2){
                for(unsigned j:active)y+=dec[D+j]*(mid[-int(j)]+mid[j]);
            }else{
                for(unsigned j=1;j<=lastPair;++j)y+=dec[D+j]*(mid[-int(j)]+mid[j]);
            }''')
    return s+'''
EXPORT unsigned suff_pairs(void* h)noexcept{return h?static_cast<Base*>(h)->pairs():0;}
EXPORT double suff_coefficient(void* h,unsigned j)noexcept{return h?static_cast<Base*>(h)->coefficient(j):0.;}
EXPORT int suff_configure(void* h,const unsigned* ids,unsigned n,unsigned method)noexcept{
    return h&&static_cast<Base*>(h)->configure(ids,n,method);
}
'''
