"""Cross-domain transfer of qualified spectral curve structures to signal IR.

The source evidence is a local DiscoveryMemory record. The target search
competes against fully trained stateful linear/quadratic comparators, then
qualifies one challenger on fresh audio. This is structural transfer, not
a claim of novel mathematical primitives or a perceptual listening model.
"""
from __future__ import annotations
import hashlib
import itertools
import math
from .factory_discovery_memory import input_digest,target_digest
from .factory_spectral_discovery import Genome,equation,seed
from .factory_spectral_program import capsule
from .factory_signal_ir import compile_signal

CURVES=('linear','quadratic','smoothstep','rational')

def curve(shape,x):
    if shape=='linear':return x
    if shape=='quadratic':return f'({x})*({x})'
    if shape=='smoothstep':return f'({x})*({x})*(3-2*({x}))'
    if shape=='rational':return f'({x})/(2-({x}))'
    raise ValueError('Unknown curve')

def import_structure(record):
    """Recompile exact source evidence; only fixed grammar symbols transfer."""
    try:
        if record['version']!=1 or record['domain']!='spectral' or record['promoted'] is not True:
            raise ValueError('Source discovery was not promoted')
        old,new=record['baseline_errors'],record['candidate_errors']
        if (not 1<=len(old)==len(new)<=4 or any(not math.isfinite(v) or v<0 for v in old+new)
            or not max(new)<.95*max(old) or any(b>a+1e-9 for a,b in zip(old,new))):
            raise ValueError('Source evidence failed gate')
        goals=tuple(record['goals']);r=record['winner'];g=r['genome']
        genome=Genome(tuple(g['shapes']),tuple(g['widths']),tuple(g['centers']),g['combine'])
        if (not 1<=len(goals)<=3 or len(set(goals))!=len(goals)
            or len(genome.shapes)!=len(goals) or len(genome.widths)!=len(goals) or len(genome.centers)!=len(goals)
            or any(s not in CURVES for s in genome.shapes)
            or any(w not in (.5,.75,1.,1.5,2.) for w in genome.widths)
            or any(c not in (.8,1.,1.2) for c in genome.centers)
            or genome.combine not in ('product','max','sum') or genome==seed(goals)):
            raise ValueError('Invalid source genome')
        source=equation(goals,genome)
        if r['source']!=source or hashlib.sha256(capsule(source,r['params'],r['size'])).hexdigest()!=r['sha256']:
            raise ValueError('Source capsule fingerprint mismatch')
        hashes=tuple(record['train_inputs'])+tuple(record['holdout_inputs'])
        if not 2<=len(hashes)<=8 or any(not isinstance(h,str) or len(h)!=64 or any(c not in '0123456789abcdef' for c in h) for h in hashes):
            raise ValueError('Invalid source provenance')
        shapes=tuple(s for s in CURVES if s in genome.shapes and s!='linear')
        if not shapes:raise ValueError('No non-linear curve to transfer')
        return {'source_sha256':r['sha256'],'shapes':shapes,'source_inputs':hashes}
    except (KeyError,TypeError,IndexError,ValueError) as exc:
        raise ValueError('Invalid transferable spectral evidence') from exc

def equation_for(domain,detector,ms,scale,shape,depth):
    a=f'exp(-dt/{ms/1000:.8g})'
    level='abs(x)' if detector=='absolute' else 'x*x'
    env=f'{level}*(1-{a})+s0*{a}'
    measured='t0' if detector=='absolute' else 'sqrt(max(0,t0))'
    lines=[f't0 = {env}',f't1 = min(1,max(0,2*{measured}))']
    current='t1'
    for i in range(depth):
        name='t'+str(i+2);lines.append(name+' = '+curve(shape,current));current=name
    if domain=='dynamics':
        out=f'x*(1-{scale}*{current})'
    elif domain=='saturation':
        lines.append(f't5 = 1+{scale}*{current}')
        out='tanh(x*t5)/tanh(t5)'
    else:raise ValueError('Unsupported transfer domain')
    return '; '.join(lines+['out = '+out,'s0 = t0'])

def transfer(render,record,domain,train,holdout):
    """Native callback (compiled signal IR, rate, samples) -> samples."""
    evidence=import_structure(record)
    if domain not in ('dynamics','saturation'):raise ValueError('Unsupported transfer domain')
    seen_inputs=set(evidence['source_inputs'])
    def checked(items):
        rows=[]
        for rate,x,y in items:
            x,y=tuple(x),tuple(y)
            if not math.isfinite(rate) or not 8000<=rate<=192000 or not 16<=len(x)<=48000 or len(x)!=len(y):
                raise ValueError('Invalid transfer fixture')
            if not any(x) or any(not math.isfinite(v) or abs(v)>1 for v in x+y):raise ValueError('Invalid normalized samples')
            h=input_digest(x)
            if h in seen_inputs:raise ValueError('Reused cross-domain input')
            seen_inputs.add(h);rows.append((rate,x,y))
            if len(rows)>4:raise ValueError('Too many transfer fixtures')
        if not rows:raise ValueError('Empty split')
        return rows
    train,holdout=checked(train),checked(holdout)
    def score(program,fixtures):
        result=[]
        for rate,x,y in fixtures:
            a=render(program,rate,x)
            if len(a)!=len(y) or any(not math.isfinite(v) or abs(v)>32 for v in a):raise ValueError('Invalid native render')
            den=max(math.fsum(v*v for v in y),1e-6*math.fsum(v*v for v in x),1e-30)
            result.append(math.sqrt(math.fsum((u-v)**2 for u,v in zip(a,y))/den))
        return tuple(result)
    rows=[];seen=set()
    def add(source,kind,shape,depth,detector,ms,scale):
        program=compile_signal(source);h=hashlib.sha256(program).hexdigest()
        if h in seen:return
        seen.add(h);errors=score(program,train)
        rows.append({'kind':kind,'shape':shape,'depth':depth,'detector':detector,'ms':ms,
                     'scale':scale,'source':source,'sha256':h,'registers':program[8],
                     'train_errors':errors,'train_error':max(errors)})
    add('out=x','baseline','linear',0,'none',0,0)
    # Train the whole conventional comparator family, not dry or an
    # intentionally weak static processor. Same detector/time/strength axes.
    scales=(.25,.5,.75) if domain=='dynamics' else (1.,2.,3.)
    for detector,ms,scale,shape in itertools.product(('absolute','power'),(5,15,40),scales,('linear','quadratic')):
        add(equation_for(domain,detector,ms,scale,shape,1),'baseline',shape,1,detector,ms,scale)
    baseline_count=len(rows)
    for detector,ms,scale,shape,depth in itertools.product(('absolute','power'),(5,15,40),scales,evidence['shapes'],(1,2)):
        add(equation_for(domain,detector,ms,scale,shape,depth),'transfer',shape,depth,detector,ms,scale)
    def rank(r):return (r['train_error'],r['kind']!='baseline',r['registers'],r['sha256'])
    baseline=min(rows[:baseline_count],key=rank);best=min(rows,key=rank)
    old=score(compile_signal(baseline['source']),holdout)
    new=old if best==baseline else score(compile_signal(best['source']),holdout)
    promoted=best!=baseline and max(new)<.95*max(old) and all(b<=a+1e-9 for a,b in zip(old,new))
    return {'domain':domain,'source_evidence':evidence,'baseline':baseline,'selected':best,
            'accepted':best if promoted else baseline,'promoted':promoted,
            'baseline_holdout_errors':old,'candidate_holdout_errors':new,
            'accepted_holdout_errors':new if promoted else old,
            'baseline_candidates':baseline_count,'transfer_candidates':len(rows)-baseline_count,
            'candidate_count':len(rows),'trials':rows,
            'train_fixtures':[target_digest(*x) for x in train],
            'holdout_fixtures':[target_digest(*x) for x in holdout],
            'listening_verified':False,'release_qualified':False}
