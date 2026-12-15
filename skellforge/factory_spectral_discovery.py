"""Bounded, deterministic synthesis of spectral DSP structures.

The search generates equations in the existing safe signal IR, then evaluates
compiled capsules using a caller-supplied native renderer. No arbitrary code,
audio-thread search, or automatic release promotion.
"""
from __future__ import annotations
from dataclasses import dataclass, replace
from itertools import product
import hashlib
import math
from .factory_spectral_program import SIZES, capsule, design_spectral_intent, _INTENTS

# Initial priors in the compiler's normalized frequency/magnitude units.
_PRIORS={'rumble':(.0014,.0008),'mud':(.003,.0022),'harsh':(.04,.025),
         'sibilance':(.075,.035),'quiet':(.015,.015)}
_SHAPES=('linear','quadratic','smoothstep','rational')

@dataclass(frozen=True)
class Genome:
    shapes: tuple
    widths: tuple
    centers: tuple
    combine: str='product'

def seed(goals):
    return Genome(('linear',)*len(goals),(1.,)*len(goals),(1.,)*len(goals))

def _mask(goal,shape,width,center):
    c,w=_PRIORS[goal];c*=center;w*=width
    v='m' if goal=='quiet' else 'f'
    x=f'min(1,max(0,({c:.12g}-{v})/{w:.12g}))' if goal in ('rumble','quiet') else f'max(0,1-abs({v}-{c:.12g})/{w:.12g})'
    if shape=='linear':return x
    if shape=='quadratic':return f'({x})*({x})'
    if shape=='smoothstep':return f'({x})*({x})*(3-2*({x}))'
    if shape=='rational':return f'({x})/(2-({x}))'
    raise ValueError('Unknown shape')

def equation(goals,genome):
    """Synthesize a new expression from primitive arithmetic operators."""
    if genome==seed(goals):
        # Preserve exact baseline arithmetic and constant spellings.
        terms=[f'(1-({_INTENTS[g][1]})*(1-exp(-2.763102111592855*p{i})))' for i,g in enumerate(goals)]
        return 'out = 1-p3*(1-'+'*'.join(terms)+')'
    cuts=[]
    for i,g in enumerate(goals):
        shape=_mask(g,genome.shapes[i],genome.widths[i],genome.centers[i])
        cuts.append(f'(({shape})*(1-exp(-2.763102111592855*p{i})))')
    if genome.combine=='product':
        return 'out = 1-p3*(1-'+'*'.join(f'(1-{x})' for x in cuts)+')'
    if genome.combine=='max':
        x=cuts[0]
        for cut in cuts[1:]:x=f'max({x},{cut})'
        return 'out = 1-p3*'+x
    if genome.combine=='sum':
        return 'out = 1-p3*min(1,'+'+'.join(cuts)+')'
    raise ValueError('Unknown combination')

def _mutations(genome,goals):
    for i,g in enumerate(goals):
        for key,options in (('shapes',_SHAPES),('widths',(.5,.75,1.,1.5,2.)),
                            ('centers',(.8,1.,1.2) if g not in ('quiet','rumble') else (1.,))):
            old=getattr(genome,key)
            for value in options:
                if value!=old[i]:
                    new=old[:i]+(value,)+old[i+1:]
                    yield replace(genome,**{key:new})
    if len(goals)>1:
        for method in ('product','max','sum'):
            if method!=genome.combine:yield replace(genome,combine=method)

def discover(render,prompt,train,holdout,*,max_latency_ms,rounds=3,beam_width=2,
             structural_budget=120,memory=None,strategy='legacy'):
    """Refine shape, topology, width, center, strength and FFT resolution.

    Baseline is the V29 parameter/resolution search on the SAME training data.
    Holdout is not rendered until search ends. No retries on the held-out split.
    Reports include compiled-byte hashes and training scores for every trial.
    """
    if type(max_latency_ms) not in (float,int) or not math.isfinite(max_latency_ms) or max_latency_ms<=0:
        raise ValueError('Invalid latency budget')
    if type(rounds)!=int or not 1<=rounds<=4 or type(beam_width)!=int or not 1<=beam_width<=4:
        raise ValueError('Invalid search limits')
    if type(structural_budget)!=int or not 1<=structural_budget<=192:
        raise ValueError('Invalid structural budget')
    if strategy not in ('legacy','geometry','curve','topology','strength'):
        raise ValueError('Unknown search strategy')
    design=design_spectral_intent(prompt);goals=design['goals'];defaults=design['defaults']
    def checked(items):
        items=tuple(items)
        if not 1<=len(items)<=4:raise ValueError('Use one to four fixtures per split')
        result=[]
        for rate,x,y in items:
            if not math.isfinite(rate) or not 8000<=rate<=192000 or not 1<=len(x)<=48000 or len(x)!=len(y):
                raise ValueError('Invalid discovery fixture')
            x,y=tuple(x),tuple(y)
            if not any(x) or any(not math.isfinite(v) or abs(v)>32 for a in (x,y) for v in a):
                raise ValueError('Invalid fixture audio')
            result.append((rate,x,y))
        return tuple(result)
    train,holdout=checked(train),checked(holdout)
    if {x for _,x,_ in train}&{x for _,x,_ in holdout}:
        raise ValueError('Training and holdout input must differ')
    context,learned=(memory.prepare(goals,train,holdout) if memory is not None else (None,[]))
    min_rate=min(rate for rate,_,_ in train+holdout)
    sizes=tuple(n for n in SIZES if 1000*n/min_rate<=max_latency_ms)
    if not sizes:raise ValueError('No FFT size fits latency budget')
    def score(blob,fixtures):
        n=int.from_bytes(blob[8:12],'little');errors=[]
        for rate,x,y in fixtures:
            actual=render(blob,rate,list(x)+[0.]*n)
            if len(actual)!=len(x)+n or any(not math.isfinite(v) or abs(v)>32 for v in actual):
                raise ValueError('Invalid native render')
            den=max(math.fsum(v*v for v in y),1e-6*math.fsum(v*v for v in x),1e-30)
            errors.append(math.sqrt(math.fsum((a-b)**2 for a,b in zip(actual[n:],y))/den))
        return tuple(errors)
    rows=[];seen=set();attempted=set();rejected=0
    def evaluate(genome,n,params,stage):
        nonlocal rejected
        key=(genome,n,params)
        if key in attempted:return None
        attempted.add(key)
        source=equation(goals,genome)
        try:blob=capsule(source,params,n)
        except ValueError:
            rejected+=1;return None
        digest=hashlib.sha256(blob).hexdigest()
        if digest in seen:return None
        seen.add(digest)
        errors=score(blob,train)
        row={'genome':genome,'size':n,'params':params,'source':source,'sha256':digest,
             'train_error':max(errors),'train_fixture_errors':errors,'stage':stage,
             'registers':blob[52+8]}
        rows.append(row);return row
    def rank(row):
        return (row['train_error'],row['size'],row['registers'],row['sha256'])
    g=seed(goals)
    if equation(goals,g)!=design['source']:raise RuntimeError('V29 seed mismatch')
    axes=[tuple(sorted({max(0.,min(1.,defaults[i]*k)) for k in (.5,1.,1.5)})) for i in range(len(goals))]
    for n in sizes:
        for strengths in product(*axes):
            p=tuple(strengths)+defaults[len(goals):]
            evaluate(g,n,p,0)
    baseline=min(rows,key=rank);base_count=len(rows)
    # Reload only validated, compatible exact capsules. All historical winners
    # compete afresh on training, and never change the V29 comparator.
    learned_count=0
    for row in learned:
        try:
            info=row['genome'];g1=Genome(tuple(info['shapes']),tuple(info['widths']),tuple(info['centers']),info['combine'])
            if (len(g1.shapes)!=len(goals) or len(g1.widths)!=len(goals) or len(g1.centers)!=len(goals)
                or any(s not in _SHAPES for s in g1.shapes)
                or any(w not in (.5,.75,1.,1.5,2.) for w in g1.widths)
                or any(c not in (.8,1.,1.2) for c in g1.centers)
                or g1.combine not in ('product','max','sum')):
                raise ValueError('Invalid learned genome')
            n=row['size'];p=tuple(row['params'])
            source=equation(goals,g1)
            if source!=row['source'] or hashlib.sha256(capsule(source,p,n)).hexdigest()!=row['sha256']:
                raise ValueError('Learned capsule mismatch')
        except (KeyError,TypeError,ValueError,IndexError) as exc:
            raise ValueError('Invalid learned capsule') from exc
        if n in sizes and evaluate(g1,n,p,-1) is not None:learned_count+=1
    frontier=sorted(rows,key=rank)[:beam_width] if learned_count else [baseline]
    expanded=set();remaining=structural_budget
    for stage in range(1,rounds+1):
        new=[]
        for parent in frontier:
            if parent['sha256'] in expanded:continue
            expanded.add(parent['sha256'])
            genomes=list(_mutations(parent['genome'],goals))
            candidates=[(a,parent['size'],parent['params']) for a in genomes]
            candidates.extend((parent['genome'],n,parent['params']) for n in sizes if n!=parent['size'])
            for i in range(len(goals)):
                for delta in (-.125,.125):
                    p=list(parent['params']);p[i]=min(1.,max(0.,p[i]+delta))
                    candidates.append((parent['genome'],parent['size'],tuple(p)))
            if strategy!='legacy':
                def family(item):
                    genome,n,params=item;old=parent['genome']
                    if genome.widths!=old.widths or genome.centers!=old.centers:return 'geometry'
                    if genome.shapes!=old.shapes:return 'curve'
                    if genome.combine!=old.combine:return 'topology'
                    if params!=parent['params']:return 'strength'
                    return 'resolution'
                candidates.sort(key=lambda item:family(item)!=strategy)
            for genome,n,params in candidates:
                if (genome,n,params) in attempted:continue
                if remaining<=0:break
                remaining-=1
                row=evaluate(genome,n,params,stage)
                if row is not None:new.append(row)
            if remaining<=0:break
        if not new:break
        # Expand the strongest unexplored structures, including a runner-up.
        frontier=sorted((r for r in rows if r['sha256'] not in expanded),key=rank)[:beam_width]
        if not frontier or remaining<=0:break
    # Keep this an architecture experiment: a stronger parameter-only result
    # may be logged, but cannot be mislabeled as a discovered structure.
    architectures=[r for r in rows if r['genome']!=g]
    # Select among ALL candidates, including V29 and numerical refinements.
    # An architecture is only credited if it actually wins the training search.
    best=min(rows,key=lambda r:(r['train_error'],r['sha256']!=baseline['sha256'],r['size'],r['registers'],r['sha256']))
    def test(row):return score(capsule(row['source'],row['params'],row['size']),holdout)
    old=test(baseline);new=old if best['sha256']==baseline['sha256'] else test(best)
    promoted=(best['sha256']!=baseline['sha256'] and max(new)<.95*max(old)
              and all(b<=a+1e-9 for a,b in zip(old,new)))
    accepted=best if promoted else baseline
    def public(row):
        h=row['genome']
        return {**row,'genome':{'shapes':h.shapes,'widths':h.widths,'centers':h.centers,'combine':h.combine}}
    report={'prompt':prompt,'goals':goals,'labels':design['labels'],
            'learned_candidates':learned_count,'strategy':strategy,
            'candidate_count':len(rows),'baseline_candidates':base_count,
            'structural_candidates':len(architectures),'rejected_compile':rejected,
            'refinement_attempts':structural_budget-remaining,
            'baseline':public(baseline),'selected':public(best),'accepted':public(accepted),
            'baseline_holdout_errors':old,'candidate_holdout_errors':new,
            'accepted_holdout_errors':new if promoted else old,'promoted':promoted,
            'discovered_architecture':promoted and best['genome']!=g,
            'latency_samples':accepted['size'],'worst_case_latency_ms':1000*accepted['size']/min_rate,
            'trials':[public(r) for r in rows],
            'listening_verified':False,'release_qualified':False}
    if memory is not None:report['archive_record']=memory.append(context,report)
    return report
