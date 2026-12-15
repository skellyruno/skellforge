"""Experimental detector and recovery competition; never replace Grasp Pro.

RMS means exponential RMS of the instantaneous maximum absolute channel
sample, not average stereo power or a rectangular-window RMS. Design-time
modes use distinct identities. Makeup is a bounded, frozen offline gain,
not a running loudness AGC. Native qualification is separate from listening.
"""
from __future__ import annotations
import math
import uuid
from .factory_signal_plugin import SignalSession
from .factory_professional_dynamics import DEFAULTS,source as original_source,oracle as original_oracle,gain_db,_fixture,_score
from .factory_generalization import _hash

MODES=('peak-fixed','rms-fixed','peak-adaptive','hybrid-adaptive')
NS=uuid.UUID('ceac4290-3ca8-4aed-aaf7-f35c06972811')

def source(mode,makeup_db=0.):
    if mode not in MODES or not math.isfinite(makeup_db) or not 0<=makeup_db<=6:
        raise ValueError('Invalid adaptive configuration')
    makeup=10**(makeup_db/20)
    if mode=='peak-fixed':
        return original_source().replace('out=x*(1-t13);',f'out=x*(1-t13)*{makeup:.17g};') if makeup_db else original_source()
    # Scale before squaring: the existing IR sanitizes each operation at
    # +/-32. This preserves the energy estimator's domain even at peak 32.
    attack='(.001+.029*p2)/t5' if mode.endswith('adaptive') else '.001+.029*p2'
    release='(.03+.27*p3)*(1+2*s1)' if mode.endswith('adaptive') else '.03+.27*p3'
    detector={'rms-fixed':'t4','peak-adaptive':'t1','hybrid-adaptive':'t1*.5+t4*.5'}[mode]
    w=6*math.log(10)/20
    return (
        't0=-3.4538776394910684+2.763102111592855*p0; t1=stereo_peak; '
        't2=exp(-dt/.02); t3=(t1/32)*(t1/32)*(1-t2)+s2*t2; t4=32*sqrt(t3); '
        't5=min(4,max(1,t1/max(.001,t4))); '
        f't6={detector}; t7=exp(-dt/({attack})); t8=exp(-dt/({release})); '
        't9=max(t6*(1-t7)+s0*t7,t6*(1-t8)+s0*t8); t10=log(t9)-t0; '
        f't11=max(0,t10+{w/2:.17g}); t12=min(t11,{w:.17g}); '
        f't13=exp((1/(1+7*p1)-1)*(t12*t12/{2*w:.17g}+max(0,t11-{w:.17g}))); '
        't14=exp(-dt/.003); t15=(1-t14)*(1-t13)+t14*s1; '
        f'out=x*(1-t15){"*"+format(makeup,".17g") if makeup_db else ""}; s0=t9; s1=t15; s2=t3'
    )

def session(mode,makeup_db=0.):
    # Exact configuration identity, including fixed makeup; original R7
    # remains separately registered and unchanged.
    identity=str(uuid.uuid5(NS,mode+':'+float(makeup_db).hex()))
    return SignalSession(source(mode,makeup_db),identity,DEFAULTS)

def oracle(mode,left,right,params,rate,events=None,makeup_db=0.):
    source(mode,makeup_db)
    if len(left)!=len(right) or not 8000<=rate<=192000:raise ValueError('Invalid fixture')
    def clean(x):return max(-32.,min(32.,x)) if math.isfinite(x) and abs(x)>=1e-30 else 0.
    p=list(params);env=reduction=energy=0.;a=[];b=[];meter=[]
    smooth=math.exp(-1/(rate*.003));rms_alpha=math.exp(-1/(rate*.02));makeup=10**(makeup_db/20)
    for i,(l,r) in enumerate(zip(left,right)):
        for j,v in (events or {}).get(i,()):p[j]=v
        l,r=clean(l),clean(r);peak=max(abs(l),abs(r))
        energy=rms_alpha*energy+(1-rms_alpha)*peak*peak
        rms=math.sqrt(max(0.,energy))
        crest=min(4.,max(1.,peak/max(.001,rms)))
        detector=rms if mode=='rms-fixed' else .5*(peak+rms) if mode=='hybrid-adaptive' else peak
        attack=.001+.029*p[2];release=.03+.27*p[3]
        if mode.endswith('adaptive'):
            attack/=crest;release*=1+2*reduction
        alpha=math.exp(-1/(rate*(attack if detector>=env else release)))
        env=alpha*env+(1-alpha)*detector
        gr=gain_db(20*math.log10(max(env,1e-12)),-30+24*p[0],1+7*p[1])
        reduction=smooth*reduction+(1-smooth)*(1-10**(gr/20))
        a.append(clean(l*(1-reduction)*makeup));b.append(clean(r*(1-reduction)*makeup));meter.append(reduction)
    return a,b,meter

def discover(render,training,params=DEFAULTS):
    rows=[_fixture(*r) for r in training]
    if not 2<=len(rows)<=4 or len({r[3] for r in rows})!=len(rows):raise ValueError('Invalid development split')
    if len(params)!=4 or any(not math.isfinite(v) or not 0<=v<=1 for v in params):raise ValueError('Invalid parameters')
    trials=[]
    for mode in MODES:
        metrics=_score(lambda rate,l,r,p:render(mode,0.,rate,l,r,p),params,rows)
        trials.append({'mode':mode,'metrics':metrics,'worst':max(m['score'] for m in metrics)})
    best=min(trials,key=lambda v:(v['worst'],MODES.index(v['mode'])))
    # Fit a single static compensation from training only; headroom is
    # limited by the worst rendered sample peak across all training fixtures.
    needs=[];caps=[]
    for rate,l,r,_ in rows:
        a,b=render(best['mode'],0.,rate,l,r,params)
        dry=math.fsum(v*v for v in l+r);wet=math.fsum(v*v for v in a+b)
        peak=max(map(abs,a+b))
        if wet<=0 or dry<=0 or peak<=0:raise ValueError('Silent compensation fixture')
        needs.append(10*math.log10(dry/wet))
        caps.append(20*math.log10(.95/peak))
    makeup=max(0.,min(6.,min(caps),sum(needs)/len(needs)))
    data={'schema':1,'params':list(params),'selected':best['mode'],'makeup_db':makeup,
          'development_inputs':[r[3] for r in rows],'development_rates':[r[0] for r in rows],
          'trials':trials,'release_qualified':False,'listening_approved':False}
    return {'plan':data,'sha256':_hash(data)}

def qualify(render,frozen,holdout):
    p=frozen['plan']
    if frozen['sha256']!=_hash(p) or p['selected'] not in MODES:raise ValueError('Changed plan')
    rows=[_fixture(*r) for r in holdout];ids=[r[3] for r in rows]
    if not 2<=len(rows)<=4 or len(set(ids))!=len(ids) or set(ids)&set(p['development_inputs']):
        raise ValueError('Require unseen inputs')
    if len({r[0] for r in rows})<2 or set(r[0] for r in rows)&set(p['development_rates']):
        raise ValueError('Require fresh rates')
    params=p['params'];chosen=p['selected']
    base=_score(lambda rate,l,r,v:render('peak-fixed',0.,rate,l,r,v),params,rows)
    cand=_score(lambda rate,l,r,v:render(chosen,0.,rate,l,r,v),params,rows)
    promote=chosen!='peak-fixed' and max(v['score'] for v in cand)<.95*max(v['score'] for v in base) and all(b['score']<=a['score'] for a,b in zip(base,cand))
    # Makeup is independently qualified only for the exact chosen graph.
    evidence=[]
    for rate,l,r,_ in rows:
        a,b=render(chosen,0.,rate,l,r,params);u,v=render(chosen,p['makeup_db'],rate,l,r,params)
        if any(len(z)!=len(l) for z in (a,b,u,v)) or any(not math.isfinite(z) for z in u+v):
            raise ValueError('Invalid native makeup render')
        dry=math.fsum(z*z for z in l+r)
        before=10*math.log10(math.fsum(z*z for z in a+b)/dry)
        after=10*math.log10(math.fsum(z*z for z in u+v)/dry)
        peak=max(map(abs,u+v))
        evidence.append({'rms_difference_before_db':before,'rms_difference_after_db':after,'sample_peak':peak,
                         'gain_error_db':abs(after-before-p['makeup_db'])})
    makeup_ok=(chosen=='peak-fixed' or promote) and p['makeup_db']>0 and all(
        abs(v['rms_difference_after_db'])<abs(v['rms_difference_before_db']) and v['sample_peak']<=.95
        and v['gain_error_db']<1e-8 for v in evidence)
    return {'plan_sha256':frozen['sha256'],'holdout_inputs':ids,'baseline':base,'candidate':cand,
            'detector_promoted':promote,'accepted_mode':chosen if promote else 'peak-fixed',
            'makeup_evidence':evidence,'makeup_promoted':makeup_ok,'accepted_makeup_db':p['makeup_db'] if makeup_ok else 0.,
            'release_qualified':False,'listening_approved':False}
