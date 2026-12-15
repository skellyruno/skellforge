"""Qualified state-representation transformations for abstract operators.

Search a bounded rewrite grammar: store identity or activation-transformed
history. A delayed pure pointwise function can commute with a unit delay when
its value at zero is zero. This is a proof in ideal arithmetic; native behavior
is checked separately. No default compiler behavior or existing IDs change.
"""
from __future__ import annotations
import math
import platform
import statistics
from .factory_abstraction import reload_operator,forward
from .factory_generalization import _hash,_fixtures
from .factory_discovery_memory import input_digest,target_digest
from .factory_unified_dsp import Stage,compile_graph
from .factory_signal_ir import compile_signal,HEADER,RECORD,OPS
from .factory_engineering import qualify

def _source(op,representation):
    op=op.normalized();op.certificate()
    if representation=='raw-history':return op.source()
    if representation not in ('activated-input-history','activated-feedback-history'):
        raise ValueError('Unknown state representation')
    xi=representation=='activated-input-history'
    if (xi and (op.basis!='tanh-input' or len(op.b)<2)) or (
        not xi and (op.basis!='tanh-feedback' or len(op.a)<2)):
        raise ValueError('No repeated pointwise operation to move')
    nx=len(op.b)-1
    xs=['t1' if xi else 'x']+['s'+str(i) for i in range(nx)]
    ys=['s'+str(nx+i) for i in range(len(op.a))]
    terms=[f'({v:.17g})*{s}' for v,s in zip(op.b,xs)]
    terms.extend(f'({v:.17g})*{s}' for v,s in zip(op.a,ys))
    updates=[]
    if nx:
        updates.append('s0='+('t1' if xi else 'x'))
        updates.extend(f's{i}=s{i-1}' for i in range(1,nx))
    if op.a:
        updates.append(f's{nx}='+('t0' if xi else 'tanh(t0)'))
        updates.extend(f's{nx+i}=s{nx+i-1}' for i in range(1,len(op.a)))
    prefix=['t1=tanh(x)'] if xi else []
    return '; '.join(prefix+['t0='+'+'.join(terms),'out=t0']+updates)

def _row(op,representation):
    source=_source(op,representation)
    ir=compile_signal(source)
    records=[RECORD.unpack_from(ir,HEADER.size+i*RECORD.size) for i in range(ir[8])]
    g=compile_graph([Stage('transform','signal',source)])
    return {'representation':representation,'source':source,'graph_sha256':g['sha256'],
            'registers':ir[8],'tanh_instructions':sum(r[0]==OPS.index('tanh') for r in records),
            'state_slots':op.certificate() and len(op.normalized().b)-1+len(op.normalized().a),
            'proof':{'rule':'zero-reset pointwise activation commutes with unit delay',
                     'activation':'tanh','activation_at_zero':0.,
                     'arithmetic':'ideal real','unit_input_bound':op.certificate()['unit_input_bound']}
                     if representation!='raw-history' else None}

def candidates(descriptor):
    op=reload_operator(descriptor).normalized()
    rows=[_row(op,'raw-history')]
    if op.basis=='tanh-input' and len(op.b)>1:
        rows.append(_row(op,'activated-input-history'))
    if op.basis=='tanh-feedback' and len(op.a)>1:
        rows.append(_row(op,'activated-feedback-history'))
    return rows

def _graph(row):
    g=compile_graph([Stage('transform','signal',row['source'])])
    if g['sha256']!=row['graph_sha256']:raise ValueError('Transformation graph mismatch')
    return g

def _pair_measure(benchmark,a,b,rate):
    """Interleaved repetitions, retain all measurements; caller benchmarks
    prepared native processing. Not a hardware portability guarantee."""
    left=[];right=[]
    for i in range(5):
        if i%2:
            r=float(benchmark(b,rate));l=float(benchmark(a,rate))
        else:
            l=float(benchmark(a,rate));r=float(benchmark(b,rate))
        if any(not math.isfinite(v) or v<=0 for v in (l,r)):raise ValueError('Invalid timing')
        left.append(l);right.append(r)
    return {'rate':rate,'baseline_ns_per_frame':left,'candidate_ns_per_frame':right,
            'baseline_median':statistics.median(left),'candidate_median':statistics.median(right)}

def discover(descriptor,benchmark,*,training_rate=48000):
    """Freeze candidate selection before qualification. Search is structural,
    not invention of unrestricted rewrite rules."""
    if not math.isfinite(training_rate) or not 8000<=training_rate<=192000:raise ValueError('Invalid rate')
    rows=candidates(descriptor);base=rows[0];g=_graph(base)
    trials=[]
    for row in rows[1:]:
        cost=_pair_measure(benchmark,g['capsule'],_graph(row)['capsule'],training_rate)
        trials.append({'candidate':row,'training_cost':cost})
    # Require a strict static operation reduction, then choose the fastest
    # eligible measured representation. Holdout timing is not consulted.
    viable=[r for r in trials if r['candidate']['tanh_instructions']<base['tanh_instructions']]
    winner=min(viable,key=lambda r:(r['training_cost']['candidate_median']/r['training_cost']['baseline_median'],
                                   r['candidate']['registers'],r['candidate']['graph_sha256'])) if viable else None
    data={'schema':1,'descriptor':descriptor,'baseline':base,'selected':winner['candidate'] if winner else base,
          'training_rate':training_rate,'trials':trials,'platform':platform.platform(),
          'machine':platform.machine(),'release_qualified':False}
    return {'plan':data,'sha256':_hash(data)}

def qualify_transformation(render,benchmark,frozen,holdout,*,ledger,prior_inputs=()):
    """Fresh paired samples and native equivalence including long state
    history, full-scale/DC and partition tests. No timing-based promotion
    unless each fresh rate has >=5% median improvement."""
    p=frozen['plan']
    if frozen['sha256']!=_hash(p) or p['schema']!=1:raise ValueError('Transformation plan changed')
    rows=candidates(p['descriptor'])
    if p['baseline']!=rows[0] or p['selected'] not in rows:raise ValueError('Unknown transformation')
    op=reload_operator(p['descriptor']).normalized()
    held,_=_fixtures(holdout,prior_inputs)
    rates=sorted({r for r,_,_ in held})
    if len(rates)<2 or p['training_rate'] in rates:raise ValueError('Require fresh timing rates')
    hashes=[input_digest(x) for _,x,_ in held]
    if ledger is None:raise ValueError('Holdout ledger required')
    ledger.consume(hashes,frozen['sha256'])
    a,b=(_graph(p[k]) for k in ('baseline','selected'))
    worst=0.;reference_error=0.;cases=0
    for rate,x,_ in held:
        for samples in (x,tuple([1.]+[0.]*8191),tuple([-1.]*8192),
                        tuple((-1.)**i for i in range(8192))):
            expected,_=forward(op,samples)
            for block in (17,256):
                left=render(a['capsule'],rate,samples,block)
                right=render(b['capsule'],rate,samples,block)
                if len(left)!=len(samples) or len(right)!=len(samples) or any(not math.isfinite(v) for v in left+right):
                    raise ValueError('Invalid equivalence render')
                worst=max(worst,max(abs(u-v) for u,v in zip(left,right)))
                reference_error=max(reference_error,max(abs(u-v) for u,v in zip(right,expected)))
                cases+=1
    adversarial=all(qualify(render,g['capsule'],rate) for g in (a,b) for rate in rates)
    timing=[_pair_measure(benchmark,a['capsule'],b['capsule'],r) for r in rates]
    equivalent=adversarial and worst<=1e-10 and reference_error<=1e-10
    faster=all(r['candidate_median']<=.95*r['baseline_median'] for r in timing)
    promoted=equivalent and faster and a['sha256']!=b['sha256']
    return {'schema':1,'kind':'state-representation-qualification','plan_sha256':frozen['sha256'],
            'equivalent':equivalent,'promoted':promoted,'semantic_cases':cases,
            'max_native_difference':worst,'max_reference_difference':reference_error,
            'adversarial_pass':adversarial,'timing':timing,'accepted':p['selected'] if promoted else p['baseline'],
            'baseline':p['baseline'],'challenger':p['selected'],'platform':platform.platform(),
            'machine':platform.machine(),'holdout_inputs':hashes,'holdout_fixtures':[target_digest(*r) for r in held],
            'release_qualified':False,'listening_verified':False}
