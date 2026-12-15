"""Recursive abstraction of admitted recurrence families.

A bounded nonlinear recurrent basis, automatic forward sensitivities, and
an exact structural normalization (trailing zero lags only). No arbitrary
source execution or changes to the native runtime.
"""
from __future__ import annotations
from dataclasses import dataclass,asdict
import math
from .factory_capability_registry import admitted
from .factory_generalization import _hash,_fixtures,_score,_graph,MAX_ERROR
from .factory_failure_intelligence import _fit,_row
from .factory_unified_dsp import Stage,compile_graph
from .factory_engineering import qualify
from .factory_discovery_memory import input_digest,target_digest

def abstract_family(knowledge,keys):
    """Find common lag topology in >=2 separately admitted operators.
    Preserve full evidence references and freeze the family before new tasks.
    """
    keys=tuple(keys)
    if not 2<=len(keys)<=8 or len(set(keys))!=len(keys):raise ValueError('Require distinct admission records')
    caps=[];seen=set();fingerprints=set()
    for key in keys:
        cap,inputs,sha=admitted(knowledge,key)
        if sha in fingerprints or seen.intersection(inputs):raise ValueError('Discovery evidence not independent')
        seen.update(inputs);fingerprints.add(sha);caps.append(cap)
    topologies={(len(c.feedforward)-1,len(c.feedback)) for c in caps}
    if len(topologies)!=1:raise ValueError('No common lag topology')
    nx,ny=topologies.pop()
    # Generalize constant coefficients into typed parameter positions.
    family={'schema':1,'kind':'recurrence-family','input_order':nx,'output_order':ny,
            'members':list(keys),'member_sha256':sorted(fingerprints),
            'prior_inputs':sorted(seen),'parameter_count':nx+1+ny,
            'basis':['linear','tanh-feedback','tanh-input'],
            'rate_semantics':'sample-index','release_qualified':False}
    return {'family':family,'sha256':_hash(family)}

@dataclass(frozen=True)
class Operator:
    b:tuple
    a:tuple
    basis:str='linear'
    def certificate(self):
        b,a=tuple(self.b),tuple(self.a)
        if self.basis not in ('linear','tanh-feedback','tanh-input'):raise ValueError('Unknown basis')
        if not 1<=len(b)<=3 or not 0<=len(a)<=2 or len(b)+len(a)>5:raise ValueError('State budget')
        if any(type(v) not in (int,float) or not math.isfinite(v) or abs(v)>16 for v in b+a):raise ValueError('Invalid coefficient')
        rho=math.fsum(map(abs,a));gain=math.fsum(map(abs,b))
        if rho>=.98 or gain/(1-rho)>8:raise ValueError('Uncertified operator')
        return {'rho':rho,'unit_input_bound':gain/(1-rho),'input_peak_max':1.,
                'arithmetic':'ideal real','initial_state':'zero','basis_lipschitz_max':1.}
    def normalized(self):
        b,a=list(self.b),list(self.a)
        while len(b)>1 and b[-1]==0:b.pop()
        while a and a[-1]==0:a.pop()
        basis=self.basis
        if basis=='tanh-feedback' and not a:basis='linear'
        self.certificate()
        return Operator(tuple(b),tuple(a),basis)
    def source(self,*,simplify=False):
        cap=self.normalized() if simplify else self
        cap.certificate();nx=len(cap.b)-1
        def phi(v,which):return 'tanh('+v+')' if cap.basis==which else v
        xs=['x']+['s'+str(i) for i in range(nx)]
        ys=['s'+str(nx+i) for i in range(len(cap.a))]
        terms=[f'({v:.17g})*{phi(s,"tanh-input")}' for v,s in zip(cap.b,xs)]
        terms.extend(f'({v:.17g})*{phi(s,"tanh-feedback")}' for v,s in zip(cap.a,ys))
        updates=[]
        if nx:
            updates.append('s0=x')
            updates.extend(f's{i}=s{i-1}' for i in range(1,nx))
        if cap.a:
            updates.append(f's{nx}=t0')
            updates.extend(f's{nx+i}=s{nx+i-1}' for i in range(1,len(cap.a)))
        return '; '.join(['t0='+'+'.join(terms),'out=t0']+updates)
    def descriptor(self):
        self.certificate()
        data={'schema':1,'kind':'bounded-nonlinear-recurrence','operator':asdict(self),
              'certificate':self.certificate(),'source':self.source(simplify=True),
              'rate_semantics':'sample-index','release_qualified':False}
        data['graph_sha256']=compile_graph([Stage('abstract','signal',data['source'])])['sha256']
        return {'operator':data,'sha256':_hash(data)}

def reload_operator(d):
    r=d['operator']
    if d['sha256']!=_hash(r):raise ValueError('Operator fingerprint mismatch')
    a=r['operator'];op=Operator(tuple(a['b']),tuple(a['a']),a['basis'])
    if _hash(op.descriptor()['operator'])!=_hash(r):raise ValueError('Operator semantics mismatch')
    return op

def forward(op,samples,*,differentiate=False):
    """Independent ideal recurrence and forward-mode coefficient Jacobian.

    Propagate through feedback, not teacher-forced history. Derivatives are
    for the ideal smooth model, not the native sanitizer or quantization.
    """
    op.certificate();x=tuple(samples);b,a=op.b,op.a
    if len(x)>48000 or any(not math.isfinite(v) or abs(v)>1 for v in x):raise ValueError('Invalid input')
    width=len(b)+len(a);y=[];jac=[]
    def phi(v,which):return math.tanh(v) if op.basis==which else v
    for i in range(len(x)):
        xs=[phi(x[i-k] if i>=k else 0.,'tanh-input') for k in range(len(b))]
        ys=[phi(y[i-k] if i>=k else 0.,'tanh-feedback') for k in range(1,len(a)+1)]
        z=math.fsum(v*c for v,c in zip(xs+ys,b+a));y.append(z)
        if differentiate:
            j=xs+ys
            for k,c in enumerate(a,1):
                if i>=k:
                    d=1-ys[k-1]**2 if op.basis=='tanh-feedback' else 1.
                    j=[v+c*d*w for v,w in zip(j,jac[i-k])]
            jac.append(j)
    return y,jac

def _checked_family(knowledge,frozen):
    f=frozen['family']
    if frozen['sha256']!=_hash(f) or abstract_family(knowledge,f['members'])['sha256']!=frozen['sha256']:
        raise ValueError('Family integrity failure')
    return f

def discover(render,benchmark,knowledge,family,training,*,max_ns_per_frame=100000.):
    """Fit three competing abstractions on new training; freeze one winner."""
    f=_checked_family(knowledge,family);train,seen=_fixtures(training,f['prior_inputs'])
    if not math.isfinite(max_ns_per_frame) or max_ns_per_frame<=0:raise ValueError('Invalid cost budget')
    nx,ny=f['input_order'],f['output_order'];rows=[];failures=[]
    for basis in f['basis']:
        cols=[[] for _ in range(nx+ny+1)];target=[]
        for _,x,y in train:
            for i,v in enumerate(y):
                xs=[x[i-k] if i>=k else 0. for k in range(nx+1)]
                ys=[y[i-k] if i>=k else 0. for k in range(1,ny+1)]
                if basis=='tanh-input':xs=list(map(math.tanh,xs))
                if basis=='tanh-feedback':ys=list(map(math.tanh,ys))
                for col,value in zip(cols,xs+ys):col.append(value)
                target.append(v)
        fit=_fit(cols,target)
        if fit is None:failures.append([basis,'singular']);continue
        _,c=fit;op=Operator(tuple(c[:nx+1]),tuple(c[nx+1:]),basis)
        try:d=op.descriptor()
        except ValueError as exc:failures.append([basis,str(exc)]);continue
        row=_row([Stage('abstract','signal',op.source(simplify=True))],basis,render,benchmark,train,max_ns_per_frame)
        row['descriptor']=d;rows.append(row)
    baseline=next((r for r in rows if r['family']=='linear' and r['within_cost']),None)
    if baseline is None:raise ValueError('No certified linear comparator')
    best=min((r for r in rows if r['within_cost']),key=lambda r:(r['error'],r['family']!='linear',r['sha256']))
    data={'schema':1,'family':family,'training_inputs':sorted(seen),'training_fixtures':[target_digest(*r) for r in train],
          'baseline':baseline,'selected':best,'trials':rows,'failures':failures,'attempts':3,
          'max_ns_per_frame':max_ns_per_frame}
    return {'plan':data,'sha256':_hash(data)}

def qualify_abstraction(render,benchmark,knowledge,frozen,holdout,*,ledger):
    p=frozen['plan']
    if frozen['sha256']!=_hash(p):raise ValueError('Plan fingerprint mismatch')
    f=_checked_family(knowledge,p['family'])
    if not set(f['prior_inputs']).issubset(p['training_inputs']):raise ValueError('Missing provenance')
    held,_=_fixtures(holdout,p['training_inputs']);hashes=[input_digest(x) for _,x,_ in held]
    ledger.consume(hashes,frozen['sha256'])
    base,best=_graph(p['baseline']),_graph(p['selected'])
    op=reload_operator(p['selected']['descriptor'])
    if best['sha256']!=p['selected']['descriptor']['operator']['graph_sha256']:raise ValueError('Graph binding mismatch')
    old,new=_score(render,base,held),_score(render,best,held)
    rates=sorted({r for r,_,_ in held});costs=[float(benchmark(best['capsule'],r)) for r in rates]
    raw=compile_graph([Stage('abstract','signal',op.source())])
    worst=0.;equivalence=0.;cases=0
    for rate in rates:
        for x in ([1.]+[0.]*511,[(-1.)**i for i in range(512)],[.7*math.sin(.13*i) for i in range(512)]):
            ref,_=forward(op,x)
            a=render(raw['capsule'],rate,x,17);b=render(best['capsule'],rate,x,256)
            if len(a)!=len(ref) or len(b)!=len(ref) or any(not math.isfinite(v) for v in a+b):
                raise ValueError('Invalid native semantics')
            worst=max(worst,max(abs(u-v) for u,v in zip(b,ref)))
            equivalence=max(equivalence,max(abs(u-v) for u,v in zip(a,b)));cases+=1
    safe=(worst<=1e-10 and equivalence<=1e-10 and all(math.isfinite(v) and 0<=v<=p['max_ns_per_frame'] for v in costs)
          and all(qualify(render,best['capsule'],r) for r in rates))
    promoted=(safe and best['sha256']!=base['sha256'] and max(new)<.95*max(old)
              and all(v<=u+1e-9 for u,v in zip(old,new)))
    if not promoted and not all(qualify(render,base['capsule'],r) for r in rates):raise ValueError('Baseline adversarial failure')
    return {'schema':1,'kind':'abstraction-qualification','plan_sha256':frozen['sha256'],
            'family_sha256':p['family']['sha256'],'promoted':promoted,'solved':max(new if promoted else old)<=MAX_ERROR,
            'baseline_errors':old,'candidate_errors':new,'accepted_errors':new if promoted else old,
            'accepted_descriptor':p['selected']['descriptor'] if promoted else p['baseline']['descriptor'],
            'native_reference_error':worst,'simplification_error':equivalence,'semantic_cases':cases,
            'costs_ns_per_frame':costs,'holdout_inputs':hashes,'holdout_fixtures':[target_digest(*r) for r in held],
            'listening_verified':False,'release_qualified':False}
