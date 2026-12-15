"""Offline audio quality research. No production resampler, BS.1770
conformance, live gain control or claim of perceptual improvement.

Bounded windowed-sinc intersample peak estimator with zero extension;
independent denser reconstruction and a predeclared guard on development
gain. Periodic coherent-tone alias experiment isolates a native memoryless
nonlinearity, not the entire Ember processor. Analytic high-rate input is
a laboratory control, not a claim of a real-time input interpolator.
"""
from __future__ import annotations
import math
from functools import lru_cache
from .factory_professional_dynamics import _fixture
from .factory_generalization import _hash

def _sinc(x):
    return math.sin(math.pi*x)/(math.pi*x) if x else 1.

@lru_cache(maxsize=8)
def _phases(factor,radius):
    if factor not in (4,8,16) or radius not in (16,32):raise ValueError('Unqualified interpolation configuration')
    rows=[]
    for p in range(1,factor):
        frac=p/factor
        taps=[]
        for k in range(-radius+1,radius+1):
            x=frac-k
            w=.42+.5*math.cos(math.pi*x/radius)+.08*math.cos(2*math.pi*x/radius)
            taps.append(_sinc(x)*w)
        scale=math.fsum(taps)
        rows.append(tuple(x/scale for x in taps))
    return tuple(rows)

def peak_estimate(samples,*,factor=4,radius=16):
    x=tuple(samples)
    if not 1<=len(x)<=48000 or any(not math.isfinite(v) or abs(v)>32 for v in x):
        raise ValueError('Invalid peak fixture')
    phases=_phases(factor,radius)
    padded=(0.,)*radius+x+(0.,)*radius
    peak=max(map(abs,x))
    # Include zero-extended leading/trailing ringing within one filter radius.
    padded=(0.,)*radius+padded+(0.,)*radius
    for i in range(-radius,len(x)+radius):
        window=padded[i+radius+1:i+3*radius+1]
        for taps in phases:
            peak=max(peak,abs(math.fsum(a*b for a,b in zip(window,taps))))
    return peak

def _measure(render,rate,l,r,params,makeup,factor,radius):
    a,b=render(makeup,rate,l,r,params)
    if len(a)!=len(l) or len(b)!=len(r):raise ValueError('Incomplete native output')
    dry=math.fsum(x*x for x in l+r)
    wet=math.fsum(x*x for x in tuple(a)+tuple(b))
    if not dry>0 or not wet>0:raise ValueError('Silent fixture')
    peak=max(peak_estimate(a,factor=factor,radius=radius),peak_estimate(b,factor=factor,radius=radius))
    return {'rms_difference_db':10*math.log10(wet/dry),
            'sample_peak':max(max(map(abs,a)),max(map(abs,b))),
            'reconstructed_peak':peak}

def _rows(fixtures):
    rows=[_fixture(*x) for x in fixtures]
    if not 2<=len(rows)<=4 or len({x[3] for x in rows})!=len(rows):raise ValueError('Need distinct fixtures')
    return rows

def propose_makeup(render,training,params,*,ceiling=.95):
    if not .5<=ceiling<=1 or len(params)!=4 or any(not 0<=x<=1 for x in params):
        raise ValueError('Invalid makeup contract')
    rows=_rows(training)
    metrics=[_measure(render,r,a,b,params,0.,4,16) for r,a,b,_ in rows]
    # 0.5 dB margin fixed before fresh holdouts, not tuned on failed R9 data.
    wanted=-math.fsum(x['rms_difference_db'] for x in metrics)/len(metrics)
    cap=min(20*math.log10(ceiling/x['reconstructed_peak'])-.5 for x in metrics)
    db=max(0.,min(6.,wanted,cap))
    data={'schema':1,'protocol':'peak-guard-v1','params':list(params),'ceiling':ceiling,
          'guard_db':.5,'proposal_db':db,'training':metrics,
          'development_inputs':[v[3] for v in rows],'development_rates':[v[0] for v in rows]}
    return {'plan':data,'sha256':_hash(data)}

def qualify_makeup(render,frozen,holdout):
    p=frozen['plan']
    if frozen['sha256']!=_hash(p) or p['protocol']!='peak-guard-v1' or p['guard_db']!=.5:
        raise ValueError('Changed plan')
    rows=_rows(holdout)
    if set(p['development_inputs'])&{x[3] for x in rows} or set(p['development_rates'])&{x[0] for x in rows} or len({x[0] for x in rows})<2:
        raise ValueError('Require unseen inputs and fresh rates')
    # Different, longer reconstruction kernel and denser phase grid.
    before=[_measure(render,r,a,b,p['params'],0.,8,32) for r,a,b,_ in rows]
    after=[_measure(render,r,a,b,p['params'],p['proposal_db'],8,32) for r,a,b,_ in rows]
    accepted=p['proposal_db']>0 and all(
        abs(b['rms_difference_db'])<abs(a['rms_difference_db']) and b['reconstructed_peak']<=p['ceiling']
        and abs(b['rms_difference_db']-a['rms_difference_db']-p['proposal_db'])<1e-8
        for a,b in zip(before,after))
    return {'plan_sha256':frozen['sha256'],'holdout_inputs':[v[3] for v in rows],
            'before':before,'after':after,'accepted_db':p['proposal_db'] if accepted else 0.,
            'promoted':accepted,'release_qualified':False,'listening_approved':False}

@lru_cache(maxsize=4)
def _decimator(factor):
    if factor not in (2,4):raise ValueError('Unsupported offline factor')
    radius=24*factor;fc=.46/factor
    taps=[2*fc*_sinc(2*fc*k)*(.42+.5*math.cos(math.pi*k/radius)+.08*math.cos(2*math.pi*k/radius))
          for k in range(-radius,radius+1)]
    scale=math.fsum(taps)
    return radius,tuple(x/scale for x in taps)

def _decimate_periodic(x,factor):
    if factor==1:return list(x)
    radius,taps=_decimator(factor)
    if len(x)%factor:raise ValueError('Incomplete periodic fixture')
    return [math.fsum(w*x[(i+k-radius)%len(x)] for k,w in enumerate(taps))
            for i in range(0,len(x),factor)]

def tone_metrics(render,rate,bin_index,amp,drive,factor,*,n=512):
    if rate not in (44100,48000) or factor not in (1,2,4) or not 0<bin_index<n//2 or not 0<amp<=1 or not 1<=drive<=5:
        raise ValueError('Invalid tone fixture')
    # Exact continuous sine evaluated at each candidate rate, independent
    # of DSP interpolation. Native tanh core rendered at that rate.
    x=[amp*math.sin(2*math.pi*bin_index*i/(n*factor)) for i in range(n*factor)]
    y=tuple(render(rate*factor,x,drive))
    if len(y)!=len(x) or any(not math.isfinite(z) for z in y):raise ValueError('Invalid nonlinear render')
    output=_decimate_periodic(y,factor)
    return measure_tone_output(output,rate,bin_index,amp,drive,factor,n=n)

def measure_tone_output(output,rate,bin_index,amp,drive,factor,*,n=512):
    if rate not in (44100,48000) or factor not in (1,2,4) or not 0<bin_index<n//2 or not 0<amp<=1 or not 1<=drive<=5:
        raise ValueError('Invalid tone fixture')
    if len(output)!=n or any(not math.isfinite(v) for v in output):
        raise ValueError('Invalid base-rate output')
    # Independently integrate the continuous tanh waveform over phase,
    # retaining all odd harmonics below base Nyquist. No base-rate
    # distorted waveform used as a target.
    count=4096
    phase=[2*math.pi*i/count for i in range(count)]
    shaped=[math.tanh(amp*drive*math.sin(p)) for p in phase]
    harmonics=range(1,(n//2-1)//bin_index+1,2)
    coeff=[(h,2*math.fsum(v*math.sin(h*p) for v,p in zip(shaped,phase))/count) for h in harmonics]
    ideal=[math.fsum(c*math.sin(2*math.pi*h*bin_index*i/n) for h,c in coeff) for i in range(n)]
    # Energy outside legitimate in-band harmonic bins; folded energy
    # coinciding with legitimate bins is captured by reference error.
    basis=[]
    for h,_ in coeff:
        for trig in (math.sin,math.cos):
            v=[trig(2*math.pi*h*bin_index*i/n) for i in range(n)]
            basis.append((v,2*math.fsum(a*b for a,b in zip(output,v))/n))
    residual=[a-math.fsum(c*v[i] for v,c in basis) for i,a in enumerate(output)]
    power=math.fsum(v*v for v in ideal)/n
    error=math.fsum((a-b)**2 for a,b in zip(output,ideal))/n
    alias=math.fsum(v*v for v in residual)/n
    return {'factor':factor,'rate':rate,'tone_bin':bin_index,'amplitude':amp,'drive':drive,
            'reference_error_db':10*math.log10(max(1e-30,error/power)),
            'out_of_harmonic_energy_db':10*math.log10(max(1e-30,alias/power))}
