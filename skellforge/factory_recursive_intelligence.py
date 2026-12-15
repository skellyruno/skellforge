"""Learn which bounded spectral search policy works on future DSP tasks.

Two nested splits: each task has its own audio training and validation;
the meta optimizer selects a strategy on development tasks only. An entirely
different task cohort is reserved for the final comparison. No automatic
source rewriting, production promotion, audio storage or release authority.
"""
from __future__ import annotations
import hashlib
import json
import math
from pathlib import Path
from .factory_discovery_memory import input_digest,target_digest
from .factory_spectral_discovery import discover

STRATEGIES=('legacy','geometry','curve','topology','strength')
def _json(obj):
    return json.dumps(obj,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def _digest(obj):return hashlib.sha256(_json(obj)).hexdigest()

def learn_policy(render,development,qualification,*,structural_budget=8,max_latency_ms=25,rounds=2,beam_width=2):
    """Each task is (prompt, train fixtures, holdout fixtures).

    Compare the same structural attempt budget and fixed baseline grid.
    Historical seeds disabled so the experiment isolates search ordering.
    Report achieved error and actual candidate/attempt counts, not CPU time.
    """
    if type(structural_budget)!=int or not 1<=structural_budget<=32:raise ValueError('Invalid meta search budget')
    if type(rounds)!=int or not 1<=rounds<=4 or type(beam_width)!=int or not 1<=beam_width<=4:
        raise ValueError('Invalid meta search limits')
    if type(max_latency_ms) not in (int,float) or not math.isfinite(max_latency_ms) or max_latency_ms<=0:
        raise ValueError('Invalid latency budget')
    seen=set()
    def cohort(tasks):
        tasks=tuple(tasks)
        if not 1<=len(tasks)<=4:raise ValueError('Use one to four tasks per cohort')
        result=[]
        for prompt,train,holdout in tasks:
            splits=[]
            for fixtures in (train,holdout):
                fixtures=tuple(fixtures)
                if not 1<=len(fixtures)<=4:raise ValueError('Invalid split')
                rows=[]
                for rate,x,y in fixtures:
                    x,y=tuple(x),tuple(y)
                    if (not math.isfinite(rate) or not 8000<=rate<=192000 or not 16<=len(x)<=48000 or len(x)!=len(y)
                        or not any(x) or any(not math.isfinite(v) or abs(v)>32 for v in x+y)):
                        raise ValueError('Invalid meta fixture')
                    key=input_digest(x)
                    if key in seen:raise ValueError('Audio reused across meta tasks or splits')
                    seen.add(key);rows.append((rate,x,y))
                splits.append(tuple(rows))
            result.append((prompt,*splits))
        return tuple(result)
    development=cohort(development);qualification=cohort(qualification)
    def descriptor(task):
        prompt,train,holdout=task
        return {'prompt_sha256':hashlib.sha256(prompt.encode()).hexdigest(),
                'train':[target_digest(*x) for x in train],'holdout':[target_digest(*x) for x in holdout]}
    def evaluate(strategy,tasks):
        rows=[]
        for prompt,train,holdout in tasks:
            q=discover(render,prompt,train,holdout,max_latency_ms=max_latency_ms,rounds=rounds,
                       beam_width=beam_width,structural_budget=structural_budget,strategy=strategy)
            old=q['baseline_holdout_errors'];new=q['accepted_holdout_errors']
            # Zero baseline cannot be improved; ratios use a fixed floor.
            ratios=[b/max(a,1e-12) if a>1e-12 else (1. if b<=1e-12 else b/1e-12)
                    for a,b in zip(old,new)]
            rows.append({'ratios':ratios,'baseline_errors':old,'accepted_errors':new,
                         'attempts':q['refinement_attempts'],'candidates':q['candidate_count'],
                         'winner_sha256':q['accepted']['sha256']})
        return {'strategy':strategy,'tasks':rows,
                'mean_ratio':math.fsum(v for r in rows for v in r['ratios'])/sum(len(r['ratios']) for r in rows)}
    trials=[evaluate(strategy,development) for strategy in STRATEGIES]
    selected=min(trials,key=lambda r:(r['mean_ratio'],r['strategy']!='legacy',STRATEGIES.index(r['strategy'])))
    baseline=evaluate('legacy',qualification)
    challenger=baseline if selected['strategy']=='legacy' else evaluate(selected['strategy'],qualification)
    pairs=[(a,b) for old,new in zip(baseline['tasks'],challenger['tasks'])
           for a,b in zip(old['accepted_errors'],new['accepted_errors'])]
    promoted=(selected['strategy']!='legacy' and challenger['mean_ratio']<.95*baseline['mean_ratio']
              and all(b<=a+1e-9 for a,b in pairs))
    return {'schema':1,'domain':'spectral-policy','strategy':selected['strategy'] if promoted else 'legacy',
            'selected_strategy':selected['strategy'],'promoted':promoted,
            'budget':structural_budget,'rounds':rounds,'beam_width':beam_width,'max_latency_ms':max_latency_ms,
            'development_tasks':[descriptor(t) for t in development],
            'qualification_tasks':[descriptor(t) for t in qualification],
            'input_sha256':sorted(seen),'development_trials':trials,
            'qualification_baseline':baseline,'qualification_challenger':challenger,
            'listening_verified':False,'release_qualified':False}

def save_policy(path,report):
    """Export immutable evidence; no implicit activation or overwrite."""
    data=_json({'report':report,'sha256':_digest(report)})
    if len(data)>131072:raise ValueError('Oversize policy')
    with Path(path).open('xb') as f:f.write(data)
    return Path(path)

def load_policy(path):
    """Integrity check, not an authenticity signature. Explicit opt-in only."""
    p=Path(path)
    if p.stat().st_size>131072:raise ValueError('Oversize policy')
    data=json.loads(p.read_bytes());r=data['report']
    if (data['sha256']!=_digest(r) or r.get('schema')!=1 or r.get('domain')!='spectral-policy'
        or r.get('strategy') not in STRATEGIES or r.get('release_qualified') is not False):
        raise ValueError('Invalid policy evidence')
    if r['strategy']!='legacy':
        a=r['qualification_baseline'];b=r['qualification_challenger']
        if (r.get('promoted') is not True or b['strategy']!=r['strategy'] or a['strategy']!='legacy'
            or not b['mean_ratio']<.95*a['mean_ratio']
            or len(a['tasks'])!=len(b['tasks'])
            or any(len(x['accepted_errors'])!=len(y['accepted_errors']) or any(v>u+1e-9
                   for u,v in zip(x['accepted_errors'],y['accepted_errors']))
                   for x,y in zip(a['tasks'],b['tasks']))):
            raise ValueError('Policy did not pass qualification')
    return r

def discover_with_policy(render,prompt,train,holdout,policy,*,memory=None):
    """Apply a stored strategy to a genuinely new task, with ordinary DSP gate."""
    train,holdout=tuple(train),tuple(holdout)
    prior=set(policy['input_sha256'])
    if any(input_digest(x) in prior for _,x,_ in holdout):
        raise ValueError('Policy qualification audio cannot be reused as fresh holdout')
    return discover(render,prompt,train,holdout,strategy=policy['strategy'],memory=memory,
                    structural_budget=policy['budget'],rounds=policy['rounds'],
                    beam_width=policy['beam_width'],max_latency_ms=policy['max_latency_ms'])
