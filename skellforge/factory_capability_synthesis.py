"""Synthesize content-addressed stateful mathematical capabilities.

A restricted recurrence structure is inferred from paired samples, lowered
to existing signal IR, independently evaluated, and qualified on fresh data.
This is not arbitrary source invention, a new runtime opcode or a proof of
floating-point equivalence. The analytic bound applies to ideal arithmetic
with bounded input and zero initial state. A native test checks that lowering.
"""
from __future__ import annotations
from dataclasses import dataclass,asdict
import itertools
import math
from .factory_generalization import _fixtures,_graph,_score,_hash,grammar,MAX_ERROR
from .factory_failure_intelligence import _fit,_row
from .factory_unified_dsp import Stage,compile_graph
from .factory_engineering import qualify
from .factory_discovery_memory import input_digest,target_digest

@dataclass(frozen=True)
class Recurrence:
    # Coefficients of x[n], x[n-1]..., y[n-1]...
    feedforward:tuple
    feedback:tuple
    def certificate(self):
        b,a=tuple(self.feedforward),tuple(self.feedback)
        if not 1<=len(b)<=3 or not 0<=len(a)<=2 or len(b)-1+len(a)>4:
            raise ValueError('State budget exceeded')
        if any(type(v) not in (float,int) or not math.isfinite(v) or abs(v)>16 for v in a+b):
            raise ValueError('Invalid recurrence coefficient')
        rho=math.fsum(abs(v) for v in a)
        gain=math.fsum(abs(v) for v in b)
        if rho>=.98:raise ValueError('No conservative contraction certificate')
        bound=gain/(1-rho)
        # Preserve headroom for the native IR's per-operation sanitizer.
        if bound>8:raise ValueError('Recurrence headroom exceeded')
        return {'method':'absolute-coefficient invariant','feedback_l1':rho,'input_l1':gain,
                'unit_input_bound':bound,'states':len(b)-1+len(a),
                'arithmetic':'ideal real','initial_state':'zero','input_peak_max':1.}
    def source(self):
        self.certificate()
        b,a=tuple(self.feedforward),tuple(self.feedback)
        nx=len(b)-1
        terms=[f'({b[0]:.17g})*x']
        terms.extend(f'({v:.17g})*s{i}' for i,v in enumerate(b[1:]))
        terms.extend(f'({v:.17g})*s{nx+i}' for i,v in enumerate(a))
        updates=[]
        if nx:
            updates.append('s0=x')
            updates.extend(f's{i}=s{i-1}' for i in range(1,nx))
        if a:
            updates.append(f's{nx}=t0')
            updates.extend(f's{nx+i}=s{nx+i-1}' for i in range(1,len(a)))
        return '; '.join(['t0='+'+'.join(terms),'out=t0']+updates)
    def descriptor(self):
        data={'schema':1,'type':'causal-linear-recurrence','recurrence':asdict(self),
              'certificate':self.certificate(),'source':self.source(),
              'state_semantics':'simultaneous previous-frame reads; zero reset',
              'rate_semantics':'sample-index recurrence; coefficients fixed across rates'}
        data['graph_sha256']=compile_graph([Stage('capability','signal',data['source'])])['sha256']
        return {'capability':data,'sha256':_hash(data)}

def load_capability(frozen):
    """Reconstruct and recompile; never execute stored source directly."""
    d=frozen['capability']
    if frozen['sha256']!=_hash(d) or d['schema']!=1 or d['type']!='causal-linear-recurrence':
        raise ValueError('Capability fingerprint mismatch')
    r=d['recurrence']
    cap=Recurrence(tuple(r['feedforward']),tuple(r['feedback']))
    if _hash(cap.descriptor()['capability'])!=_hash(d):raise ValueError('Capability semantics mismatch')
    return cap

def reference(cap,samples):
    """Independent direct history evaluation, not the IR interpreter."""
    cap.certificate()
    x=tuple(samples)
    if any(not math.isfinite(v) or abs(v)>1 for v in x):raise ValueError('Outside certified input domain')
    y=[]
    for i in range(len(x)):
        y.append(math.fsum([v*x[i-k] for k,v in enumerate(cap.feedforward) if i>=k]+
                           [v*y[i-k] for k,v in enumerate(cap.feedback,1) if i>=k]))
    return y

def semantic_check(render,frozen,rates):
    """Finite empirical equivalence check with deterministic independent probes."""
    cap=load_capability(frozen);g=compile_graph([Stage('capability','signal',cap.source())])
    probes=([1.]+[0.]*1023,[1.]*1024,[(-1.)**i for i in range(1024)],
            [.6*math.sin(.37*i)+.3*math.cos(.119*i) for i in range(1024)])
    worst=0.;cases=0
    for rate in sorted(set(rates)):
        for x in probes:
            expected=reference(cap,x)
            for block in (17,256):
                got=render(g['capsule'],rate,x,block)
                if len(got)!=len(x) or any(not math.isfinite(v) for v in got):raise ValueError('Invalid semantics render')
                error=max(abs(a-b) for a,b in zip(got,expected))
                worst=max(worst,error);cases+=1
        if not qualify(render,g['capsule'],rate):raise ValueError('Adversarial partition failure')
    return {'cases':cases,'max_absolute_error':worst,'passed':cases>0 and worst<=1e-10}

def select_recurrence(rows):
    """Prefer the minimal model within a fixed numerical error tolerance.
    No holdout data, no coefficient truncation, no approximate equivalence
    claim. A stronger material fit always wins.
    """
    candidates=list(rows)
    if not candidates:raise ValueError('No recurrence candidates')
    best=min(r['error'] for r in candidates)
    near=[r for r in candidates if r['error']<=best+1e-12]
    def rank(r):
        nx,ny=r.get('input_order',0),r.get('output_order',0)
        return (nx+ny,r.get('family')!='prior-grammar',r['error'],r['sha256'])
    return min(near,key=rank)

def synthesize(render,benchmark,failed_plan,failed_assessment,training,*,max_ns_per_frame=100000.):
    """Use fresh training only. Compare the frozen failed architecture with
    all certified FIR/ARX structures through order two. Fit uses observed
    history, but native ranking uses free-running execution (no teacher forcing).
    """
    p=failed_plan['plan'];a=failed_assessment
    if (failed_plan['sha256']!=_hash(p) or p['grammar_sha256']!=_hash(grammar())
        or a['plan_sha256']!=failed_plan['sha256'] or a['grammar_sha256']!=p['grammar_sha256']
        or a['solved'] is not False or a['release_qualified'] is not False
        or not a['accepted_errors'] or max(a['accepted_errors'])<=MAX_ERROR):
        raise ValueError('Expected an unsolved frozen V38 experiment')
    old=_graph({'stages':a['accepted_stages'],'sha256':a['accepted_sha256']})
    if old['sha256'] not in (p['baseline']['sha256'],p['selected']['sha256']):raise ValueError('Unknown prior graph')
    if not math.isfinite(max_ns_per_frame) or max_ns_per_frame<=0:raise ValueError('Invalid cost budget')
    train,seen=_fixtures(training,p['training_inputs']+a['holdout_inputs'])
    rows=[_row(old['stages'],'prior-grammar',render,benchmark,train,max_ns_per_frame)]
    if not rows[0]['within_cost']:raise ValueError('Prior graph exceeds cost cap')
    rejected=[]
    for nx,ny in itertools.product(range(3),repeat=2):
        columns=[[] for _ in range(nx+1+ny)];target=[]
        for _,x,y in train:
            for i,v in enumerate(y):
                values=[x[i-k] if i>=k else 0. for k in range(nx+1)]
                values.extend(y[i-k] if i>=k else 0. for k in range(1,ny+1))
                for col,val in zip(columns,values):col.append(val)
                target.append(v)
        fit=_fit(columns,target)
        if fit is None:
            rejected.append({'input_order':nx,'output_order':ny,'reason':'singular fit'});continue
        _,coef=fit
        cap=Recurrence(tuple(coef[:nx+1]),tuple(coef[nx+1:]))
        try:d=cap.descriptor()
        except ValueError as exc:
            rejected.append({'input_order':nx,'output_order':ny,'reason':str(exc)});continue
        row=_row([Stage('capability','signal',cap.source())],'recurrence',render,benchmark,train,max_ns_per_frame)
        row.update({'descriptor':d,'input_order':nx,'output_order':ny})
        rows.append(row)
    baseline=select_recurrence(r for r in rows if r['within_cost'] and r.get('output_order',0)<=1)
    selected=select_recurrence(r for r in rows if r['within_cost'])
    data={'schema':1,'parent_plan':failed_plan['sha256'],'parent_assessment':_hash(a),
          'grammar_sha256':p['grammar_sha256'],'training_inputs':sorted(seen),
          'training_fixtures':[target_digest(*v) for v in train],'max_ns_per_frame':max_ns_per_frame,
          'prior':rows[0],'baseline':baseline,'selected':selected,'native_candidates':len(rows),
          'rejected':rejected,'trials':rows,'structural_attempts':9,'selection_error_tolerance':1e-12}
    return {'plan':data,'sha256':_hash(data)}

def qualify_synthesis(render,benchmark,frozen,holdout,*,ledger):
    p=frozen['plan']
    if frozen['sha256']!=_hash(p) or p['schema']!=1 or p['grammar_sha256']!=_hash(grammar()):
        raise ValueError('Capability plan changed after freeze')
    if ledger is None:raise ValueError('Holdout ledger required')
    held,_=_fixtures(holdout,p['training_inputs'])
    hashes=[input_digest(x) for _,x,_ in held];ledger.consume(hashes,frozen['sha256'])
    graphs=[_graph(p[k]) for k in ('prior','baseline','selected')]
    old,base,new=(_score(render,g,held) for g in graphs)
    rates=sorted({r for r,_,_ in held})
    costs=[float(benchmark(graphs[2]['capsule'],r)) for r in rates]
    d=p['selected'].get('descriptor')
    if d is not None and d['capability']['graph_sha256']!=graphs[2]['sha256']:
        raise ValueError('Selected graph does not implement the capability')
    semantics=semantic_check(render,d,rates) if d is not None else {'cases':0,'passed':False}
    promoted=(semantics['passed'] and p['selected']['sha256']!=p['baseline']['sha256']
              and all(math.isfinite(c) and 0<=c<=p['max_ns_per_frame'] for c in costs)
              and max(new)<.95*max(base) and max(new)<.95*max(old)
              and all(v<=min(a,b)+1e-9 for a,b,v in zip(old,base,new)))
    if not promoted and not all(qualify(render,graphs[0]['capsule'],r) for r in rates):
        raise ValueError('Prior graph failed fresh adversarial qualification')
    accepted=p['selected'] if promoted else p['prior'];errors=new if promoted else old
    return {'schema':1,'plan_sha256':frozen['sha256'],'parent_assessment':p['parent_assessment'],
            'promoted':promoted,'solved':max(errors)<=MAX_ERROR,'prior_errors':old,
            'baseline_errors':base,'challenger_errors':new,'accepted_errors':errors,
            'accepted_sha256':accepted['sha256'],'accepted_capability':d if promoted else None,
            'semantic_check':semantics,'costs_ns_per_frame':costs,'holdout_inputs':hashes,
            'holdout_fixtures':[target_digest(*v) for v in held],
            'listening_verified':False,'release_qualified':False}
