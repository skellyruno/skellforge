"""Budgeted research-task selection and evidence-based capability diagnostics.

The scheduler learns from measured development experiments, not holdout or
exhaustive audit outcomes. A rejected transformation is evidence about the
current search/representation, not proof that a mathematical task is impossible.
"""
from __future__ import annotations
import math
import statistics
from collections import Counter
from .factory_generalization import _hash
from .factory_transformation_sequences import explore
from .factory_execution_intelligence import context,_load,features
from .factory_active_execution import active_plan,update_model,_committee,_estimate
from .factory_rational_transform import _graph

def _gap(reason):
    if 'State budget' in reason:return 'higher-order-representation'
    if 'binary64' in reason:return 'exact-coefficient-representation'
    if 'Intermediate' in reason or 'headroom' in reason:return 'intermediate-domain-certificate'
    if 'contraction' in reason:return 'stronger-stability-certificate'
    return 'unclassified-rejection'

def preflight(descriptors):
    ds=list(descriptors);search=explore(ds)
    root=search['nodes'][0];base=root['row']
    reasons=Counter(_gap(r['reason']) for r in search['rejected'])
    candidates=search['nodes'][1:]
    classes=Counter('recursive' if len(n['steps'])>1 else n['steps'][0]['rule'] for n in candidates)
    max_reduction=max((1-n['row']['registers']/base['registers'] for n in candidates),default=0.)
    profile={'stages':base['stage_count'],'registers':base['registers'],'states':base['state_slots'],
             'candidates':len(candidates),'max_register_reduction':max_reduction,
             'cancellation_available':any(any(s['rule']=='cancelled' for s in n['steps']) for n in candidates)}
    return {'group':_hash([d['sha256'] for d in ds]),'descriptors':ds,'profile':profile,
            'graphs':[n['row']['graph_sha256'] for n in search['nodes']],
            'available_hypotheses':dict(classes),'rejection_counts':dict(reasons),
            'rejection_evidence':search['rejected'],'truncated':search['truncated'],
            'blocked':not candidates,'symbolic_attempts':search['attempts']}

def experience(frozen):
    """Derive historical reward from paired search timings only.
    Retain failures as zero reward; no retrospective exhaustive labels.
    """
    p=frozen['plan']
    if frozen['sha256']!=_hash(p) or p['policy']!='active':raise ValueError('Invalid active evidence')
    info=preflight(p['descriptors'])
    nodes={_hash(n) for n in explore(p['descriptors'])['nodes']}
    if any(_hash(t['node']) not in nodes for t in p['trials']):raise ValueError('Unknown experiment candidate')
    if len(p['trials'])!=p['measured_candidates'] or len({t['node']['row']['graph_sha256'] for t in p['trials']})!=len(p['trials']):
        raise ValueError('Invalid measurement count')
    gains=[];rule_outcomes=[]
    for t in p['trials']:
        timing=t['timing'];a=timing['baseline_ns_per_frame'];b=timing['candidate_ns_per_frame']
        if len(a)!=5 or len(b)!=5 or any(not math.isfinite(v) or v<=0 for v in a+b):
            raise ValueError('Invalid paired timing')
        if timing['rate']!=p['training_rate'] or statistics.median(a)!=timing['baseline_median'] or statistics.median(b)!=timing['candidate_median']:
            raise ValueError('Timing evidence mismatch')
        gain=1-statistics.median(b)/statistics.median(a)
        gains.append(gain)
        rule='recursive' if len(t['node']['steps'])>1 else t['node']['steps'][0]['rule']
        rule_outcomes.append({'rule':rule,'gain':gain,'material_improvement':gain>=.05})
    return {'group':info['group'],'profile':info['profile'],'source_plan':frozen['sha256'],
            'context':p['context'],'gain':max([0.]+gains),'success':max([0.]+gains)>=.05,
            'candidate_measurements':len(gains),'rule_outcomes':rule_outcomes}

def _distance(a,b):
    keys=('stages','registers','states','candidates')
    return (sum(abs(a[k]-b[k])/max(1,a[k],b[k]) for k in keys)
            +abs(a['max_register_reduction']-b['max_register_reduction'])
            +float(a['cancellation_available']!=b['cancellation_available']))

def _priority(info,history,model):
    p=info['profile'];weighted=[(1/(1+4*_distance(p,r['profile'])),r) for r in history]
    mass=sum(w for w,_ in weighted)
    probability=(1+sum(w*float(r['success']) for w,r in weighted))/(2+mass)
    gain=(.15+sum(w*r['gain'] for w,r in weighted))/(1+mass)
    uncertainty=1/math.sqrt(2+mass)
    rules={}
    for rule in info['available_hypotheses']:
        outcomes=[(w,o) for w,r in weighted for o in r['rule_outcomes'] if o['rule']==rule]
        rules[rule]=(1+sum(w*o['material_improvement'] for w,o in outcomes))/(2+sum(w for w,_ in outcomes))
    # Independent structural cost prediction; no actual benchmark at preflight.
    nodes=explore(info['descriptors'])['nodes'];committee=_committee(model['observations'])
    baseline=_estimate(features(nodes[0]['row']),committee)
    optimistic=min((_estimate(features(n['row']),committee)['lower'] for n in nodes[1:]),default=baseline['prediction'])
    predicted=max(0.,min(1.,1-optimistic/baseline['prediction']))
    score=.4*probability*gain+.35*predicted+.15*max(rules.values(),default=.5)*p['max_register_reduction']+.10*uncertainty
    return {'score':score,'estimated_success':probability,'historical_gain':gain,
            'uncertainty':uncertainty,'optimistic_gain':predicted,'rule_success':rules}

def campaign(groups,benchmark,model,history,*,hardware_id,rate=48000,task_budget=2,candidate_budget=2,policy='learned'):
    """Select whole research tasks before native measurements. Each policy
    uses the same active inner search, fixed per-task cap and task budget.
    Blocked tasks are diagnosed without spending native measurements.
    """
    if type(task_budget)!=int or not 1<=task_budget<=8 or type(candidate_budget)!=int or not 1<=candidate_budget<=4:
        raise ValueError('Invalid research budget')
    if policy not in ('learned','fifo'):raise ValueError('Invalid research policy')
    ctx=context(hardware_id,rate);m=_load(model,ctx)
    history=[experience(v) for v in history]
    if any(r['context']!=ctx or r['group'] not in m['groups'] for r in history):
        raise ValueError('Historical evidence not bound to model context')
    if len({r['group'] for r in history})!=len(history):raise ValueError('Duplicate history')
    groups=list(groups)
    if not 1<=len(groups)<=8:raise ValueError('Use one to eight research tasks')
    infos=[preflight(ds) for ds in groups]
    seen={r['graph'] for r in m['observations']};ids=set(m['groups'])
    for info in infos:
        if info['group'] in ids or seen.intersection(info['graphs']):raise ValueError('Research task overlaps earlier evidence')
        seen.update(info['graphs']);ids.add(info['group'])
    blocked=[v for v in infos if v['blocked']]
    # Exclude tasks that cannot spend the same fixed candidate budget;
    # preserve these as deferred, not a failed native hypothesis.
    deferred=[v for v in infos if not v['blocked'] and v['profile']['candidates']<candidate_budget]
    pending=[v for v in infos if not v['blocked'] and v not in deferred]
    current=model;records=[];decisions=[]
    for _ in range(min(task_budget,len(pending))):
        m=_load(current,ctx)
        ranked=[(v,_priority(v,history,m)) for v in pending]
        chosen,score=(max(ranked,key=lambda v:(v[1]['score'],v[0]['group'])) if policy=='learned' else ranked[0])
        decisions.append({'selected':chosen['group'],'rankings':[{'group':v['group'],**s} for v,s in ranked]})
        frozen=active_plan(chosen['descriptors'],benchmark,current,hardware_id=hardware_id,rate=rate,
                           min_budget=candidate_budget,max_budget=candidate_budget)
        if frozen['plan']['measured_candidates']!=candidate_budget:raise ValueError('Unequal inner measurement budget')
        e=experience(frozen);successor=update_model(current,frozen,hardware_id=hardware_id,rate=rate)
        records.append({'group':chosen['group'],'plan':frozen,'experience':e,
                        'parent_model':current['sha256'],'successor_model':successor['sha256']})
        history.append(e);current=successor;pending.remove(chosen)
    data={'schema':1,'policy':policy,'context':ctx,'initial_model':model['sha256'],
          'tasks':infos,'blocked_groups':[v['group'] for v in blocked],
          'deferred_groups':[v['group'] for v in deferred+pending],'decisions':decisions,
          'records':records,'final_model':current,'task_budget':task_budget,'candidate_budget':candidate_budget,
          'actual_measurements':sum(r['experience']['candidate_measurements'] for r in records),
          'training_gain_sum':sum(r['experience']['gain'] for r in records),'release_qualified':False}
    return {'campaign':data,'sha256':_hash(data)}

def compare_campaigns(learned,fifo,exhaustive):
    """Retrospective oracle audit only; never feed into campaign updates.
    Compare selection opportunity and realized candidate regret separately.
    """
    l,b=(v['campaign'] for v in (learned,fifo))
    if any(v['sha256']!=_hash(v['campaign']) for v in (learned,fifo)):raise ValueError('Campaign changed')
    if l['policy']!='learned' or b['policy']!='fifo' or any(l[k]!=b[k] for k in
           ('context','initial_model','tasks','task_budget','candidate_budget','actual_measurements')):
        raise ValueError('Unequal research campaigns')
    truth={}
    for frozen in exhaustive:
        p=frozen['plan']
        if frozen['sha256']!=_hash(p):raise ValueError('Audit plan changed')
        group=_hash([d['sha256'] for d in p['descriptors']])
        if group in truth:raise ValueError('Duplicate exhaustive group')
        ratios={p['baseline']['row']['graph_sha256']:1.}
        for t in p['trials']:
            ratios[t['node']['row']['graph_sha256']]=t['timing']['candidate_median']/t['timing']['baseline_median']
        if len(ratios)!=p['candidate_count']:raise ValueError('Incomplete exhaustive audit')
        truth[group]=ratios
    eligible=[v for v in l['tasks'] if not v['blocked'] and v['profile']['candidates']>=l['candidate_budget']]
    if set(truth)!={v['group'] for v in eligible}:raise ValueError('Missing exhaustive task')
    oracle={k:max(0.,1-min(v.values())) for k,v in truth.items()}
    best=sum(sorted(oracle.values(),reverse=True)[:len(l['records'])])
    def score(c):
        selected=sum(oracle[r['group']] for r in c['records'])
        realized=sum(max(0.,1-truth[r['group']][r['plan']['plan']['selected']['row']['graph_sha256']]) for r in c['records'])
        return {'selected_oracle_gain':selected,'realized_oracle_gain':realized,
                'task_selection_regret':best-selected,'within_task_regret':selected-realized}
    return {'learned':score(l),'fifo':score(b),'oracle_gain':best,'measurements_per_policy':l['actual_measurements'],
            'exhaustive_audit_measurements':sum(len(v)-1 for v in truth.values()),'release_qualified':False}
