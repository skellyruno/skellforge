"""Failure-driven extension of a frozen black-box search.

Fit competing explanations of training target error: memoryless polynomial,
or delayed waveform history. A hypothesis is not proof of causation. The
existing native delay operator is exposed to the search only when the
training evidence supports it. No modification of compiler or runtime.
"""
from __future__ import annotations
from dataclasses import asdict
import math
from .factory_generalization import _fixtures,_score,_graph,_hash,grammar,MAX_ERROR
from .factory_unified_dsp import Stage,compile_graph
from .factory_engineering import qualify
from .factory_discovery_memory import input_digest,target_digest

def _fit(columns,y):
    """Small least-squares normal system with pivoting.
    Reject rank-deficient/unstable candidates rather than inventing values.
    """
    n=len(columns)
    matrix=[[math.fsum(a*b for a,b in zip(x,z)) for z in columns]+
            [math.fsum(a*b for a,b in zip(x,y))] for x in columns]
    scale=max(matrix[i][i] for i in range(n))
    if scale<=1e-20:return None
    for i in range(n):
        k=max(range(i,n),key=lambda j:abs(matrix[j][i]))
        matrix[i],matrix[k]=matrix[k],matrix[i]
        pivot=matrix[i][i]
        if abs(pivot)<1e-10*scale:return None
        matrix[i]=[a/pivot for a in matrix[i]]
        for j in range(n):
            if j!=i:
                fac=matrix[j][i];matrix[j]=[a-fac*b for a,b in zip(matrix[j],matrix[i])]
    co=[row[-1] for row in matrix]
    if any(not math.isfinite(v) or abs(v)>16 for v in co):return None
    error=math.fsum((sum(c*x[i] for c,x in zip(co,columns))-v)**2 for i,v in enumerate(y))
    return error,co

def _tap(x,i,lag):
    k=int(lag);f=lag-k;j=i-k
    return (1-f)*(x[j] if j>=0 else 0.)+f*(x[j-1] if j>=1 else 0.)

def _identify_delay(rate,x,y):
    """Bounded coarse integer search followed by local fractional refinement.
    First fit direct plus delayed input jointly to avoid confusing direct
    feedthrough with a correlated delay. No target source or labels accepted.
    """
    n=min(len(x),8192)
    stride=8
    indices=range(0,n,stride)
    xx=[x[i] for i in indices];yy=[y[i] for i in indices]
    limit=min(int(rate*.025),n//3)
    if limit<4:return [],0
    coarse=[];attempts=0
    for k in range(1,limit+1):
        attempts+=1
        fit=_fit([xx,[_tap(x,i,k) for i in indices]],yy)
        if fit is not None:coarse.append((fit[0],k))
    # Separate local maxima by at least one coarse interval.
    peaks=[]
    for _,k in sorted(coarse):
        if all(abs(k-j)>8 for j in peaks):peaks.append(k)
        if len(peaks)==3:break
    best=[]
    # Full-rate fractional refinement; at most 3*65 candidates.
    for k in peaks:
        rows=[]
        for t in range(max(8,8*k-32),min(8*limit,8*k+32)+1):
            lag=t/8;attempts+=1
            fit=_fit([x[:n],[_tap(x,i,lag) for i in range(n)]],y[:n])
            if fit is not None:rows.append((fit[0],lag,fit[1]))
        if rows:
            first=min(rows,key=lambda r:(r[0],r[1]))
            # Resolve fractional delay more accurately before transferring
            # seconds to a higher-rate holdout. Grid remains target-agnostic.
            center=round(first[1]*1000)
            for t in range(max(1000,center-125),min(1000*limit,center+125)+1,5):
                lag=t/1000;attempts+=1
                fit=_fit([x[:n],[_tap(x,i,lag) for i in range(n)]],y[:n])
                if fit is not None:rows.append((fit[0],lag,fit[1]))
            best.append(min(rows,key=lambda r:(r[0],r[1])))
    return sorted(best,key=lambda r:(r[0],r[1])),attempts

def _row(stages,family,render,benchmark,train,cap):
    g=compile_graph(stages)
    costs=[float(benchmark(g['capsule'],rate)) for rate in sorted({r for r,_,_ in train})]
    if any(not math.isfinite(c) or c<0 for c in costs):raise ValueError('Invalid measured cost')
    errors=_score(render,g,train)
    return {'stages':[asdict(s) for s in g['stages']],'sha256':g['sha256'],'family':family,
            'training_errors':errors,'error':max(errors),'ns_per_frame':max(costs),
            'within_cost':max(costs)<=cap}

def diagnose(render,benchmark,failed_plan,failed_assessment,training,*,max_ns_per_frame=100000.):
    """Consume a failed V38 experiment and fresh development audio only.

    Strong comparator is selected on new development audio from the old
    accepted graph and fitted memoryless alternatives. Delayed candidates
    are evaluated only if the analytical fit suggests missing waveform
    history; all compared native candidates and offline attempts are logged.
    """
    p=failed_plan['plan'];a=failed_assessment
    if (failed_plan['sha256']!=_hash(p) or p['grammar_sha256']!=_hash(grammar())
        or a['plan_sha256']!=failed_plan['sha256'] or a['grammar_sha256']!=p['grammar_sha256']
        or a['solved'] is not False or a['release_qualified'] is not False
        or not a['accepted_errors'] or max(a['accepted_errors'])<=MAX_ERROR):
        raise ValueError('Expected an unsolved frozen V38 experiment')
    old=_graph({'stages':a['accepted_stages'],'sha256':a['accepted_sha256']})
    if old['sha256'] not in (p['baseline']['sha256'],p['selected']['sha256']):raise ValueError('Unknown prior graph')
    if not math.isfinite(max_ns_per_frame) or max_ns_per_frame<=0:raise ValueError('Invalid cost cap')
    train,seen=_fixtures(training,p['training_inputs']+a['holdout_inputs'])
    rate,x,y=train[0]
    rows=[_row(old['stages'],'prior-grammar',render,benchmark,train,max_ns_per_frame)]
    if not rows[0]['within_cost']:raise ValueError('Prior graph exceeds cost cap')
    memoryless=[]
    for degree in (1,2,3,4):
        fit=_fit([[v**k for v in x] for k in range(1,degree+1)],y)
        if fit is None:continue
        error,co=fit
        source='out='+ '+'.join(f'({v:.16g})*('+ '*'.join(['x']*k)+')' for k,v in enumerate(co,1))
        memoryless.append(error)
        rows.append(_row([Stage('repair','signal',source)],'memoryless-polynomial',render,benchmark,train,max_ns_per_frame))
    delay_fits,attempts=_identify_delay(rate,x,y)
    signal_energy=math.fsum(v*v for v in y)
    supported=bool(memoryless and delay_fits and delay_fits[0][0]<.80*min(memoryless)
                   and min(memoryless)>1e-8*max(signal_energy,1e-30)
                   and abs(delay_fits[0][2][1])>.01)
    # Only expose the existing delayed waveform primitive if it explains
    # materially more training residual than the fitted memoryless family.
    if supported:
        for error,lag,co in delay_fits:
            seconds=lag/rate
            source=f'out=({co[0]:.16g})*x+({co[1]:.16g})*delay(x,{seconds:.16g})'
            row=_row([Stage('repair','signal',source)],'delayed-waveform',render,benchmark,train,max_ns_per_frame)
            row['delay_seconds']=seconds;row['fitted_coefficients']=co;rows.append(row)
    rank=lambda r:(r['error'],r['family']!='prior-grammar',r['sha256'])
    baseline=min((r for r in rows if r['within_cost'] and r['family']!='delayed-waveform'),key=rank)
    selected=min((r for r in rows if r['within_cost']),key=rank)
    report={'schema':1,'parent_plan':failed_plan['sha256'],'parent_assessment':_hash(a),
            'source_grammar_sha256':p['grammar_sha256'],'training_inputs':sorted(seen),
            'training_fixtures':[target_digest(*v) for v in train],
            'hypothesis':'missing-delayed-waveform' if supported else 'delay-not-supported-by-fit',
            'memoryless_fit_sse':min(memoryless) if memoryless else None,
            'delay_fit_sse':delay_fits[0][0] if delay_fits else None,'offline_delay_attempts':attempts,
            'max_ns_per_frame':max_ns_per_frame,'prior':rows[0],'baseline':baseline,'selected':selected,
            'native_candidates':len(rows),'trials':rows}
    return {'plan':report,'sha256':_hash(report)}

def qualify_extension(render,benchmark,frozen,holdout,*,ledger):
    """Fresh independent qualification; no selection or tuning on holdout."""
    p=frozen['plan']
    if frozen['sha256']!=_hash(p) or p['schema']!=1 or p['source_grammar_sha256']!=_hash(grammar()):
        raise ValueError('Repair plan changed after freeze')
    if ledger is None:raise ValueError('Holdout ledger required')
    held,_=_fixtures(holdout,p['training_inputs'])
    hashes=[input_digest(x) for _,x,_ in held];ledger.consume(hashes,frozen['sha256'])
    graphs=[_graph(p[k]) for k in ('prior','baseline','selected')]
    prior,baseline,selected=graphs
    old,base,new=(_score(render,g,held) for g in graphs)
    rates=sorted({r for r,_,_ in held})
    costs=[float(benchmark(selected['capsule'],r)) for r in rates]
    safe=(all(math.isfinite(c) and 0<=c<=p['max_ns_per_frame'] for c in costs)
          and all(qualify(render,selected['capsule'],r) for r in rates))
    promoted=(safe and selected['sha256']!=baseline['sha256'] and max(new)<.95*max(base)
              and max(new)<.95*max(old) and all(v<=min(a,b)+1e-9 for a,b,v in zip(old,base,new)))
    # A failed extension cannot silently replace the previous accepted graph.
    accepted=selected if promoted else prior
    errors=new if promoted else old
    if not promoted and not all(qualify(render,prior['capsule'],r) for r in rates):
        raise ValueError('Prior graph failed fresh adversarial qualification')
    return {'schema':1,'plan_sha256':frozen['sha256'],'parent_assessment':p['parent_assessment'],
            'hypothesis':p['hypothesis'],'promoted':promoted,'prior_errors':old,
            'memoryless_comparator_errors':base,'challenger_errors':new,'accepted_errors':errors,
            'solved':max(errors)<=MAX_ERROR,'accepted_sha256':accepted['sha256'],
            'accepted_stages':[asdict(s) for s in accepted['stages']],'challenger_costs_ns_per_frame':costs,
            'holdout_inputs':hashes,'holdout_fixtures':[target_digest(*v) for v in held],
            'adversarial_pass':safe,'listening_verified':False,'release_qualified':False}
