"""Offline synthesis of bounded nonlinear and stateful signal programs.

Uses the existing native signal IR rather than inventing a second runtime.
The requested sound selects a search domain; independent targets select equations.
"""
from __future__ import annotations
import hashlib
import itertools
import math
import re
from .factory_signal_ir import compile_signal

def candidates(prompt):
    if not isinstance(prompt,str) or len(prompt)>256:raise ValueError('Invalid nonlinear intent')
    text=re.sub(r'\s+',' ',prompt.lower().strip().rstrip('.'))
    if text not in ('warm up loud vocals without crushing quiet vocals',
                    'add adaptive warmth','add level dependent saturation'):
        raise ValueError('Unsupported nonlinear intent')
    # Stateless comparators include ordinary normalized tanh and rational
    # nonlinearities. No stateful candidate can win by defeating dry alone.
    yield 'static','out = x'
    for drive in (1.,1.5,2.,2.5,3.,4.):
        yield 'static',f'out = tanh({drive}*x)/tanh({drive})'
    for a,b in itertools.product((.5,1.,2.,3.),repeat=2):
        yield 'static',f'out = x*(1+{a}*x*x)/(1+{b}*x*x)'
    # Direct magnitude is also a strong zero-memory comparator.
    for scale in (1.,2.,3.,4.):
        yield 'static',f't0 = 1+{scale}*abs(x); out = tanh(x*t0)/tanh(t0)'
    # Discover combinations of detector algebra, time constants, dynamic
    # transfer family and asymmetric history. State updates are simultaneous.
    for detector,ms,scale,transfer in itertools.product(
            ('abs(x)','x*x'),(5,15,40),(1.,2.,3.),('tanh','rational')):
        alpha=f'exp(-dt/{ms/1000:.8g})'
        envelope=f'({detector})*(1-{alpha})+s0*{alpha}'
        gain=f'1+{scale}*'+('sqrt(max(0,t0))' if detector=='x*x' else 't0')
        curve='tanh(x*t1)/tanh(t1)' if transfer=='tanh' else 'x*(1+t1)/(1+t1*abs(x))'
        yield 'stateful',f't0 = {envelope}; t1 = {gain}; out = {curve}; s0 = t0'
    for attack,release,scale in itertools.product((5,15),(40,80),(1.,2.,3.)):
        a=f'exp(-dt/{attack/1000:.8g})';b=f'exp(-dt/{release/1000:.8g})'
        env=f'max(abs(x)*(1-{a})+s0*{a},abs(x)*(1-{b})+s0*{b})'
        yield 'stateful',f't0 = {env}; t1 = 1+{scale}*t0; out = tanh(x*t1)/tanh(t1); s0 = t0'

def discover_nonlinear(render,prompt,train,holdout):
    """Render callback must execute compiled native IR at the supplied rate.

    Select on training only; compare against the best static comparator and
    retain it on a failed holdout. No perceptual or release claims.
    """
    def validate(fixtures):
        fixtures=tuple(fixtures)
        if not 1<=len(fixtures)<=4:raise ValueError('Invalid fixture count')
        rows=[]
        for rate,x,y in fixtures:
            if not math.isfinite(rate) or not 8000<=rate<=192000 or not 16<=len(x)<=48000 or len(x)!=len(y):
                raise ValueError('Invalid nonlinear fixture')
            x,y=tuple(x),tuple(y)
            if not any(x) or any(not math.isfinite(v) or abs(v)>1 for v in x+y):
                raise ValueError('Use finite normalized audio')
            rows.append((rate,x,y))
        return tuple(rows)
    train,holdout=validate(train),validate(holdout)
    if {x for _,x,_ in train}&{x for _,x,_ in holdout}:raise ValueError('Holdout must be independent')
    def score(program,fixtures):
        errors=[]
        for rate,x,y in fixtures:
            output=render(program,rate,x)
            if len(output)!=len(y) or any(not math.isfinite(v) or abs(v)>32 for v in output):
                raise ValueError('Invalid nonlinear render')
            den=max(math.fsum(v*v for v in y),1e-6*math.fsum(v*v for v in x),1e-30)
            errors.append(math.sqrt(math.fsum((a-b)**2 for a,b in zip(output,y))/den))
        return tuple(errors)
    rows=[];seen=set()
    for family,source in candidates(prompt):
        program=compile_signal(source)
        digest=hashlib.sha256(program).hexdigest()
        if digest in seen:continue
        seen.add(digest);errors=score(program,train)
        rows.append({'family':family,'source':source,'sha256':digest,'registers':program[8],
                     'training_errors':errors,'train_error':max(errors)})
    def rank(r):return (r['train_error'],r['family']!='static',r['registers'],r['sha256'])
    baseline=min((r for r in rows if r['family']=='static'),key=rank)
    winner=min(rows,key=rank)
    def held(r):return score(compile_signal(r['source']),holdout)
    old=held(baseline);new=old if winner==baseline else held(winner)
    promote=(winner!=baseline and max(new)<.95*max(old) and all(b<=a+1e-9 for a,b in zip(old,new)))
    return {'baseline':baseline,'selected':winner,'accepted':winner if promote else baseline,
            'baseline_holdout_errors':old,'candidate_holdout_errors':new,
            'accepted_holdout_errors':new if promote else old,'promoted':promote,
            'stateful_discovery':promote and winner['family']=='stateful',
            'candidate_count':len(rows),'trials':rows,'listening_verified':False,'release_qualified':False}
