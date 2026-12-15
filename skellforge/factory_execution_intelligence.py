"""Machine-local learned execution cost and budgeted transformation selection.

Predict prepared native processing costs from compiled graph features. The
model ranks candidates, never certifies them. Exact graph proof and the
existing fresh native sequence qualification remain mandatory.
"""
from __future__ import annotations
import math
import platform
import statistics
from .factory_generalization import _hash
from .factory_signal_ir import compile_signal,HEADER,RECORD,OPS
from .factory_rational_transform import _graph
from .factory_transformation_sequences import explore
from .factory_transformations import _pair_measure

FEATURES=('intercept','stages','registers','states','arithmetic','constants','state_reads','input_reads')
def context(hardware_id,rate):
    # Caller supplies an opaque ID for the exact CPU/build/benchmark setup.
    # OS/ISA alone are not sufficient to transfer measured costs.
    if not isinstance(hardware_id,str) or not 1<=len(hardware_id)<=256:
        raise ValueError('Explicit hardware/build identity required')
    if not math.isfinite(rate) or not 8000<=rate<=192000:raise ValueError('Invalid rate')
    return {'hardware_id':hardware_id,'platform':platform.system(),'machine':platform.machine(),
            'rate':rate,'benchmark_protocol':'prepared-native-paired-v1'}

def features(row):
    g=_graph(row)
    counts={o:0 for o in OPS}
    for s in g['stages']:
        ir=compile_signal(s.source)
        for i in range(ir[8]):
            op=RECORD.unpack_from(ir,HEADER.size+i*RECORD.size)[0]
            counts[OPS[op]]+=1
    return [1.,float(row['stage_count']),float(sum(counts.values())),float(row['state_slots']),
            float(sum(counts[o] for o in ('add','sub','mul','div','neg'))),
            float(counts['const']),float(counts['state']),float(counts['input'])]

def _observations(descriptors,benchmark,ctx):
    search=explore(descriptors)
    group=_hash([d['sha256'] for d in descriptors])
    rows=[]
    for n in search['nodes']:
        r=n['row'];g=_graph(r)
        values=[float(benchmark(g['capsule'],ctx['rate'])) for _ in range(3)]
        if any(not math.isfinite(v) or v<=0 for v in values):raise ValueError('Invalid native timing')
        rows.append({'group':group,'graph':r['graph_sha256'],'features':features(r),
                     'measurements':values,'cost':statistics.median(values)})
    return rows

def _solve(a,b):
    n=len(b);m=[list(r)+[v] for r,v in zip(a,b)]
    for j in range(n):
        k=max(range(j,n),key=lambda i:abs(m[i][j]))
        m[j],m[k]=m[k],m[j]
        p=m[j][j]
        if abs(p)<1e-12:raise ValueError('Singular cost model')
        m[j]=[v/p for v in m[j]]
        for i in range(n):
            if i!=j:
                q=m[i][j];m[i]=[v-q*w for v,w in zip(m[i],m[j])]
    return [r[-1] for r in m]

def _fit(rows):
    # Standardized log-cost ridge regression, fixed regularizer.
    # Keep raw positive timing labels and do not infer causality from weights.
    width=len(FEATURES)
    scale=[max(1.,max(abs(r['features'][j]) for r in rows)) for j in range(width)]
    x=[[v/s for v,s in zip(r['features'],scale)] for r in rows]
    y=[math.log(r['cost']) for r in rows]
    a=[[math.fsum(v[i]*v[j] for v in x)+(.05 if i==j and i else 0.)
        for j in range(width)] for i in range(width)]
    b=[math.fsum(v[i]*z for v,z in zip(x,y)) for i in range(width)]
    return scale,_solve(a,b)

def _predict(f,scale,weights):
    return math.exp(max(-20.,min(20.,math.fsum(v/s*w for v,s,w in zip(f,scale,weights)))))

def train(groups,benchmark,*,hardware_id,rate=48000):
    """Separate whole graph families, not random nodes from the same family.
    Training observations retain unique graph IDs and timing repetitions.
    """
    groups=list(groups)
    if not 3<=len(groups)<=16:raise ValueError('Use 3–16 development groups')
    ctx=context(hardware_id,rate);rows=[];ids=set();graph_ids=set()
    for ds in groups:
        obs=_observations(ds,benchmark,ctx)
        if obs[0]['group'] in ids:raise ValueError('Repeated development group')
        ids.add(obs[0]['group'])
        # Deduplicate equivalent native capsules across groups.
        for r in obs:
            if r['graph'] not in graph_ids:rows.append(r);graph_ids.add(r['graph'])
    if len(rows)<len(FEATURES)+1:raise ValueError('Insufficient distinct observations')
    scale,weights=_fit(rows)
    data={'schema':1,'kind':'native-log-ridge','context':ctx,'features':list(FEATURES),
          'scale':scale,'weights':weights,'groups':sorted(ids),'observations':rows,
          'release_qualified':False}
    return {'model':data,'sha256':_hash(data)}

def _load(frozen,ctx):
    m=frozen['model']
    if frozen['sha256']!=_hash(m) or m['schema']!=1 or m['context']!=ctx or m['features']!=list(FEATURES):
        raise ValueError('Cost model or machine context mismatch')
    if len(m['observations'])<len(FEATURES)+1 or len(m['observations'])>1024:
        raise ValueError('Invalid observation count')
    for r in m['observations']:
        if (len(r['features'])!=len(FEATURES) or any(not math.isfinite(v) for v in r['features'])
            or not 0<r['cost']<math.inf or len(r['measurements'])!=3
            or any(not 0<v<math.inf for v in r['measurements'])
            or r['cost']!=statistics.median(r['measurements'])):raise ValueError('Invalid timing evidence')
    s,w=_fit(m['observations'])
    if s!=m['scale'] or any(abs(a-b)>1e-10 for a,b in zip(w,m['weights'])) or len(w)!=len(m['weights']):
        raise ValueError('Cost model coefficients inconsistent')
    return m

def plan_budgeted(descriptors,benchmark,model,*,hardware_id,rate=48000,budget=2,policy='learned'):
    """Rank before measurement and evaluate at most budget challengers.
    Both policies use the identical paired native evaluation protocol.
    Retain one-step comparator by reserving one slot when available.
    """
    if type(budget)!=int or not 1<=budget<=16 or policy not in ('learned','static'):
        raise ValueError('Invalid budget or policy')
    ctx=context(hardware_id,rate);m=_load(model,ctx)
    ds=list(descriptors);search=explore(ds);root=search['nodes'][0]
    group=_hash([d['sha256'] for d in ds])
    if group in m['groups']:raise ValueError('Development family reused')
    seen={r['graph'] for r in m['observations']}
    if any(n['row']['graph_sha256'] in seen for n in search['nodes']):
        raise ValueError('Development graph reused')
    ranked=[]
    for n in search['nodes'][1:]:
        r=n['row'];prediction=_predict(features(r),m['scale'],m['weights'])
        score=prediction if policy=='learned' else r['registers']+4*r['stage_count']+r['state_slots']
        ranked.append({'node':n,'predicted_ns_per_frame':prediction,'score':score})
    ranked.sort(key=lambda r:(r['score'],r['node']['row']['graph_sha256']))
    chosen=ranked[:budget]
    one=next((r for r in ranked if len(r['node']['steps'])==1),None)
    if one and not any(len(r['node']['steps'])==1 for r in chosen):
        chosen=chosen[:budget-1]+[one]
    base=_graph(root['row']);trials=[]
    for r in chosen:
        node=r['node'];cost=_pair_measure(benchmark,base['capsule'],_graph(node['row'])['capsule'],rate)
        trials.append({'node':node,'timing':cost})
    rank=lambda t:(t['timing']['candidate_median']/t['timing']['baseline_median'],t['node']['row']['graph_sha256'])
    eligible=[t for t in trials if rank(t)[0]<1.]
    singles=[t for t in eligible if len(t['node']['steps'])==1]
    selected=min(eligible,key=rank)['node'] if eligible else root
    single=min(singles,key=rank)['node'] if singles else root
    # Compatible with V45's independent qualification; no unmeasured
    # predicted candidate can be selected for execution.
    data={'schema':1,'descriptors':ds,'training_rate':rate,'max_nodes':search['max_nodes'],
          'baseline':root,'one_step':single,'selected':selected,'trials':trials,
          'attempts':search['attempts'],'candidate_count':len(search['nodes']),
          'rejected':search['rejected'],'truncated':search['truncated'],'policy':policy,
          'model_sha256':model['sha256'],'context':ctx,'budget':budget,
          'measured_candidates':len(trials),'unmeasured_candidates':len(ranked)-len(trials),
          'ranking':[{'graph':r['node']['row']['graph_sha256'],'prediction':r['predicted_ns_per_frame'],
                      'score':r['score']} for r in ranked],
          'release_qualified':False}
    return {'plan':data,'sha256':_hash(data)}

def evaluate_ranking(learned,static,exhaustive):
    """Retrospective held-out audit after both plans have been frozen.
    Exhaustive measurement is evaluation overhead, not search savings."""
    l,s,e=(x['plan'] for x in (learned,static,exhaustive))
    for x in (learned,static,exhaustive):
        if x['sha256']!=_hash(x['plan']):raise ValueError('Plan changed')
    if l['policy']!='learned' or s['policy']!='static' or l['budget']!=s['budget'] or l['context']!=s['context']:
        raise ValueError('Unequal policy comparison')
    if any(_hash(p['descriptors'])!=_hash(e['descriptors']) or p['training_rate']!=e['training_rate'] for p in (l,s)):
        raise ValueError('Different evaluation problems')
    ratios={e['baseline']['row']['graph_sha256']:1.}
    for t in e['trials']:
        ratios[t['node']['row']['graph_sha256']]=t['timing']['candidate_median']/t['timing']['baseline_median']
    if len(ratios)!=e['candidate_count']:raise ValueError('Incomplete exhaustive reference')
    best=min(ratios.values())
    lr=ratios[l['selected']['row']['graph_sha256']]
    sr=ratios[s['selected']['row']['graph_sha256']]
    return {'learned_regret':lr/best-1.,'static_regret':sr/best-1.,
            'learned_measured':l['measured_candidates'],'static_measured':s['measured_candidates'],
            'exhaustive_measured':len(e['trials']),'oracle_ratio':best,
            'learned_oracle_ratio':lr,'static_oracle_ratio':sr,
            'release_qualified':False}
