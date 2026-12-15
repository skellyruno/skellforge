"""Failure-driven coefficient representation extension, research only.

An exact dyadic rational coefficient can sometimes be decomposed into a
short sum of representable binary64 constants. Lower as separate products
(not a folded constant sum). The transfer proof is in ideal arithmetic;
native rounding and sanitizer behavior require separate qualification.
"""
from __future__ import annotations
from fractions import Fraction
from dataclasses import asdict
import math
from .factory_capability_synthesis import load_capability
from .factory_rational_transform import (_bound,_rational,_mul,_divide,_gcd,_record,
                                         _row,_graph,_reference)
from .factory_experiment_intelligence import preflight
from .factory_signal_ir import compile_signal
from .factory_unified_dsp import Stage,compile_graph
from .factory_transformations import _pair_measure
from .factory_generalization import _hash,_fixtures
from .factory_discovery_memory import input_digest,target_digest
from .factory_engineering import qualify

def split_coefficient(value,max_parts=4):
    """Exact finite dyadic expansion with the existing IR constant limits."""
    if type(max_parts)!=int or not 1<=max_parts<=4:raise ValueError('Invalid part budget')
    r=Fraction(value)
    if r.denominator & (r.denominator-1):raise ValueError('Non-dyadic coefficient')
    parts=[]
    for _ in range(max_parts):
        if not r:break
        v=float(r)
        if not math.isfinite(v) or not 1e-30<=abs(v)<=16:
            raise ValueError('Coefficient part outside native constant domain')
        parts.append(v);r-=Fraction(v)
    if r:raise ValueError('Exact coefficient part budget exceeded')
    return tuple(parts) or (0.,)

def _lower(n,d):
    if not d[0]:raise ValueError('Noncausal denominator')
    b=tuple(v/d[0] for v in n);a=tuple(-v/d[0] for v in d[1:])
    nx=len(b)-1;ny=len(a)
    if not 0<=nx<=2 or not 0<=ny<=2:raise ValueError('State budget exceeded')
    bp=[split_coefficient(v) for v in b];ap=[split_coefficient(v) for v in a]
    if any(sum(map(Fraction,p),Fraction(0))!=v for p,v in zip(bp+ap,b+a)):
        raise ValueError('Coefficient identity failed')
    # Bound all partial products and sums using absolute *parts*, not just
    # the reconstructed coefficients. Keep the original conservative limits.
    gain=sum((abs(Fraction(v)) for p in bp for v in p),Fraction(0))
    rho=sum((abs(Fraction(v)) for p in ap for v in p),Fraction(0))
    if rho>=Fraction(98,100):raise ValueError('No conservative contraction certificate')
    bound=gain/(1-rho)
    if bound>8:raise ValueError('Recurrence headroom exceeded')
    xs=['x']+['s'+str(i) for i in range(nx)]
    ys=['s'+str(nx+i) for i in range(ny)]
    terms=[]
    for i,(parts,var) in enumerate(zip(bp+ap,xs+ys)):
        # Do not pre-sum constants; existing compiler would round that sum.
        terms.append('t'+str(i+1)+'='+'+'.join(f'({v:.17g})*{var}' for v in parts))
    updates=[]
    if nx:
        updates.append('s0=x')
        updates.extend(f's{i}=s{i-1}' for i in range(1,nx))
    if ny:
        updates.append(f's{nx}=t0')
        updates.extend(f's{nx+i}=s{nx+i-1}' for i in range(1,ny))
    source='; '.join(terms+['t0='+'+'.join('t'+str(i+1) for i in range(len(terms))),'out=t0']+updates)
    stage=Stage('linear_1','signal',source);graph=compile_graph([stage])
    reconstructed_n=tuple(sum(map(Fraction,p),Fraction(0)) for p in bp)
    reconstructed_d=(Fraction(1),)+tuple(-sum(map(Fraction,p),Fraction(0)) for p in ap)
    return {'kind':'split-coefficient','stages':[asdict(stage)],'graph_sha256':graph['sha256'],
            'registers':compile_signal(source)[8],'state_slots':nx+ny,'stage_count':1,
            'representation':{'feedforward_parts':bp,'feedback_parts':ap,
                              'part_limit':4,'arithmetic':'exact dyadic sums in ideal arithmetic',
                              'part_feedback_l1':_record((rho,))[0],'unit_input_bound':_record((bound,))[0]},
            'numerator':_record(reconstructed_n),'denominator':_record(reconstructed_d)}

def proposals(descriptors):
    ds=list(descriptors);failure=preflight(ds)
    if not failure['blocked'] or not failure['rejection_counts'].get('exact-coefficient-representation'):
        raise ValueError('Expected blocked exact-coefficient experiment')
    caps=[load_capability(v) for v in ds];_bound(caps)
    n,d=(Fraction(1),),(Fraction(1),)
    for cap in caps:
        p,q=_rational(cap);n,d=_mul(n,p),_mul(d,q)
    g=_gcd(n,d);nr,r1=_divide(n,g);dr,r2=_divide(d,g)
    if r1!=(0,) or r2!=(0,):raise ValueError('Inexact cancellation')
    rows=[];rejected=[]
    for kind,p,q in [('fused',n,d),('cancelled',nr,dr)]:
        if kind=='cancelled' and len(g)==1:continue
        try:
            row=_lower(p,q)
            np=tuple(Fraction(*v) for v in row['numerator'])
            dq=tuple(Fraction(*v) for v in row['denominator'])
            if _mul(np,d)!=_mul(n,dq):raise ValueError('Global exact identity failed')
            if any(v['graph_sha256']==row['graph_sha256'] for v in rows):continue
            row['proof']={'kind':kind,'original_numerator':_record(n),'original_denominator':_record(d),
                          'cross_product_equal':True,'initial_state':'zero','input_peak_max':1.}
            rows.append(row)
        except ValueError as exc:rejected.append({'kind':kind,'reason':str(exc)})
    return failure,_row(caps,'cascade'),rows,rejected

def discover(descriptors,benchmark,*,training_rate=48000,prior_capability=None):
    ds=list(descriptors)
    if not math.isfinite(training_rate) or not 8000<=training_rate<=192000:raise ValueError('Invalid rate')
    failure,base,rows,rejected=proposals(ds)
    if prior_capability is not None:
        if prior_capability.get('schema')!=1 or prior_capability.get('rule')!='exact-dyadic-expansion' or prior_capability.get('release_qualified') is not False:
            raise ValueError('Invalid research capability')
        if prior_capability.get('origin_group')==failure['group']:raise ValueError('Reused discovery task')
    trials=[];g=_graph(base)
    for row in rows:
        timing=_pair_measure(benchmark,g['capsule'],_graph(row)['capsule'],training_rate)
        trials.append({'candidate':row,'timing':timing})
    best=min(trials,key=lambda t:(t['timing']['candidate_median']/t['timing']['baseline_median'],
                                  t['candidate']['registers'],t['candidate']['graph_sha256'])) if trials else None
    data={'schema':1,'descriptors':ds,'failure':failure,'baseline':base,
          'selected':best['candidate'] if best else base,'trials':trials,'rejected':rejected,
          'training_rate':training_rate,'parent_capability':prior_capability,'release_qualified':False}
    return {'plan':data,'sha256':_hash(data)}

def qualify_extension(render,benchmark,frozen,holdout,*,ledger,prior_inputs=()):
    p=frozen['plan']
    if frozen['sha256']!=_hash(p) or p['schema']!=1:raise ValueError('Extension plan changed')
    failure,base,rows,rejected=proposals(p['descriptors'])
    if _hash(failure)!=_hash(p['failure']) or _hash(base)!=_hash(p['baseline']) or not any(
            _hash(r)==_hash(p['selected']) for r in rows):
        raise ValueError('No valid failure-driven extension')
    held,_=_fixtures(holdout,prior_inputs);rates=sorted({r for r,_,_ in held})
    if len(rates)<2 or p['training_rate'] in rates:raise ValueError('Require two fresh rates')
    hashes=[input_digest(x) for _,x,_ in held]
    if ledger is None:raise ValueError('Holdout ledger required')
    ledger.consume(hashes,frozen['sha256'])
    a,b=(_graph(p[k]) for k in ('baseline','selected'))
    caps=[load_capability(v) for v in p['descriptors']]
    worst=0.;referr=0.;cases=0
    for rate,x,_ in held:
        for signal in (x,[1.]+[0.]*8191,[-1.]*8192,[(-1.)**i for i in range(8192)]):
            expected=_reference(caps,signal)
            for block in (17,256):
                u=render(a['capsule'],rate,signal,block);v=render(b['capsule'],rate,signal,block)
                if len(u)!=len(signal) or len(v)!=len(signal) or any(not math.isfinite(z) for z in u+v):
                    raise ValueError('Invalid native extension output')
                worst=max(worst,max(abs(s-t) for s,t in zip(u,v)))
                referr=max(referr,max(abs(s-t) for s,t in zip(expected,v)));cases+=1
    safe=all(qualify(render,g['capsule'],r) for g in (a,b) for r in rates)
    equivalent=safe and worst<=1e-10 and referr<=1e-10
    timing=[_pair_measure(benchmark,a['capsule'],b['capsule'],r) for r in rates]
    promoted=equivalent and all(t['candidate_median']<=.95*t['baseline_median'] for t in timing)
    # Semantic capability qualification and performance promotion are separate.
    # Even if slower, the representational rule may be useful in later search.
    capability={'schema':1,'rule':'exact-dyadic-expansion','origin_group':failure['group'],
                'source_plan':frozen['sha256'],'part_limit':4,'release_qualified':False} if equivalent else None
    return {'schema':1,'kind':'capability-evolution-qualification','plan_sha256':frozen['sha256'],
            'equivalent':equivalent,'promoted':promoted,'semantic_cases':cases,
            'native_difference':worst,'reference_difference':referr,'adversarial_pass':safe,
            'timing':timing,'accepted':p['selected'] if promoted else base,'capability':capability,
            'holdout_inputs':hashes,'holdout_fixtures':[target_digest(*v) for v in held],
            'release_qualified':False,'listening_verified':False}

def admitted_rule(frozen,result):
    """Reconstruct the transferable rule from its qualification receipt.
    Local integrity evidence, not authenticated execution attestation."""
    p=frozen['plan']
    if frozen['sha256']!=_hash(p) or result['plan_sha256']!=frozen['sha256'] or result['equivalent'] is not True or result['adversarial_pass'] is not True:
        raise ValueError('Unqualified extension')
    if result['semantic_cases']<16 or any(not math.isfinite(result[k]) or not 0<=result[k]<=1e-10 for k in ('native_difference','reference_difference')):
        raise ValueError('Invalid equivalence evidence')
    failure,_,rows,_=proposals(p['descriptors'])
    if _hash(failure)!=_hash(p['failure']) or not any(_hash(r)==_hash(p['selected']) for r in rows):
        raise ValueError('Invalid proof lineage')
    expected={'schema':1,'rule':'exact-dyadic-expansion','origin_group':failure['group'],
              'source_plan':frozen['sha256'],'part_limit':4,'release_qualified':False}
    if result['capability']!=expected:raise ValueError('Rule mismatch')
    return expected
