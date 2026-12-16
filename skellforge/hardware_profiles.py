"""Versioned, bounded offline persistence and conservative profile reuse.
No auto-promotion and no cross-hardware extrapolation."""
from .adaptive_cost import machine_key,predict
from .filter_discovery import digest
from pathlib import Path
import math,json,os,tempfile,re

SCHEMA='skell.hardware-profile/1'

def envelope(profile,training_digest):
    if not isinstance(profile,dict) or profile.get('schema')!='skell.adaptive.cost/1' or not re.fullmatch('[0-9a-f]{64}',str(profile.get('machine_key',''))) or not re.fullmatch('[0-9a-f]{64}',str(training_digest)):raise ValueError('Invalid model or calibration evidence')
    w=profile.get('coefficients');n=profile.get('calibration_rows')
    if not isinstance(w,list) or len(w)!=5 or any(type(x) not in (int,float) or not math.isfinite(x) or x<0 for x in w) or type(n)!=int or not 10<=n<=1000000:raise ValueError('Invalid calibrated model')
    p={'schema':SCHEMA,'profile':profile,'calibration_sha256':training_digest,'policy':'predict-only; benchmark before promotion'}
    return {**p,'integrity_sha256':digest(p)}

def validate(e,key):
    if not isinstance(e,dict) or e!=envelope(e['profile'],e['calibration_sha256']) or e['profile']['machine_key']!=key:raise ValueError('Profile invalid or hardware/compiler changed')
    return e['profile']

def save(directory,profile,training_digest):
    e=envelope(profile,training_digest);directory=Path(directory);directory.mkdir(parents=True,exist_ok=True);path=directory/(e['integrity_sha256']+'.json')
    raw=(json.dumps(e,sort_keys=True,indent=2,allow_nan=False)+'\n').encode();
    if len(raw)>65536:raise ValueError('Profile too large')
    # Atomic create-only link; never replace a prior profile.
    with tempfile.NamedTemporaryFile(dir=directory,delete=False) as f:
        temp=Path(f.name);f.write(raw);f.flush();os.fsync(f.fileno())
    try:
        try:os.link(temp,path)
        except FileExistsError:
            if path.is_symlink() or path.stat().st_size!=len(raw) or path.read_bytes()!=raw:raise ValueError('Existing profile integrity failure')
    finally:temp.unlink(missing_ok=True)
    return path

def load(path,key):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>65536:raise ValueError('Invalid profile file')
    with path.open('rb') as f:raw=f.read(65537)
    if len(raw)>65536:raise ValueError('Profile too large')
    e=json.loads(raw);profile=validate(e,key)
    if path.stem!=e['integrity_sha256']:raise ValueError('Profile filename mismatch')
    return profile

def shortlist(profile,key,rows,block,uncertainty=.25):
    if not math.isfinite(uncertainty) or not 0<=uncertainty<=1:raise ValueError('Invalid uncertainty')
    ranked=sorted([(predict(profile,key,r['certificate'],block),r['plan']['name']) for r in rows if r['certificate']['accepted']]);
    if not ranked:raise ValueError('No numerically accepted candidate')
    best=ranked[0][0];return {'ranked_ns':ranked,'shortlist':[name for cost,name in ranked if cost*(1-uncertainty)<=best*(1+uncertainty)],'requires_measurement':True,'scope':'heuristic uncertainty band, not a statistical prediction interval'}

def measured_gate(baseline,candidate,*,numerically_accepted,min_improvement=.05):
    """Offline eligibility only; strict measured median and p99 across all blocks.
    Timing reports contain batch averages, not individual callback deadlines.
    Caller must supply freshly qualified same-machine, same-workload reports.
    """
    if type(numerically_accepted)!=bool or not math.isfinite(min_improvement) or not 0<=min_improvement<1:raise ValueError('Invalid gate policy')
    def keyed(rows):
        if not isinstance(rows,list) or not rows:raise ValueError('Missing timing evidence')
        out={}
        for r in rows:
            k=r['block'];v=[r[x] for x in ('median_ns','p99_ns','max_ns')]
            if type(k)!=int or k<=0 or k in out or any(type(a) not in (int,float) or not math.isfinite(a) or a<=0 for a in v) or not v[0]<=v[1]<=v[2]:raise ValueError('Invalid timing evidence')
            out[k]=v
        return out
    a,b=keyed(baseline),keyed(candidate)
    if set(a)!=set(b):raise ValueError('Block workloads mismatch')
    failures=[]
    for block in sorted(a):
        if b[block][0]>a[block][0]*(1-min_improvement):failures.append([block,'median'])
        if b[block][1]>a[block][1]:failures.append([block,'p99'])
        if b[block][2]>a[block][2]:failures.append([block,'maximum'])
    return {'eligible_for_further_qualification':numerically_accepted and not failures,'retained_baseline':not numerically_accepted or bool(failures),'failures':failures,'scope':'offline batch timing only; no automatic shipping promotion or real-time guarantee'}
