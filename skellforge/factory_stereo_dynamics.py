"""Experimental stereo-linked variable-ratio dynamics capability.

Distinct identity from Grasp; no changes to its qualified source or state.
A shared per-frame peak drives identical envelope states in both channels.
A 2 ms gain-reduction smoother avoids direct gain jumps from ratio/threshold
changes; no promise of artifact-free automation or listening approval.
"""
from .factory_signal_plugin import SignalSession

UUID='36d04f7a-3d72-49a1-8bf1-cd3bc7242606'
DEFAULTS=(.5,.25,.18,.25)
# Threshold -30..-6 dBFS; ratio 1..8; attack 1..30ms; release 30..300ms.
SOURCE=('t0=exp(-3.4538776394910684+2.763102111592855*p0); '
        't1=exp(-dt/(.001+.029*p2)); t2=exp(-dt/(.03+.27*p3)); '
        't3=stereo_peak; t4=t3*(1-t1)+s0*t1; t5=t3*(1-t2)+s0*t2; '
        't6=max(t4,t5); t7=exp((1-1/(1+7*p1))*log(t0/max(t0,t6))); '
        't8=exp(-dt/.002); t9=(1-t8)*(1-t7)+t8*s1; '
        'out=x*(1-t9); s0=t6; s1=t9')

def session():
    return SignalSession(SOURCE,UUID,DEFAULTS)

def oracle(left,right,params,rate,events=None):
    """Independent stereo detector and gain envelope, sample-index events."""
    import math
    if len(left)!=len(right):raise ValueError('Stereo lengths differ')
    def clean(x):return max(-32.,min(32.,x)) if math.isfinite(x) and abs(x)>=1e-30 else 0.
    p=list(params);env=0.;reduction=0.;a=[];b=[]
    smooth=math.exp(-1/(rate*.002))
    for i,(l,r) in enumerate(zip(left,right)):
        for slot,value in (events or {}).get(i,()):p[slot]=value
        l,r=clean(l),clean(r)
        mag=max(abs(l),abs(r))
        tau=(.001+.029*p[2]) if mag>=env else (.03+.27*p[3])
        alpha=math.exp(-1/(rate*tau))
        env=mag*(1-alpha)+env*alpha
        threshold=10**((-30+24*p[0])/20)
        ratio=1+7*p[1]
        gain=(threshold/max(threshold,env))**(1-1/ratio)
        reduction=(1-smooth)*(1-gain)+smooth*reduction
        a.append(clean(l*(1-reduction)));b.append(clean(r*(1-reduction)))
    return a,b
