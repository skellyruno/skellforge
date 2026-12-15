"""Bounded recursive exact transformation search, research only.

Enumerate adjacent rational fusions/cancellations with exact proof lineage.
Compare with all one-step candidates including V44 whole-chain fusion.
Do not change product identities or permit nonzero initial state migration.
"""
from __future__ import annotations
from fractions import Fraction
from collections import deque
import math
import platform
from .factory_capability_synthesis import load_capability
from .factory_rational_transform import (_rational,_mul,_bound,_record,_row,_graph,
                                         _reference,enumerate_forms)
from .factory_transformations import _pair_measure
from .factory_generalization import _hash,_fixtures
from .factory_discovery_memory import input_digest,target_digest
from .factory_engineering import qualify

def _transfer(ds):
    n,d=(Fraction(1),),(Fraction(1),)
    for v in ds:
        p,q=_rational(load_capability(v))
        n,d=_mul(n,p),_mul(d,q)
    return n,d

def _node(ds,steps,original):
    caps=[load_capability(d) for d in ds];_bound(caps)
    n,d=_transfer(ds);a,b=original
    if _mul(n,b)!=_mul(a,d):raise ValueError('Global transfer identity failed')
    row=_row(caps,'sequence')
    return {'descriptors':list(ds),'steps':steps,'row':row,
            'global_proof':{'arithmetic':'exact rational; ideal causal zero state',
                            'numerator':_record(n),'denominator':_record(d),
                            'cross_product_equal':True}}

def explore(descriptors,*,max_nodes=48):
    """Deterministic bounded breadth-first search with graph deduplication.
    Every edge replaces a contiguous subchain with an exact certified form.
    Whole-chain alternatives are evaluated as one-step comparators.
    """
    ds=list(descriptors)
    if not 2<=len(ds)<=4 or type(max_nodes)!=int or not 2<=max_nodes<=64:
        raise ValueError('Invalid sequence budget')
    orig=_transfer(ds)
    root=_node(ds,[],orig);nodes=[root];seen={root['row']['graph_sha256']}
    queue=deque([root]);attempts=0;rejected=[];truncated=False
    while queue:
        parent=queue.popleft();chain=parent['descriptors']
        spans=[(i,i+2) for i in range(len(chain)-1)]
        if len(chain)>2:spans.append((0,len(chain)))
        for lo,hi in spans:
            if len(nodes)>=max_nodes:
                truncated=True;break
            attempts+=1
            try:rows,failures=enumerate_forms(chain[lo:hi])
            except ValueError as exc:
                rejected.append({'parent':parent['row']['graph_sha256'],'span':[lo,hi],'reason':str(exc)})
                continue
            for fail in failures:
                rejected.append({'parent':parent['row']['graph_sha256'],'span':[lo,hi],**fail})
            for row in rows[1:]:
                if len(nodes)>=max_nodes:
                    truncated=True;break
                ds2=chain[:lo]+[row['descriptor']]+chain[hi:]
                step={'span':[lo,hi],'rule':row['kind'],'before':parent['row']['graph_sha256'],
                      'local_proof':row['proof']}
                try:node=_node(ds2,parent['steps']+[step],orig)
                except ValueError as exc:
                    rejected.append({'parent':parent['row']['graph_sha256'],'span':[lo,hi],'reason':str(exc)})
                    continue
                sha=node['row']['graph_sha256']
                if sha in seen:continue
                step['after']=sha
                seen.add(sha);nodes.append(node);queue.append(node)
        if truncated:break
    return {'nodes':nodes,'attempts':attempts,'rejected':rejected,'truncated':truncated,'max_nodes':max_nodes}

def discover(descriptors,benchmark,*,training_rate=48000,max_nodes=48):
    if not math.isfinite(training_rate) or not 8000<=training_rate<=192000:raise ValueError('Invalid rate')
    ds=list(descriptors);search=explore(ds,max_nodes=max_nodes)
    root=search['nodes'][0];base=_graph(root['row'])
    trials=[]
    for node in search['nodes'][1:]:
        timing=_pair_measure(benchmark,base['capsule'],_graph(node['row'])['capsule'],training_rate)
        trials.append({'node':node,'timing':timing})
    def rank(t):
        return (t['timing']['candidate_median']/t['timing']['baseline_median'],
                t['node']['row']['registers'],len(t['node']['steps']),t['node']['row']['graph_sha256'])
    # Include original in each competition if no timing benefit observed.
    eligible=[t for t in trials if rank(t)[0]<1.]
    one=[t for t in eligible if len(t['node']['steps'])==1]
    single=min(one,key=rank)['node'] if one else root
    selected=min(eligible,key=rank)['node'] if eligible else root
    data={'schema':1,'descriptors':ds,'training_rate':training_rate,'max_nodes':max_nodes,
          'baseline':root,'one_step':single,'selected':selected,'trials':trials,
          'attempts':search['attempts'],'candidate_count':len(search['nodes']),
          'rejected':search['rejected'],'truncated':search['truncated'],
          'platform':platform.platform(),'machine':platform.machine(),'release_qualified':False}
    return {'plan':data,'sha256':_hash(data)}

def qualify_sequence(render,benchmark,frozen,holdout,*,ledger,prior_inputs=()):
    p=frozen['plan']
    if frozen['sha256']!=_hash(p) or p['schema']!=1:raise ValueError('Sequence plan integrity failure')
    search=explore(p['descriptors'],max_nodes=p['max_nodes'])
    allowed={_hash(n) for n in search['nodes']}
    if any(_hash(p[k]) not in allowed for k in ('baseline','one_step','selected')):
        raise ValueError('Invalid sequence or proof')
    if _hash(p['baseline'])!=_hash(search['nodes'][0]) or len(p['one_step']['steps'])>1:
        raise ValueError('Invalid comparator')
    held,_=_fixtures(holdout,prior_inputs)
    rates=sorted({r for r,_,_ in held})
    if len(rates)<2 or p['training_rate'] in rates:raise ValueError('Require fresh rates')
    if ledger is None:raise ValueError('Holdout ledger required')
    hashes=[input_digest(x) for _,x,_ in held];ledger.consume(hashes,frozen['sha256'])
    caps=[load_capability(d) for d in p['descriptors']]
    graphs={k:_graph(p[k]['row']) for k in ('baseline','one_step','selected')}
    errors={k:0. for k in graphs};differences={k:0. for k in graphs};cases=0
    for rate,x,_ in held:
        for signal in (x,[1.]+[0.]*8191,[-1.]*8192,[(-1.)**i for i in range(8192)]):
            expected=_reference(caps,signal)
            for block in (17,256):
                outputs={k:render(g['capsule'],rate,signal,block) for k,g in graphs.items()}
                for k,v in outputs.items():
                    if len(v)!=len(signal) or any(not math.isfinite(z) for z in v):raise ValueError('Invalid native output')
                    errors[k]=max(errors[k],max(abs(a-b) for a,b in zip(v,expected)))
                    differences[k]=max(differences[k],max(abs(a-b) for a,b in zip(v,outputs['baseline'])))
                cases+=1
    safe={k:errors[k]<=1e-10 and differences[k]<=1e-10 and
          all(qualify(render,g['capsule'],r) for r in rates) for k,g in graphs.items()}
    if not safe['baseline']:raise ValueError('Original failed qualification')
    # Compare both frozen challengers independently. A multi-step claim
    # requires improvement over the strongest frozen single-step comparator.
    timing={k:[_pair_measure(benchmark,graphs['baseline']['capsule'],graphs[k]['capsule'],r)
               for r in rates] for k in ('one_step','selected')}
    better=lambda rows:all(t['candidate_median']<=.95*t['baseline_median'] for t in rows)
    one_ok=safe['one_step'] and graphs['one_step']['sha256']!=graphs['baseline']['sha256'] and better(timing['one_step'])
    selected_ok=safe['selected'] and graphs['selected']['sha256']!=graphs['baseline']['sha256'] and better(timing['selected'])
    compare=[_pair_measure(benchmark,graphs['one_step']['capsule'],graphs['selected']['capsule'],r) for r in rates]
    multi_win=(selected_ok and len(p['selected']['steps'])>1 and safe['one_step'] and better(compare))
    chosen='selected' if multi_win else 'one_step' if one_ok else 'baseline'
    # A one-step selected candidate may be identical to the one-step comparator.
    return {'schema':1,'kind':'transformation-sequence-qualification','plan_sha256':frozen['sha256'],
            'accepted':p[chosen],'selected_equivalent':safe['selected'],'one_step_equivalent':safe['one_step'],
            'promoted':chosen!='baseline','multi_step_win':multi_win,'semantic_cases':cases,
            'reference_errors':errors,'native_differences':differences,'timing':timing,
            'selected_vs_one_step':compare,'holdout_inputs':hashes,'holdout_fixtures':[target_digest(*r) for r in held],
            'release_qualified':False,'listening_verified':False}
