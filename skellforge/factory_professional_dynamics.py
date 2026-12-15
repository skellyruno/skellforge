"""Reusable bounded soft-knee stereo dynamics research framework.

Four normalized controls preserve the established signal capsule contract.
Knee and reduction smoothing are design-time capabilities, not extra hidden
automatable parameters. Meter slot 1 is actual fractional gain reduction.
No claim of listening approval or live UI meter until host integration.
"""
from __future__ import annotations
import math
import hashlib
import itertools
import struct
from .factory_signal_plugin import SignalSession
from .factory_generalization import _hash

UUID='2d70ec50-73df-494e-bc82-a67cabf06207'
DEFAULTS=(.5,.25,.18,.25)
KNEE_DB=6.
SMOOTH_MS=3.
LOG_DB=math.log(10.)/20.

def source(knee_db=KNEE_DB,smooth_ms=SMOOTH_MS):
    if not math.isfinite(knee_db) or not 1<=knee_db<=12:raise ValueError('Knee must be 1–12 dB')
    if not math.isfinite(smooth_ms) or not 1<=smooth_ms<=20:raise ValueError('Smoothing must be 1–20 ms')
    w=knee_db*LOG_DB
    return (
        't0=-3.4538776394910684+2.763102111592855*p0; '
        't1=exp(-dt/(.001+.029*p2)); t2=exp(-dt/(.03+.27*p3)); '
        't3=stereo_peak; t4=t3*(1-t1)+s0*t1; t5=t3*(1-t2)+s0*t2; '
        't6=max(t4,t5); t7=log(t6)-t0; '
        f't8=max(0,t7+{w/2:.17g}); t9=min(t8,{w:.17g}); '
        f't10=t9*t9/{2*w:.17g}+max(0,t8-{w:.17g}); '
        't11=exp(-(1-1/(1+7*p1))*t10); '
        f't12=exp(-dt/{smooth_ms/1000:.17g}); '
        't13=(1-t12)*(1-t11)+t12*s1; '
        'out=x*(1-t13); s0=t6; s1=t13'
    )

def session():
    return SignalSession(source(),UUID,DEFAULTS)

def gain_db(level,threshold,ratio,knee=KNEE_DB):
    """Independent conventional dB-domain quadratic soft-knee law."""
    if not all(math.isfinite(v) for v in (level,threshold,ratio,knee)) or ratio<1 or knee<=0:
        raise ValueError('Invalid transfer')
    d=level-threshold
    if d<=-knee/2:return 0.
    if d>=knee/2:return -(1-1/ratio)*d
    return -(1-1/ratio)*(d+knee/2)**2/(2*knee)

def oracle(left,right,params,rate,events=None,*,knee=KNEE_DB,smooth_ms=SMOOTH_MS):
    if len(left)!=len(right) or not 8000<=rate<=192000:raise ValueError('Invalid fixture')
    def clean(x):return max(-32.,min(32.,x)) if math.isfinite(x) and abs(x)>=1e-30 else 0.
    p=list(params);env=0.;reduction=0.;a=[];b=[];meter=[]
    smooth=math.exp(-1/(rate*smooth_ms/1000))
    for i,(l,r) in enumerate(zip(left,right)):
        for slot,value in (events or {}).get(i,()):p[slot]=value
        l,r=clean(l),clean(r)
        peak=max(abs(l),abs(r))
        tau=(.001+.029*p[2]) if peak>=env else (.03+.27*p[3])
        alpha=math.exp(-1/(rate*tau))
        env=peak*(1-alpha)+env*alpha
        gr=gain_db(20*math.log10(max(env,1e-12)),-30+24*p[0],1+7*p[1],knee)
        reduction=(1-smooth)*(1-10**(gr/20))+smooth*reduction
        a.append(clean(l*(1-reduction)));b.append(clean(r*(1-reduction)));meter.append(reduction)
    return a,b,meter

def _fixture(rate,left,right):
    if not math.isfinite(rate) or not 8000<=rate<=192000 or len(left)!=len(right) or not 512<=len(left)<=48000:
        raise ValueError('Invalid optimization fixture')
    a,b=tuple(left),tuple(right)
    if any(not math.isfinite(v) or abs(v)>1 for v in a+b):raise ValueError('Invalid optimization input')
    digest=hashlib.sha256(struct.pack('<I',len(a))+struct.pack('<%dd'%len(a),*a)+struct.pack('<%dd'%len(b),*b)).hexdigest()
    return rate,a,b,digest

def _score(render,params,fixtures):
    """Objective, not perceptual: 5dB attenuation on high peaks and
    minimal attenuation during low-level samples; penalize fast gain changes.
    Explicitly score gain from actual input/output, independent of state meter.
    """
    losses=[]
    for rate,l,r,_ in fixtures:
        a,b=render(rate,l,r,params)
        if len(a)!=len(l) or len(b)!=len(r):raise ValueError('Incomplete native result')
        high=[];low=[];slew=[];prev=None
        for x,y,u,v in zip(l,r,a,b):
            if not all(math.isfinite(z) for z in (u,v)):raise ValueError('Nonfinite output')
            p=max(abs(x),abs(y));q=max(abs(u),abs(v))
            if p<1e-5:prev=None;continue
            g=max(1e-12,q/p)
            if g>1.000001:raise ValueError('Unexpected upward gain')
            db=-20*math.log10(g)
            if p>=.55:high.append(db)
            elif .015<=p<=.10:low.append(db)
            if prev is not None:slew.append(abs(db-prev))
            prev=db
        if not high or not low or not slew:raise ValueError('Fixture lacks dynamic contrast')
        h=math.fsum(high)/len(high);q=math.fsum(low)/len(low)
        # Report interpretable component metrics alongside score.
        change=max(slew)
        loss=(h-5)**2+q*q+25*change*change
        losses.append({'score':loss,'loud_attenuation_db':h,'quiet_attenuation_db':q,'max_gain_step_db':change})
    return losses

def optimize(render,training,*,baseline=DEFAULTS):
    rows=[_fixture(*v) for v in training]
    if not 1<=len(rows)<=4 or len({v[3] for v in rows})!=len(rows):raise ValueError('Invalid development split')
    candidates=[tuple(baseline)]+list(itertools.product((.25,.5,.75),(.2,.5,.8),(.05,.3),(.1,.45)))
    trials=[]
    for p in dict.fromkeys(candidates):
        if len(p)!=4 or any(not math.isfinite(v) or not 0<=v<=1 for v in p):raise ValueError('Invalid preset')
        result=_score(render,p,rows)
        trials.append({'params':list(p),'metrics':result,'worst':max(v['score'] for v in result)})
    best=min(trials,key=lambda v:(v['worst'],v['params']!=list(baseline),v['params']))
    plan={'schema':1,'program_sha256':session().manifest['program_sha256'],'baseline':list(baseline),
          'candidate':best['params'],'development_inputs':[v[3] for v in rows],
          'development_rates':[v[0] for v in rows],'trials':trials,'objective':'synthetic-dynamic-contrast-v1',
          'release_qualified':False,'listening_approved':False}
    return {'plan':plan,'sha256':_hash(plan)}

def qualify_preset(render,frozen,holdout):
    p=frozen['plan']
    if frozen['sha256']!=_hash(p) or p['program_sha256']!=session().manifest['program_sha256']:
        raise ValueError('Invalid preset plan')
    rows=[_fixture(*v) for v in holdout]
    hashes=[v[3] for v in rows]
    if not 2<=len(rows)<=4 or len(set(hashes))!=len(rows) or set(hashes)&set(p['development_inputs']):
        raise ValueError('Require distinct unseen holdouts')
    if len({v[0] for v in rows})<2 or set(v[0] for v in rows)&set(p['development_rates']):
        raise ValueError('Require fresh holdout sample rates')
    old=_score(render,p['baseline'],rows);new=_score(render,p['candidate'],rows)
    a,b=max(v['score'] for v in old),max(v['score'] for v in new)
    improved=p['candidate']!=p['baseline'] and b<.95*a and all(y['score']<=x['score']+1e-12 for x,y in zip(old,new))
    return {'plan_sha256':frozen['sha256'],'holdout_inputs':hashes,'baseline_metrics':old,'candidate_metrics':new,
            'promoted':improved,'accepted':p['candidate'] if improved else p['baseline'],
            'release_qualified':False,'listening_approved':False}
