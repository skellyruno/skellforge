"""Frozen-grammar, black-box target approximation with independent qualification.

The solver accepts paired training samples, not target implementation or target
domain hints. Qualification accepts a frozen plan and fresh samples separately.
The unchanged V37 primitive grammar supplies all equations; only graph composition
and ranking are new. No target-specific expressions are added here.
"""
from __future__ import annotations
from dataclasses import asdict,replace
import hashlib
import json
import math
from pathlib import Path
from .factory_engineering import propose,qualify
from .factory_unified_dsp import Stage,compile_graph
from .factory_discovery_memory import input_digest,target_digest

DOMAINS=('harmonics','dynamics','saturation')
MAX_COMPOSITIONS=48
MAX_ERROR=.05

def _json(v):return json.dumps(v,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def _hash(v):return hashlib.sha256(_json(v)).hexdigest()

def grammar():
    """Freeze exact seed equations/defaults and permitted composition policy."""
    seeds=[]
    seen=set()
    for domain in DOMAINS:
        for h in propose(domain):
            stage=Stage('stage_1','signal',h.source,h.defaults)
            g=compile_graph([stage])
            if g['sha256'] in seen:continue
            seen.add(g['sha256'])
            seeds.append({'domain':domain,'stage':asdict(stage),'sha256':g['sha256']})
    return {'schema':1,'seeds':seeds,'composition':'ordered two-stage serial',
            'beam_per_domain':3,'max_compositions':MAX_COMPOSITIONS,'absolute_error_limit':MAX_ERROR}

def _fixtures(rows,prior=()):
    seen=set(prior);out=[]
    for rate,x,y in rows:
        x,y=tuple(x),tuple(y)
        if (not math.isfinite(rate) or not 8000<=rate<=192000 or not 512<=len(x)<=48000 or len(x)!=len(y)
            or not any(x) or any(not math.isfinite(v) or abs(v)>1 for v in x)
            or any(not math.isfinite(v) or abs(v)>2 for v in y)):
            raise ValueError('Invalid black-box fixture')
        h=input_digest(x)
        if h in seen:raise ValueError('Previously used input')
        seen.add(h);out.append((rate,x,y))
        if len(out)>4:raise ValueError('Too many fixtures')
    if not out:raise ValueError('Empty fixture split')
    return out,seen

def _score(render,graph,fixtures):
    result=[]
    for rate,x,y in fixtures:
        z=render(graph['capsule'],rate,x,256)
        if len(z)!=len(y) or any(not math.isfinite(v) or abs(v)>32 for v in z):
            raise ValueError('Invalid black-box native render')
        den=max(math.fsum(v*v for v in y),1e-6*math.fsum(v*v for v in x),1e-30)
        result.append(math.sqrt(math.fsum((a-b)**2 for a,b in zip(z,y))/den))
    return result

def _graph(row):
    g=compile_graph(Stage(**s) for s in row['stages'])
    if g['sha256']!=row['sha256']:raise ValueError('Frozen graph fingerprint differs')
    return g

def plan(render,benchmark,train,*,budget=MAX_COMPOSITIONS,max_ns_per_frame=100000.):
    """Train on sample pairs only; freeze the strongest single-stage
    comparator and one challenger. No qualification audio is accepted here.
    Cost is measured on each distinct training rate using the supplied native
    prepared-block benchmark; it is not a real-time deadline guarantee.
    """
    if type(budget)!=int or not 1<=budget<=MAX_COMPOSITIONS:raise ValueError('Invalid composition budget')
    if not math.isfinite(max_ns_per_frame) or max_ns_per_frame<=0:raise ValueError('Invalid cost cap')
    train,inputs=_fixtures(train)
    frozen=grammar();rows=[];seen=set();rates=sorted({r for r,_,_ in train})
    def evaluate(stages,domains):
        g=compile_graph(stages);h=g['sha256']
        if h in seen:return None
        seen.add(h)
        errors=_score(render,g,train)
        costs=[float(benchmark(g['capsule'],r)) for r in rates]
        if any(not math.isfinite(c) or c<0 for c in costs):raise ValueError('Invalid native benchmark')
        row={'sha256':h,'stages':[asdict(s) for s in stages],'domains':list(domains),
             'training_errors':errors,'error':max(errors),'ns_per_frame':max(costs),
             'latency_samples':g['latency_samples'],'within_cost':max(costs)<=max_ns_per_frame}
        rows.append(row);return row
    for seed in frozen['seeds']:
        evaluate([Stage(**seed['stage'])],[seed['domain']])
    singles=tuple(rows)
    def rank(r):return (r['error'],len(r['stages']),r['sha256'])
    viable=[r for r in singles if r['within_cost']]
    if not viable:raise ValueError('No single-stage comparator fits cost budget')
    baseline=min(viable,key=rank)
    # Maintain diversity even when a single DSP family dominates training.
    beam=[]
    for domain in DOMAINS:
        beam.extend(sorted((r for r in viable if r['domains']==[domain] and
                            r['stages'][0]['source']!='out=x'),key=rank)[:frozen['beam_per_domain']])
    beam=sorted(beam,key=rank)
    pairs=[(a,b) for a in beam for b in beam]
    # Generic priority, independent of target identity: best summed single
    # errors first, then cross-family exploration for ties.
    pairs.sort(key=lambda ab:(ab[0]['error']+ab[1]['error'],
                              ab[0]['domains']==ab[1]['domains'],ab[0]['sha256'],ab[1]['sha256']))
    attempts=0
    for a,b in pairs:
        if attempts>=budget:break
        attempts+=1
        s1=Stage(**a['stages'][0]);s2=replace(Stage(**b['stages'][0]),key='stage_2')
        evaluate([s1,s2],[a['domains'][0],b['domains'][0]])
    selected=min((r for r in rows if r['within_cost']),key=rank)
    result={'schema':1,'grammar_sha256':_hash(frozen),'budget':budget,'composition_attempts':attempts,
            'max_ns_per_frame':max_ns_per_frame,'training_inputs':sorted(inputs),
            'training_fixtures':[target_digest(*v) for v in train],'baseline':baseline,'selected':selected,
            'single_candidates':len(singles),'candidate_count':len(rows),'trials':rows}
    return {'plan':result,'sha256':_hash(result)}

def assess(render,frozen,holdout,*,ledger=None):
    """One comparison of frozen single-stage baseline and chosen challenger.
    No search or repair on holdout. An optional append-only local ledger consumes
    holdout inputs BEFORE execution, even if a later render fails. One writer.
    """
    p=frozen['plan']
    if frozen['sha256']!=_hash(p) or p['schema']!=1 or p['grammar_sha256']!=_hash(grammar()):
        raise ValueError('Plan or grammar changed after freeze')
    baseline,selected=_graph(p['baseline']),_graph(p['selected'])
    if (not p['baseline']['within_cost'] or not p['selected']['within_cost']
        or p['candidate_count']!=len(p['trials']) or p['composition_attempts']>p['budget']):
        raise ValueError('Invalid frozen plan')
    held,_=_fixtures(holdout,p['training_inputs'])
    hashes=[input_digest(x) for _,x,_ in held]
    if ledger is not None:
        ledger.consume(hashes,frozen['sha256'])
    old=_score(render,baseline,held)
    new=old if baseline['sha256']==selected['sha256'] else _score(render,selected,held)
    safe=all(qualify(render,selected['capsule'],r) for r in sorted({v[0] for v in held}))
    promoted=(safe and selected['sha256']!=baseline['sha256'] and max(new)<.95*max(old)
              and all(b<=a+1e-9 for a,b in zip(old,new)))
    accepted=selected if promoted else baseline
    errors=new if promoted else old
    if not promoted and not all(qualify(render,baseline['capsule'],r) for r in sorted({v[0] for v in held})):
        raise ValueError('Baseline failed independent adversarial qualification')
    return {'schema':1,'plan_sha256':frozen['sha256'],'grammar_sha256':p['grammar_sha256'],
            'baseline_errors':old,'challenger_errors':new,'accepted_errors':errors,
            'promoted':promoted,'challenger_adversarial_pass':safe,
            'solved':max(errors)<=MAX_ERROR,'absolute_error_limit':MAX_ERROR,
            'accepted_sha256':accepted['sha256'],'accepted_stages':[asdict(s) for s in accepted['stages']],
            'holdout_inputs':hashes,'holdout_fixtures':[target_digest(*v) for v in held],
            'single_candidates':p['single_candidates'],'candidate_count':p['candidate_count'],
            'composition_attempts':p['composition_attempts'],
            'listening_verified':False,'release_qualified':False}

class HoldoutLedger:
    """Local bounded record of spent inputs. Exclusive-create publication;
    caller must serialize writers. Integrity checks are not authentication.
    """
    def __init__(self,folder):
        self.root=Path(folder);self.root.mkdir(parents=True,exist_ok=True)
    def consume(self,hashes,plan_sha):
        files=list(self.root.glob('spent-*.json'))
        if len(files)>=512:raise ValueError('Ledger full')
        used=set()
        def valid(h):return isinstance(h,str) and len(h)==64 and all(c in '0123456789abcdef' for c in h)
        for f in files:
            if f.is_symlink() or not f.is_file() or f.stat().st_size>4096:raise ValueError('Invalid ledger record')
            r=json.loads(f.read_bytes())
            if not isinstance(r,dict) or f.stem!='spent-'+_hash(r) or set(r)!={'plan_sha256','inputs'}:
                raise ValueError('Invalid ledger fingerprint')
            if not valid(r['plan_sha256']) or not isinstance(r['inputs'],list) or not 1<=len(r['inputs'])<=4 or not all(valid(h) for h in r['inputs']):
                raise ValueError('Invalid ledger inputs')
            used.update(r['inputs'])
        if not valid(plan_sha) or not 1<=len(hashes)<=4 or len(set(hashes))!=len(hashes) or not all(valid(h) for h in hashes):
            raise ValueError('Invalid holdout fingerprint')
        if used.intersection(hashes):raise ValueError('Qualification input already spent')
        r={'plan_sha256':plan_sha,'inputs':sorted(hashes)}
        with (self.root/('spent-'+_hash(r)+'.json')).open('xb') as f:f.write(_json(r))
