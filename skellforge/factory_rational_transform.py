"""Exact rational transfer-function fusion and cancellation for research graphs.

Only fully wet, constant-coefficient causal linear recurrence descriptors are
accepted. The proof works on the exact rational values of the stored binary64
coefficients, not a fitted approximation. No automatic replacement of product
graphs, control IDs, saved states or automation is permitted.
"""
from __future__ import annotations
from fractions import Fraction
from dataclasses import asdict
import math
import platform
from .factory_capability_synthesis import Recurrence,load_capability
from .factory_generalization import _hash,_fixtures
from .factory_discovery_memory import input_digest,target_digest
from .factory_unified_dsp import Stage,compile_graph
from .factory_engineering import qualify
from .factory_transformations import _pair_measure
from .factory_signal_ir import compile_signal

def _trim(p):
    p=list(p)
    while len(p)>1 and p[-1]==0:p.pop()
    return tuple(p) or (Fraction(0),)

def _mul(a,b):
    p=[Fraction(0)]*(len(a)+len(b)-1)
    for i,x in enumerate(a):
        for j,y in enumerate(b):p[i+j]+=x*y
    return _trim(p)

def _divide(a,b):
    a=list(_trim(a));b=_trim(b)
    if b==(0,):raise ValueError('Zero polynomial divisor')
    q=[Fraction(0)]*max(1,len(a)-len(b)+1)
    while len(a)>=len(b) and any(a):
        k=len(a)-len(b);v=a[-1]/b[-1];q[k]=v
        for i,c in enumerate(b):a[k+i]-=v*c
        a=list(_trim(a))
    return _trim(q),_trim(a)

def _gcd(a,b):
    while b!=(0,):
        _,r=_divide(a,b);a,b=b,r
    if a==(0,):return (Fraction(1),)
    return tuple(v/a[-1] for v in a)

def _rational(cap):
    cap.certificate()
    return _trim(Fraction(v) for v in cap.feedforward),_trim([Fraction(1)]+[-Fraction(v) for v in cap.feedback])

def _record(p):
    return [[v.numerator,v.denominator] for v in p]

def _exact_float(v):
    x=float(v)
    if not math.isfinite(x) or Fraction(x)!=v:raise ValueError('Coefficient not exactly representable as binary64')
    return x

def _recurrence(n,d):
    if not d[0]:raise ValueError('Noncausal rational denominator')
    n=tuple(v/d[0] for v in n);d=tuple(v/d[0] for v in d)
    cap=Recurrence(tuple(_exact_float(v) for v in n),tuple(_exact_float(-v) for v in d[1:]))
    cap.certificate()
    return cap

def _bound(caps):
    # Scale the ideal bounds through each stage. Restrict intermediate
    # inputs to the certificate domain, not merely the final output.
    bound=Fraction(1)
    for i,cap in enumerate(caps):
        cap.certificate()
        if bound>1:raise ValueError('Intermediate exceeds certified unit-input domain')
        b=sum(map(abs,map(Fraction,cap.feedforward)),Fraction(0))
        a=sum(map(abs,map(Fraction,cap.feedback)),Fraction(0))
        bound=bound*b/(1-a)
    return bound

def _row(caps,kind):
    stages=[Stage('linear_'+str(i+1),'signal',c.source()) for i,c in enumerate(caps)]
    g=compile_graph(stages)
    return {'kind':kind,'stages':[asdict(s) for s in stages],'graph_sha256':g['sha256'],
            'registers':sum(compile_signal(s.source)[8] for s in stages),
            'state_slots':sum(len(c.feedforward)-1+len(c.feedback) for c in caps),
            'stage_count':len(stages)}

def _graph(row):
    g=compile_graph([Stage(**s) for s in row['stages']])
    if g['sha256']!=row['graph_sha256']:raise ValueError('Rational graph fingerprint mismatch')
    return g

def enumerate_forms(descriptors):
    descriptors=tuple(descriptors)
    if not 2<=len(descriptors)<=4:raise ValueError('Use two to four certified recurrence descriptors')
    caps=[load_capability(d) for d in descriptors]
    cascade_bound=_bound(caps)
    n,d=(Fraction(1),),(Fraction(1),)
    for cap in caps:
        p,q=_rational(cap);n,d=_mul(n,p),_mul(d,q)
    baseline=_row(caps,'cascade')
    rows=[baseline];rejected=[]
    g=_gcd(n,d)
    nr,r1=_divide(n,g);dr,r2=_divide(d,g)
    if r1!=(0,) or r2!=(0,):raise ValueError('Inexact polynomial cancellation')
    for kind,p,q in [('fused',n,d),('cancelled',nr,dr)]:
        if kind=='cancelled' and len(g)==1:continue
        try:
            cap=_recurrence(p,q)
            np,dq=_rational(cap)
            # Exact polynomial identity: Hcandidate == Hcascade.
            if _mul(np,d)!=_mul(n,dq):raise ValueError('Cross-product identity failed')
            row=_row([cap],kind)
            if any(r['graph_sha256']==row['graph_sha256'] for r in rows):continue
            row['descriptor']=cap.descriptor()
            row['proof']={'arithmetic':'exact rational coefficients; ideal zero-state causal system',
                          'original_numerator':_record(n),'original_denominator':_record(d),
                          'candidate_numerator':_record(np),'candidate_denominator':_record(dq),
                          'cancelled_factor':_record(g if kind=='cancelled' else (Fraction(1),)),
                          'cross_product_equal':True,'cascade_unit_input_bound':_record((cascade_bound,))[0]}
            rows.append(row)
        except ValueError as exc:
            rejected.append({'kind':kind,'reason':str(exc)})
    return rows,rejected

def discover(descriptors,benchmark,*,training_rate=48000):
    """Choose a representation by measured prepared native execution.
    Holdout rates are unavailable to this selection stage."""
    if not math.isfinite(training_rate) or not 8000<=training_rate<=192000:
        raise ValueError('Invalid training rate')
    descriptors=list(descriptors)
    rows,rejected=enumerate_forms(descriptors);base=rows[0];g=_graph(base)
    trials=[]
    for row in rows[1:]:
        timing=_pair_measure(benchmark,g['capsule'],_graph(row)['capsule'],training_rate)
        trials.append({'candidate':row,'training_timing':timing})
    viable=[t for t in trials if t['candidate']['registers']<base['registers']
            or t['candidate']['state_slots']<base['state_slots']]
    best=min(viable,key=lambda t:(t['training_timing']['candidate_median']/t['training_timing']['baseline_median'],
                                t['candidate']['state_slots'],t['candidate']['graph_sha256'])) if viable else None
    data={'schema':1,'descriptors':descriptors,'baseline':base,'selected':best['candidate'] if best else base,
          'training_rate':training_rate,'trials':trials,'rejected':rejected,'machine':platform.machine(),
          'platform':platform.platform(),'release_qualified':False}
    return {'plan':data,'sha256':_hash(data)}

def _reference(caps,samples):
    # Independent direct history oracle; no polynomial fusion or native IR.
    x=list(samples)
    for cap in caps:
        y=[]
        for i in range(len(x)):
            y.append(math.fsum([c*x[i-k] for k,c in enumerate(cap.feedforward) if i>=k]+
                               [c*y[i-k] for k,c in enumerate(cap.feedback,1) if i>=k]))
        x=y
    return x

def qualify_fusion(render,benchmark,frozen,holdout,*,ledger,prior_inputs=()):
    p=frozen['plan']
    if frozen['sha256']!=_hash(p) or p['schema']!=1:raise ValueError('Fusion plan changed')
    rows,_=enumerate_forms(p['descriptors'])
    if _hash(p['baseline'])!=_hash(rows[0]) or not any(_hash(p['selected'])==_hash(r) for r in rows):
        raise ValueError('Unknown rational transformation')
    held,_=_fixtures(holdout,prior_inputs)
    rates=sorted({r for r,_,_ in held})
    if len(rates)<2 or p['training_rate'] in rates:raise ValueError('Require two fresh timing rates')
    if ledger is None:raise ValueError('Holdout ledger required')
    hashes=[input_digest(x) for _,x,_ in held];ledger.consume(hashes,frozen['sha256'])
    caps=[load_capability(d) for d in p['descriptors']]
    a,b=(_graph(p[k]) for k in ('baseline','selected'))
    worst=0.;reference_error=0.;cases=0
    for rate,x,_ in held:
        for signal in (x,[1.]+[0.]*8191,[-1.]*8192,[(-1.)**i for i in range(8192)]):
            expected=_reference(caps,signal)
            for block in (17,256):
                u=render(a['capsule'],rate,signal,block);v=render(b['capsule'],rate,signal,block)
                if len(u)!=len(signal) or len(v)!=len(signal) or any(not math.isfinite(t) for t in u+v):
                    raise ValueError('Invalid native fusion output')
                worst=max(worst,max(abs(s-t) for s,t in zip(u,v)))
                reference_error=max(reference_error,max(abs(s-t) for s,t in zip(v,expected)))
                cases+=1
    safe=all(qualify(render,g['capsule'],r) for g in (a,b) for r in rates)
    timing=[_pair_measure(benchmark,a['capsule'],b['capsule'],r) for r in rates]
    equivalent=safe and worst<=1e-10 and reference_error<=1e-10
    promoted=(equivalent and a['sha256']!=b['sha256'] and
              all(t['candidate_median']<=.95*t['baseline_median'] for t in timing))
    return {'schema':1,'kind':'rational-fusion-qualification','plan_sha256':frozen['sha256'],
            'baseline':p['baseline'],'challenger':p['selected'],'accepted':p['selected'] if promoted else p['baseline'],
            'equivalent':equivalent,'promoted':promoted,'semantic_cases':cases,
            'native_difference':worst,'reference_difference':reference_error,'adversarial_pass':safe,
            'timing':timing,'holdout_inputs':hashes,'holdout_fixtures':[target_digest(*v) for v in held],
            'machine':platform.machine(),'platform':platform.platform(),
            'release_qualified':False,'listening_verified':False}
