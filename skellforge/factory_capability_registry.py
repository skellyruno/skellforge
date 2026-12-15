"""Explicit, evidence-gated admission and reuse of synthesized capabilities.

Research only. A local content hash is integrity, not authentication.
Admission reruns independent native qualification and never modifies the
default grammar, production code, or existing product identity.
"""
from __future__ import annotations
from dataclasses import replace
import math
from .factory_capability_synthesis import load_capability,qualify_synthesis,semantic_check
from .factory_generalization import _hash,_fixtures,_score,_graph,grammar,plan,MAX_ERROR
from .factory_failure_intelligence import _row
from .factory_unified_dsp import Stage,compile_graph
from .factory_engineering import qualify
from .factory_discovery_memory import input_digest,target_digest

def _success(frozen,result):
    """Check report binding and numerical gates; not proof of execution."""
    p=frozen['plan']
    if frozen['sha256']!=_hash(p) or p['grammar_sha256']!=_hash(grammar()):
        raise ValueError('Synthesis plan integrity failure')
    d=p['selected'].get('descriptor')
    if d is None:raise ValueError('No synthesized descriptor')
    cap=load_capability(d)
    if (result['plan_sha256']!=frozen['sha256'] or result['parent_assessment']!=p['parent_assessment']
        or result['promoted'] is not True or result['solved'] is not True
        or result['release_qualified'] is not False or result['listening_verified'] is not False
        or result['accepted_capability'] is None or _hash(result['accepted_capability'])!=_hash(d)
        or result['accepted_sha256']!=p['selected']['sha256']
        or d['capability']['graph_sha256']!=p['selected']['sha256']
        or _graph(p['selected'])['sha256']!=d['capability']['graph_sha256']):
        raise ValueError('Unqualified or mismatched capability')
    a,b,c,e=(result[k] for k in ('prior_errors','baseline_errors','challenger_errors','accepted_errors'))
    if (not 1<=len(a)==len(b)==len(c)==len(e)<=4
        or any(type(v) not in (float,int) or not math.isfinite(v) or v<0 for v in a+b+c+e)
        or c!=e or max(c)>MAX_ERROR or not max(c)<.95*min(max(a),max(b))
        or any(v>min(x,y)+1e-9 for x,y,v in zip(a,b,c))):
        raise ValueError('Invalid independent error evidence')
    s=result['semantic_check'];costs=result['costs_ns_per_frame'];h=result['holdout_inputs']
    if (s['passed'] is not True or type(s['cases'])!=int or s['cases']<16 or s['cases']%8
        or not math.isfinite(s['max_absolute_error']) or not 0<=s['max_absolute_error']<=1e-10
        or not 2<=len(costs)<=4 or s['cases']!=8*len(costs)
        or any(not math.isfinite(v) or not 0<=v<=p['max_ns_per_frame'] for v in costs)
        or len(h)!=len(c) or len(set(h))!=len(h)
        or any(not isinstance(v,str) or len(v)!=64 or any(ch not in '0123456789abcdef' for ch in v) for v in h)
        or set(h).intersection(p['training_inputs'])):
        raise ValueError('Invalid semantic, cost or holdout evidence')
    return cap

def admit(render,benchmark,knowledge,synthesis_key,fresh,*,ledger):
    """Second independent native test before research-library admission.
    The synthesis record must already be linked to its failure ancestor.
    Unsuccessful admission is also recorded; never activate automatically.
    """
    records=knowledge.read()
    if synthesis_key not in records:raise ValueError('Unknown synthesis evidence')
    entry=records[synthesis_key];r=entry['report'];frozen=r['plan'];original=r['result']
    _success(frozen,original)
    if not entry['parents'] or not any(_hash(records[k]['report'].get('result'))==frozen['plan']['parent_assessment']
                                      for k in entry['parents']):
        raise ValueError('Missing matching failed experiment ancestor')
    held,_=_fixtures(fresh,frozen['plan']['training_inputs']+original['holdout_inputs'])
    if len({rate for rate,_,_ in held})<2:raise ValueError('Admission requires at least two distinct rates')
    result=qualify_synthesis(render,benchmark,frozen,held,ledger=ledger)
    accepted=result['promoted'] and result['solved']
    if accepted:_success(frozen,result)
    data={'schema':1,'kind':'capability-admission','synthesis_key':synthesis_key,
          'admitted':accepted,'result':result,'release_qualified':False}
    return knowledge.append(data,(synthesis_key,)),data

def admitted(knowledge,key):
    """Reload a research capability only through its validated evidence chain."""
    records=knowledge.read();e=records.get(key)
    if e is None:raise ValueError('Unknown admission')
    r=e['report']
    if r.get('kind')!='capability-admission' or r.get('admitted') is not True or r.get('release_qualified') is not False:
        raise ValueError('Capability is not admitted')
    parent=r['synthesis_key']
    if e['parents']!=[parent] or parent not in records:raise ValueError('Invalid admission lineage')
    se=records[parent];s=se['report'];frozen=s['plan'];original=s['result']
    if not any(_hash(records[k]['report'].get('result'))==frozen['plan']['parent_assessment'] for k in se['parents']):
        raise ValueError('Missing failure ancestor')
    cap=_success(frozen,original);_success(frozen,r['result'])
    prior=set(frozen['plan']['training_inputs']+original['holdout_inputs'])
    if prior.intersection(r['result']['holdout_inputs']):raise ValueError('Admission reused original audio')
    return cap,sorted(prior.union(r['result']['holdout_inputs'])),r['result']['accepted_capability']['sha256']

def reuse_plan(render,benchmark,knowledge,key,training,*,max_ns_per_frame=100000.):
    """Search a new task using the frozen V38 baseline plus up to 7 extra
    candidates: admitted operator alone, and both orders with three trained
    single-stage seeds ranked on the admitted operator's output. No refitting of the admitted capability.
    """
    cap,prior,cap_sha=admitted(knowledge,key)
    train,seen=_fixtures(training,prior)
    baseline_plan=plan(render,benchmark,train,max_ns_per_frame=max_ns_per_frame)
    p=baseline_plan['plan'];baseline=p['selected'];rows=[]
    seed=Stage('stage_1','signal',cap.source())
    rows.append(_row([seed],'admitted-alone',render,benchmark,train,max_ns_per_frame))
    # Context-conditioned companion selection: score the seed against
    # transformed training input, not the original signal. This is an
    # additional training search and is accounted for separately.
    graph=compile_graph([seed])
    transformed=[(r,render(graph['capsule'],r,x,256),y) for r,x,y in train]
    context=[]
    for r in p['trials']:
        if len(r['stages'])!=1 or not r['within_cost'] or r['stages'][0]['source']=='out=x':continue
        g=_graph(r)
        errors=_score(render,g,transformed)
        context.append((max(errors),r['sha256'],r))
    singles=[r for _,_,r in sorted(context,key=lambda row:row[:2])[:3]]
    for r in singles:
        s=Stage(**r['stages'][0])
        for pair in ([seed,replace(s,key='stage_2')],[s,replace(seed,key='stage_2')]):
            rows.append(_row(pair,'admitted-composition',render,benchmark,train,max_ns_per_frame))
    viable=[r for r in rows if r['within_cost']]
    selected=min(viable,key=lambda r:(r['error'],len(r['stages']),r['sha256'])) if viable else None
    data={'schema':1,'admission_key':key,'capability_sha256':cap_sha,'grammar_sha256':p['grammar_sha256'],
          'training_inputs':sorted(seen),'training_fixtures':p['training_fixtures'],
          'baseline':baseline,'selected':selected,'baseline_candidates':p['candidate_count'],
          'additional_candidates':len(rows),'context_rankings':len(context),'trials':rows,'max_ns_per_frame':max_ns_per_frame}
    return {'plan':data,'sha256':_hash(data)}

def qualify_reuse(render,benchmark,knowledge,frozen,holdout,*,ledger):
    p=frozen['plan']
    if frozen['sha256']!=_hash(p) or p['schema']!=1 or p['grammar_sha256']!=_hash(grammar()):
        raise ValueError('Reuse plan integrity failure')
    cap,prior,sha=admitted(knowledge,p['admission_key'])
    if sha!=p['capability_sha256'] or not set(prior).issubset(p['training_inputs']):
        raise ValueError('Reuse capability or provenance mismatch')
    held,_=_fixtures(holdout,p['training_inputs'])
    hashes=[input_digest(x) for _,x,_ in held];ledger.consume(hashes,frozen['sha256'])
    baseline=_graph(p['baseline']);old=_score(render,baseline,held)
    selected=p['selected'];new=old;costs=[];safe=False
    if selected is not None:
        if not any(s['source']==cap.source() and s['kind']=='signal' for s in selected['stages']):
            raise ValueError('Reuse candidate lacks admitted semantics')
        g=_graph(selected);new=_score(render,g,held)
        rates=sorted({r for r,_,_ in held})
        costs=[float(benchmark(g['capsule'],r)) for r in rates]
        safe=(all(math.isfinite(v) and 0<=v<=p['max_ns_per_frame'] for v in costs)
              and all(qualify(render,g['capsule'],r) for r in rates))
    promoted=(safe and max(new)<.95*max(old) and all(b<=a+1e-9 for a,b in zip(old,new)))
    if not promoted and not all(qualify(render,baseline['capsule'],r) for r in sorted({v[0] for v in held})):
        raise ValueError('Baseline failed adversarial qualification')
    accepted=selected if promoted else p['baseline']
    return {'schema':1,'kind':'capability-reuse','plan_sha256':frozen['sha256'],'admission_key':p['admission_key'],
            'promoted':promoted,'solved':max(new if promoted else old)<=MAX_ERROR,
            'baseline_errors':old,'candidate_errors':new,'accepted_errors':new if promoted else old,
            'accepted_sha256':accepted['sha256'],'accepted_stages':accepted['stages'],
            'challenger_adversarial_pass':safe,'costs_ns_per_frame':costs,
            'holdout_inputs':hashes,'holdout_fixtures':[target_digest(*v) for v in held],
            'listening_verified':False,'release_qualified':False}
