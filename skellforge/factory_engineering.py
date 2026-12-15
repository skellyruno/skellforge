"""Offline hypothesis campaigns for bounded native audio programs.

No arbitrary executable code, audio-thread learning, production promotion,
or claims of perceptual quality from signal metrics alone.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
import hashlib
import itertools
import json
import math
from pathlib import Path
import os
import tempfile
from .factory_signal_ir import compile_signal
from .factory_unified_dsp import Stage,compile_graph
from .factory_unified_product import Product
from .factory_discovery_memory import input_digest,target_digest
from .factory_transfer_intelligence import import_structure,curve

def _json(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def _hash(value):
    return hashlib.sha256(_json(value)).hexdigest()
def _rms(x):
    return math.sqrt(math.fsum(v*v for v in x)/max(1,len(x)))
def _hex(v):
    return isinstance(v,str) and len(v)==64 and all(c in '0123456789abcdef' for c in v)

def analyze_pitch(rate,samples):
    """Offline monophonic periodicity and harmonic amplitude estimate.

    Mean removal and bounded downsampling reduce analysis cost. Select
    earliest strong local normalized autocorrelation maximum, then refine
    lag quadratically. Unvoiced is explicit; no pitch correction implied.
    """
    x=tuple(samples)
    if not math.isfinite(rate) or not 8000<=rate<=192000 or not 512<=len(x)<=48000:
        raise ValueError('Invalid pitch fixture')
    if any(not math.isfinite(v) or abs(v)>32 for v in x):raise ValueError('Invalid pitch samples')
    stride=max(1,int(rate//12000))
    # Box averaging before decimation; use only the first 4096 reduced samples.
    n=min(len(x)//stride,4096)
    a=[math.fsum(x[i*stride:(i+1)*stride])/stride for i in range(n)]
    mean=math.fsum(a)/n;a=[v-mean for v in a]
    sr=rate/stride;lo=max(2,int(sr/1200));hi=min(n//3,int(sr/55))
    empty={'hz':None,'confidence':0.,'harmonics':[]}
    if _rms(a)<1e-7 or hi<=lo+2:return empty
    scores={}
    for lag in range(lo-1,hi+2):
        p=a[:-lag];q=a[lag:]
        d=math.sqrt(math.fsum(v*v for v in p)*math.fsum(v*v for v in q))
        scores[lag]=math.fsum(u*v for u,v in zip(p,q))/max(d,1e-30)
    peaks=[k for k in range(lo,hi+1) if scores[k]>=scores[k-1] and scores[k]>scores[k+1]]
    if not peaks:return empty
    best=max(scores[k] for k in peaks)
    if best<.75:return empty
    lag=next(k for k in peaks if scores[k]>=max(.75,best*.92))
    l,m,r=(scores[k] for k in (lag-1,lag,lag+1))
    shift=max(-.5,min(.5,.5*(l-r)/(l-2*m+r))) if abs(l-2*m+r)>1e-12 else 0.
    hz=sr/(lag+shift)
    # Windowed harmonic projection on the original samples.
    n=min(len(x),8192);w=[.5-.5*math.cos(2*math.pi*i/max(1,n-1)) for i in range(n)]
    window_sum=math.fsum(w);a=[v*q for v,q in zip(x[:n],w)]
    harmonics=[]
    for k in range(1,min(8,int(rate/(2*hz)))+1):
        theta=2*math.pi*k*hz/rate
        re=math.fsum(v*math.cos(theta*i) for i,v in enumerate(a))
        im=math.fsum(v*math.sin(theta*i) for i,v in enumerate(a))
        harmonics.append(2*math.hypot(re,im)/window_sum)
    return {'hz':hz,'confidence':max(0.,min(1.,m)),'harmonics':harmonics}

def features(rate,x,y):
    """Objective error descriptors, not a psychoacoustic model."""
    if len(x)!=len(y) or len(x)<16:raise ValueError('Invalid feature pair')
    norm=max(_rms(y),1e-6)
    err=[a-b for a,b in zip(x,y)]
    diff=[err[i]-err[i-1] for i in range(1,len(err))]
    return (_rms(err)/norm,abs(_rms(x)-_rms(y))/norm,
            _rms(diff)/norm,abs(max(map(abs,x))-max(map(abs,y)))/norm)

def fit_preferences(development,qualification):
    """Learn nonnegative metric weights from pairwise listening labels.

    Each row: (unique comparison ID, features_a, features_b, preferred 'a'/'b').
    No real labels are manufactured. A uniform metric is the comparator.
    One selected weight vector is evaluated on a distinct held-out set.
    """
    seen=set()
    def checked(rows):
        out=[]
        for key,a,b,winner in rows:
            if not isinstance(key,str) or not 1<=len(key)<=128 or key in seen or winner not in ('a','b'):
                raise ValueError('Invalid or reused comparison')
            a,b=tuple(a),tuple(b)
            if len(a)!=4 or len(b)!=4 or any(not math.isfinite(v) or not 0<=v<=1000 for v in a+b) or a==b:
                raise ValueError('Invalid preference features')
            seen.add(key);out.append((a,b,winner))
            if len(out)>512:raise ValueError('Too many comparisons')
        if len(out)<4:raise ValueError('At least four comparisons per split')
        return out
    train,held=checked(development),checked(qualification)
    def accuracy(w,rows):
        return sum((1 if (da<db)==(winner=='a') else 0) if da!=db else .5
                   for a,b,winner in rows for da,db in [(sum(u*v for u,v in zip(a,w)),sum(u*v for u,v in zip(b,w)))])/len(rows)
    baseline=(.25,)*4
    weights=[tuple(v/4 for v in w) for w in itertools.product(range(5),repeat=4) if sum(w)==4]
    selected=max(weights,key=lambda w:(accuracy(w,train),-sum((v-.25)**2 for v in w),w))
    old,new=accuracy(baseline,held),accuracy(selected,held)
    promote=new>old and new>=.75
    return {'weights':selected if promote else baseline,'selected':selected,'promoted':promote,
            'baseline_accuracy':old,'challenger_accuracy':new,'train_count':len(train),
            'qualification_count':len(held),'comparison_hashes':sorted(hashlib.sha256(k.encode()).hexdigest() for k in seen),
            'release_qualified':False}

@dataclass(frozen=True)
class Hypothesis:
    domain:str
    source:str
    origin:str
    parent:str=''
    defaults:tuple=(0.,0.,0.,0.)

def propose(domain,source_record=None):
    """Generate equations using bounded compositional primitives."""
    if domain not in ('harmonics','dynamics','saturation'):raise ValueError('Unsupported domain')
    imported=import_structure(source_record) if source_record is not None else None
    shapes=('linear','quadratic','smoothstep','rational')
    yield Hypothesis(domain,'out=x','identity')
    if domain=='harmonics':
        # Odd/even nonlinear polynomial basis, no pitch shifting.
        for order,mix in itertools.product((2,3,4,5),(.25,.5,.75)):
            power='*'.join(['x']*order)
            yield Hypothesis(domain,f'out=x*(1-p0)+({power})*p0','harmonic-polynomial',defaults=(mix,0.,0.,0.))
        for drive in (1.,2.,3.,4.):
            yield Hypothesis(domain,'out=tanh(x*(1+3*p0))/tanh(1+3*p0)','harmonic-tanh',defaults=((drive-1)/3,0.,0.,0.))
    else:
        for shape,depth,ms in itertools.product(shapes,(1,2),(5,15,40)):
            a=f'exp(-dt/{ms/1000:.8g})'
            text=f't0=abs(x)*(1-{a})+s0*{a}; t1=min(1,max(0,2*t0)); '
            current='t1'
            for i in range(depth):
                name=f't{i+2}';text+=name+'='+curve(shape,current)+'; ';current=name
            out=f'x*(1-p0*{current})' if domain=='dynamics' else f'tanh(x*(1+3*p0*{current}))/tanh(1+3*p0*{current})'
            origin='transferred-curve' if imported and shape in imported['shapes'] else 'compositional-curve'
            parent=imported['source_sha256'] if origin=='transferred-curve' else ''
            yield Hypothesis(domain,text+'out='+out+'; s0=t0',origin,parent,(.5,0.,0.,0.))

def frontier(rows):
    """Non-dominated error, native wall-time and reported latency."""
    axes=('sound_error','ns_per_frame','latency_samples')
    return [r for r in rows if not any(all(q[k]<=r[k] for k in axes) and any(q[k]<r[k] for k in axes)
                                      for q in rows if q is not r)]

def qualify(render,blob,rate):
    """Deterministic adversarial stimuli and independent partition parity."""
    n=2048
    stimuli=[
        [0.]*n,[1.]+[0.]*(n-1),[(-1.)**i for i in range(n)],
        [1e-28*math.sin(i) for i in range(n)],
        [float('nan'),float('inf'),-float('inf')]+[.2*math.sin(i*.13) for i in range(n-3)]]
    for x in stimuli:
        a=render(blob,rate,x,17);b=render(blob,rate,x,256)
        if len(a)!=n or len(b)!=n or any(not math.isfinite(v) or abs(v)>32 for v in a+b) or a!=b:
            return False
    return True

def campaign(render,benchmark,domain,train,holdout,*,baseline_source='out=x',source_record=None,
             max_ns_per_frame=100000.,product=None,preference=None):
    """Discover signal equations; native render and benchmark are injected.

    benchmark(blob,rate) must return native prepared processing ns/frame,
    not a static register estimate. Timing is machine-specific wall time.
    Candidate choice is training-only; holdout gates exactly one challenger.
    """
    if not math.isfinite(max_ns_per_frame) or max_ns_per_frame<=0:raise ValueError('Invalid cost budget')
    prior=set(import_structure(source_record)['source_inputs']) if source_record else set()
    def check(rows):
        out=[]
        for rate,x,y in rows:
            x,y=tuple(x),tuple(y)
            if not math.isfinite(rate) or not 8000<=rate<=192000 or not 512<=len(x)<=48000 or len(x)!=len(y):
                raise ValueError('Invalid campaign fixture')
            if not any(x) or any(not math.isfinite(v) or abs(v)>1 for v in x+y):raise ValueError('Invalid samples')
            key=input_digest(x)
            if key in prior:raise ValueError('Reused campaign audio')
            prior.add(key);out.append((rate,x,y))
            if len(out)>4:raise ValueError('Too many fixtures')
        if not out:raise ValueError('Empty split')
        return out
    train,holdout=check(train),check(holdout)
    weights=tuple(preference['weights']) if preference else (.25,)*4
    if len(weights)!=4 or any(not math.isfinite(w) or w<0 for w in weights) or abs(sum(weights)-1)>1e-9:
        raise ValueError('Invalid feature weights')
    def evaluate(blob,fixtures):
        errors=[];scores=[]
        for rate,x,y in fixtures:
            a=render(blob,rate,x,256)
            if len(a)!=len(y) or any(not math.isfinite(v) or abs(v)>32 for v in a):raise ValueError('Invalid native output')
            fs=features(rate,a,y)
            errors.append(fs[0]);scores.append(sum(u*v for u,v in zip(weights,fs)))
        return errors,scores
    rows=[];seen=set();baseline=Hypothesis(domain,baseline_source,'explicit-baseline')
    for h in itertools.chain((baseline,),propose(domain,source_record)):
        stage=Stage('research', 'signal',h.source,h.defaults)
        g=compile_graph([stage]);sha=g['sha256']
        if sha in seen:continue
        seen.add(sha);errors,scores=evaluate(g['capsule'],train)
        cost=float(benchmark(g['capsule'],train[0][0]))
        if not math.isfinite(cost) or cost<0:raise ValueError('Invalid measured cost')
        rows.append({'hypothesis':asdict(h),'sha256':sha,'sound_error':max(errors),'weighted_error':max(scores),
                     'ns_per_frame':cost,'latency_samples':g['latency_samples'],'registers':compile_signal(h.source)[8]})
    base=rows[0]
    if base['ns_per_frame']>max_ns_per_frame:raise ValueError('Baseline exceeds measured cost budget')
    viable=[r for r in rows if r['ns_per_frame']<=max_ns_per_frame]
    # Cost is measured, but candidate choice prioritizes the trained quality
    # objective; Pareto trade-offs remain visible in the report.
    best=min(viable,key=lambda r:(r['weighted_error'],r['sound_error'],r is not base,r['registers'],r['sha256']))
    def graph(r):
        h=r['hypothesis'];return compile_graph([Stage('research','signal',h['source'],tuple(h['defaults']))])
    old,oldw=evaluate(graph(base)['capsule'],holdout)
    new,neww=(old,oldw) if best is base else evaluate(graph(best)['capsule'],holdout)
    safe=qualify(render,graph(best)['capsule'],holdout[0][0])
    promoted=(safe and best is not base and max(new)<.95*max(old) and max(neww)<.95*max(oldw)
              and all(b<=a+1e-9 for a,b in zip(old,new)) and all(b<=a+1e-9 for a,b in zip(oldw,neww)))
    accepted=best if promoted else base
    if not qualify(render,graph(accepted)['capsule'],holdout[0][0]):raise ValueError('Accepted graph failed adversarial tests')
    p=Product(graph(accepted)['stages'],product)
    report={'schema':1,'domain':domain,'baseline':base,'selected':best,'accepted':accepted,
            'promoted':promoted,'adversarial_pass':safe,'baseline_holdout':old,'challenger_holdout':new,
            'accepted_holdout':new if promoted else old,'candidate_count':len(rows),'trials':rows,
            'pareto':[r['sha256'] for r in frontier(viable)],'input_sha256':sorted(prior),
            'training_fixtures':[target_digest(*v) for v in train],'holdout_fixtures':[target_digest(*v) for v in holdout],
            'target_pitch':analyze_pitch(train[0][0],train[0][2]),'product_uuid':p.product,
            'preference_weights':weights,'listening_verified':False,'release_qualified':False}
    return p,report

def interface_contract(product):
    """Generate layout metadata tied to immutable product parameter IDs.
    Unreferenced controls are marked inactive rather than removed.
    """
    import ast
    panels=[]
    for s in product.graph['stages']:
        active={n.id for n in ast.walk(ast.parse(s.source)) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load)}
        controls=[]
        for p in product.manifest['parameters']:
            if p['stage']!=s.key:continue
            slot=p['slot'];controls.append({'id':p['id'],'label':p['label'],'default':p['default'],
                'active':slot==4 or 'p'+str(slot) in active,'widget':'knob','slot':slot})
        panels.append({'stage':s.key,'kind':s.kind,'controls':controls})
    return {'schema':1,'product_uuid':product.product,'state_fingerprint':product.manifest['state_fingerprint'],
            'panels':panels,'rendered_editor_verified':False}

class Knowledge:
    """Content-addressed append-only research records; one writer, no audio."""
    def __init__(self,folder):
        self.root=Path(folder);self.root.mkdir(parents=True,exist_ok=True)
    def read(self):
        files=sorted(self.root.glob('*.json'))
        if len(files)>512:raise ValueError('Knowledge capacity exceeded')
        out={}
        for f in files:
            if f.is_symlink() or not f.is_file() or f.stat().st_size>262144:raise ValueError('Invalid knowledge record')
            r=json.loads(f.read_bytes())
            if not _hex(f.stem) or _hash(r)!=f.stem or r.get('schema')!=1 or r.get('release_qualified') is not False:
                raise ValueError('Corrupt knowledge record')
            out[f.stem]=r
        for r in out.values():
            if any(p not in out for p in r['parents']):raise ValueError('Missing knowledge ancestor')
        return out
    def append(self,report,parents=()):
        prior=self.read();parents=tuple(parents)
        if len(prior)>=512 or len(parents)>8 or len(set(parents))!=len(parents) or any(p not in prior for p in parents):
            raise ValueError('Invalid knowledge lineage')
        if report.get('release_qualified') is not False:raise ValueError('Research reports only')
        r={'schema':1,'parents':parents,'report':report,'release_qualified':False}
        data=_json(r);key=_hash(r)
        if len(data)>262144:raise ValueError('Oversize knowledge record')
        if key in prior:return key
        fd,path=tempfile.mkstemp(prefix='.pending-',dir=self.root)
        try:
            with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
            os.replace(path,self.root/(key+'.json'))
        finally:
            if os.path.exists(path):os.unlink(path)
        return key
