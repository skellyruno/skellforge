"""Conservative offline timing model, machine/compiler-scoped, no automatic promotion."""
import math,platform,hashlib,json,statistics

def machine_key(compiler,flags):
    from pathlib import Path
    try:
        cpu=Path('/proc/cpuinfo').read_text().split('\n\n')[0];cpu='\n'.join(x for x in cpu.splitlines() if x.startswith(('model name','flags','vendor_id','cpu family','model\t','stepping')))
    except OSError:cpu=platform.processor()
    return hashlib.sha256(json.dumps([platform.machine(),cpu,compiler,list(flags)]).encode()).hexdigest()

def features(cert,block):
    if type(block)!=int or block<=0:raise ValueError('Invalid block')
    return [1.,float(block),float(block*cert['multiplications']),float(block*cert['additions']),float(block*cert['state_count'])]

def _train(rows,mask=(0,1,2,3,4)):
    # Tiny five-variable NNLS ridge model: deterministic, dependency-free.
    if not 1<=len(rows)<=100000:raise ValueError('Calibration size budget')
    X=[features(r['certificate'],r['block']) for r in rows];y=[float(r['median_ns']) for r in rows]
    if any(not math.isfinite(t) or t<=0 for t in y) or any(not math.isfinite(v) or v<0 for row in X for v in row):raise ValueError('Invalid timing/features')
    scale=[max(1.,math.hypot(*(r[j] for r in X))) for j in range(5)]
    Z=[[v/scale[j] for j,v in enumerate(r)] for r in X]
    G=[[math.fsum(r[i]*r[j] for r in Z)+(1e-3 if i==j else 0.) for j in range(5)] for i in range(5)]
    rhs=[math.fsum(r[j]*t for r,t in zip(Z,y)) for j in range(5)];coef=[0.]*5
    for _ in range(400):
        for j in mask:coef[j]=max(0.,(rhs[j]-math.fsum(G[j][k]*coef[k] for k in range(5) if k!=j))/G[j][j])
    result=[v/s for v,s in zip(coef,scale)]
    if any(not math.isfinite(v) for v in result):raise ValueError('Invalid calibration result')
    return result

def fit(rows,key):
    if len(rows)<10:raise ValueError('Insufficient independent calibration')
    coef=_train(rows);rel=[abs(math.fsum(a*b for a,b in zip(coef,features(r['certificate'],r['block'])))-r['median_ns'])/r['median_ns'] for r in rows]
    return {'schema':'skell.adaptive.cost/1','machine_key':key,'coefficients':coef,'calibration_rows':len(rows),'training_relative_error_median':statistics.median(rel),'training_relative_error_max':max(rel),'scope':'timing hypothesis only; cannot certify deadline or select shipping DSP'}

def predict(profile,key,cert,block):
    if profile.get('schema')!='skell.adaptive.cost/1' or profile.get('machine_key')!=key:raise ValueError('Hardware/compiler mismatch; recalibrate')
    w=profile['coefficients'];x=features(cert,block)
    if len(w)!=len(x) or any(not math.isfinite(v) or v<0 for v in w):raise ValueError('Invalid model')
    return sum(a*b for a,b in zip(w,x))

def strategy_search(rows,key):
    """Leave-one-topology-out selection among fixed feature masks. No holdout use.
    Timing-model search, not mathematical optimizer evolution.
    """
    groups=sorted({r['certificate']['contract_sha256'] for r in rows})
    if len(groups)<3:raise ValueError('Need at least three independent training topologies')
    masks={'full':(0,1,2,3,4),'arithmetic':(0,1,2,3),'state':(0,1,4),'multiply':(0,1,2)}
    def train(data,mask):return _train(data,mask)
    def dot(coef,r):return math.fsum(a*b for a,b in zip(coef,features(r['certificate'],r['block'])))
    candidates=[]
    for name,mask in masks.items():
        errors=[];regrets=[]
        for g in groups:
            tr=[r for r in rows if r['certificate']['contract_sha256']!=g];va=[r for r in rows if r['certificate']['contract_sha256']==g];coef=train(tr,mask)
            for r in va:errors.append(abs(dot(coef,r)-r['median_ns'])/r['median_ns'])
            for block in sorted({r['block'] for r in va}):
                block_rows=[r for r in va if r['block']==block];chosen=min(block_rows,key=lambda r:dot(coef,r));regrets.append(chosen['median_ns']/min(r['median_ns'] for r in block_rows))
        candidates.append({'strategy':name,'median_relative_error':statistics.median(errors),'max_selection_regret':max(regrets),'median_selection_regret':statistics.median(regrets)})
    best=min(candidates,key=lambda r:(r['max_selection_regret'],r['median_relative_error']));profile={'schema':'skell.adaptive.cost/1','machine_key':key,'coefficients':train(rows,masks[best['strategy']]),'calibration_rows':len(rows),'selected_strategy':best['strategy']};return {'profile':profile,'candidate_evidence':candidates,'calibration_topologies':len(groups),'scope':'training-only feature strategy selection; performance hypothesis, not autonomous mathematical discovery'}
