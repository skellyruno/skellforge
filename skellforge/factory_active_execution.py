"""Uncertainty-aware sequential experiment selection, not a correctness oracle.

Leave-one-family-out residuals estimate model error, while a committee of
family-excluded fits estimates disagreement. These are heuristic uncertainty
scores, not calibrated confidence intervals. Only measured candidates may
enter the existing V45 native qualification gate.
"""
from __future__ import annotations
import math
import statistics
from .factory_execution_intelligence import (context,_load,_fit,_predict,features,
                                             FEATURES,plan_budgeted,evaluate_ranking)
from .factory_transformation_sequences import explore
from .factory_rational_transform import _graph
from .factory_transformations import _pair_measure
from .factory_generalization import _hash

def _committee(rows):
    scale,weights=_fit(rows)
    groups=sorted({r['group'] for r in rows})
    if len(groups)<3:raise ValueError('Require three independent development groups')
    members=[];residuals=[]
    for group in groups:
        subset=[r for r in rows if r['group']!=group]
        if len(subset)<len(FEATURES)+1:continue
        s,w=_fit(subset);members.append((s,w))
        residuals.extend(abs(math.log(r['cost']/_predict(r['features'],s,w)))
                         for r in rows if r['group']==group)
    if len(members)<2 or not residuals:raise ValueError('Insufficient group calibration')
    # Empirical upper residual quantile, with conservative minimum noise.
    q=sorted(residuals)[math.ceil(.9*len(residuals))-1]
    return scale,weights,members,max(.025,q)

def _estimate(f,committee):
    s,w,members,residual=committee
    center=math.log(_predict(f,s,w))
    votes=[math.log(_predict(f,a,b)) for a,b in members]
    spread=max(abs(v-center) for v in votes)
    # Penalize extrapolation beyond the observed feature maxima.
    novelty=max(0.,max(v/z-1. for v,z in zip(f,s)))
    uncertainty=min(5.,residual+spread+.15*novelty)
    return {'prediction':math.exp(center),'uncertainty_log':uncertainty,
            'lower':math.exp(center-uncertainty),'upper':math.exp(center+uncertainty),
            'feature_extrapolation':novelty}

def _observation(group,row,values):
    # V46's persistent format stores three repetitions. The full five-pair
    # record remains in the search plan for independent timing audit.
    values=list(values[:3])
    if len(values)!=3 or any(not math.isfinite(v) or v<=0 for v in values):
        raise ValueError('Invalid measurements')
    return {'group':group,'graph':row['graph_sha256'],'features':features(row),
            'measurements':values,'cost':statistics.median(values)}

def active_plan(descriptors,benchmark,model,*,hardware_id,rate=48000,min_budget=2,max_budget=4):
    if type(min_budget)!=int or type(max_budget)!=int or not 1<=min_budget<=max_budget<=16:
        raise ValueError('Invalid active measurement budget')
    ctx=context(hardware_id,rate);m=_load(model,ctx)
    ds=list(descriptors);search=explore(ds);root=search['nodes'][0]
    group=_hash([d['sha256'] for d in ds]);seen={r['graph'] for r in m['observations']}
    if group in m['groups'] or any(n['row']['graph_sha256'] in seen for n in search['nodes']):
        raise ValueError('Previously measured development graph')
    pending=list(search['nodes'][1:]);trials=[];decisions=[];new=[];rows=list(m['observations'])
    base=_graph(root['row']);stop='exhausted'
    while pending and len(trials)<max_budget:
        committee=_committee(rows)
        estimates=[(n,_estimate(features(n['row']),committee)) for n in pending]
        # Explore an optimistic low-cost candidate. Reserve a one-step
        # comparator before the minimum budget can be exhausted.
        require_one=not any(len(t['node']['steps'])==1 for t in trials)
        one=[v for v in estimates if len(v[0]['steps'])==1]
        incumbent=min((t['timing']['candidate_median'] for t in trials),default=math.inf)
        if trials:
            incumbent=min(incumbent,statistics.median([t['timing']['baseline_median'] for t in trials]))
        if len(trials)>=min_budget and (not require_one or not one) and all(
                e['lower']>=.95*incumbent for _,e in estimates):
            stop='no predicted material improvement'
            decisions.append({'action':'stop','incumbent_ns':incumbent,'remaining':len(pending),
                              'minimum_optimistic_ns':min(e['lower'] for _,e in estimates)})
            break
        pool=one if require_one and one and len(trials)>=min_budget-1 else estimates
        node,estimate=min(pool,key=lambda v:(v[1]['lower'],v[1]['prediction'],v[0]['row']['graph_sha256']))
        decisions.append({'action':'measure','graph':node['row']['graph_sha256'],**estimate,
                          'reserved_comparator':pool is one})
        timing=_pair_measure(benchmark,base['capsule'],_graph(node['row'])['capsule'],rate)
        if not new:
            new.append(_observation(group,root['row'],timing['baseline_ns_per_frame']))
            rows.append(new[-1])
        new.append(_observation(group,node['row'],timing['candidate_ns_per_frame']));rows.append(new[-1])
        trials.append({'node':node,'timing':timing});pending.remove(node)
    if pending and len(trials)>=max_budget:stop='budget exhausted'
    rank=lambda t:(t['timing']['candidate_median']/t['timing']['baseline_median'],t['node']['row']['graph_sha256'])
    eligible=[t for t in trials if rank(t)[0]<1.]
    singles=[t for t in eligible if len(t['node']['steps'])==1]
    selected=min(eligible,key=rank)['node'] if eligible else root
    single=min(singles,key=rank)['node'] if singles else root
    data={'schema':1,'descriptors':ds,'training_rate':rate,'max_nodes':search['max_nodes'],
          'baseline':root,'one_step':single,'selected':selected,'trials':trials,
          'attempts':search['attempts'],'candidate_count':len(search['nodes']),
          'rejected':search['rejected'],'truncated':search['truncated'],'policy':'active',
          'model_sha256':model['sha256'],'context':ctx,'min_budget':min_budget,'max_budget':max_budget,
          'measured_candidates':len(trials),'unmeasured_candidates':len(pending),
          'decisions':decisions,'stop_reason':stop,'new_observations':new,'release_qualified':False}
    return {'plan':data,'sha256':_hash(data)}

def update_model(model,frozen,*,hardware_id,rate=48000):
    """Preserve measured development experience only; never ingest audit or
    holdout timing. Rebuild observations from the actual paired records.
    The caller must treat the completed target as development thereafter."""
    ctx=context(hardware_id,rate);m=_load(model,ctx);p=frozen['plan']
    if frozen['sha256']!=_hash(p) or p['policy']!='active' or p['context']!=ctx or p['model_sha256']!=model['sha256']:
        raise ValueError('Invalid active learning lineage')
    search=explore(p['descriptors']);allowed={_hash(n) for n in search['nodes']}
    if _hash(p['baseline'])!=_hash(search['nodes'][0]):raise ValueError('Invalid baseline')
    group=_hash([d['sha256'] for d in p['descriptors']]);new=[]
    if not p['trials']:raise ValueError('No new measurements')
    for t in p['trials']:
        if _hash(t['node']) not in allowed:raise ValueError('Unknown measured candidate')
        timing=t['timing']
        if timing['rate']!=rate:raise ValueError('Timing rate mismatch')
        if not new:new.append(_observation(group,p['baseline']['row'],timing['baseline_ns_per_frame']))
        new.append(_observation(group,t['node']['row'],timing['candidate_ns_per_frame']))
    if _hash(new)!=_hash(p['new_observations']):raise ValueError('Observation mismatch')
    rows=m['observations']+new
    if group in m['groups'] or len({r['graph'] for r in rows})!=len(rows) or len(rows)>1024:
        raise ValueError('Duplicate or excessive learning evidence')
    s,w=_fit(rows)
    data={**m,'groups':sorted(m['groups']+[group]),'observations':rows,'scale':s,'weights':w,
          'parent_model':model['sha256'],'source_plan':frozen['sha256']}
    return {'model':data,'sha256':_hash(data)}

def audit_active(active,static,exhaustive):
    """Compare identical actual measurement budgets using the existing
    exhaustive regret audit; also retain uncertainty coverage diagnostics."""
    p=active['plan']
    if active['sha256']!=_hash(p) or p['policy']!='active':raise ValueError('Invalid active plan')
    if static['plan']['measured_candidates']!=p['measured_candidates']:
        raise ValueError('Unequal actual measurement budget')
    # The old audit requires learned policy label and budget; build a
    # comparison-only view without changing the archived original plan.
    view={**p,'policy':'learned','budget':p['measured_candidates']}
    audit=evaluate_ranking({'plan':view,'sha256':_hash(view)},static,exhaustive)
    e=exhaustive['plan']
    measured={t['node']['row']['graph_sha256']:t['timing']['candidate_median'] for t in e['trials']}
    estimates=[d for d in p['decisions'] if d['action']=='measure']
    audit.update({'empirical_interval_hits':sum(d['lower']<=measured[d['graph']]<=d['upper'] for d in estimates),
                  'interval_observations':len(estimates),'stop_reason':p['stop_reason'],
                  'candidate_measurement_savings':audit['exhaustive_measured']-audit['learned_measured']})
    return audit
