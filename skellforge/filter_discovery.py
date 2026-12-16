"""Bounded FIR synthesis, exact rational certificates, native reference code.
Authored fixed-coefficient f64 filters only; never executes imported source.
"""
from fractions import Fraction as F
import math, hashlib, json, re
MAX_TAPS=257
U=F(1,2**53); ETA=F(1,2**1075)

def number(v):
    if type(v) not in (int,float): raise ValueError('Expected finite number')
    try: f=float(v)
    except (OverflowError,ValueError): raise ValueError('Expected finite number') from None
    if not math.isfinite(f): raise ValueError('Expected finite number')
    return F.from_float(f)

def digest(v): return hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def rational(q): return f'{q.numerator}/{q.denominator}'
def up(q):
    f=float(q)
    if not math.isfinite(f): raise ValueError('Unrepresentable bound')
    return math.nextafter(f,math.inf) if F.from_float(f)<q else f

def contract(taps,amplitude=1.,budget=1e-10):
    if not isinstance(taps,list) or not 1<=len(taps)<=MAX_TAPS: raise ValueError('Tap count must be 1..257')
    q=list(map(number,taps)); a=number(amplitude); b=number(budget)
    if not 0<a<=2**32 or not 0<=b<=2**32 or any(abs(x)>2**32 for x in q): raise ValueError('Outside bounded synthesis domain')
    return {'schema':'skell.fir/1','taps':list(map(float,q)),'amplitude':float(a),'budget':float(b),'history_order':'oldest-first','arithmetic':'binary64 RN-even gradual underflow; no FMA; finite samples','equivalence':'absolute output error vs exact real FIR'}

def _check(c):
    if not isinstance(c,dict) or set(c)!=set(contract([0.])) or c!=contract(c['taps'],c['amplitude'],c['budget']): raise ValueError('Invalid FIR contract')
    return list(map(number,c['taps'])),number(c['amplitude']),number(c['budget'])

def candidates(c):
    q,_,_=_check(c)
    def make(name,vals,group):
        parts={}
        for i,v in enumerate(vals):
            if v or name=='direct': parts.setdefault(v if group else (v,i),[]).append(i)
        return {'name':name,'groups':[{'coefficient':float(k if group else k[0]),'lags':ids} for k,ids in parts.items()]}
    yield make('direct',q,False)
    yield make('sparse',q,False)
    yield make('grouped',q,True)
    for bits in (24,20,16,12):
        d=2**bits; vals=[F(round(v*d),d) for v in q]
        yield make(f'dyadic-{bits}',vals,True)

def certify(c,p):
    """Reconstruct impulse response rather than replay optimizer. B bounds all exact
    partial sums/products. Every local rounding error <= 2B*u+ETA if E<B;
    propagate through at most one multiply (gain <= max(1,max|tap|)). The sum
    E bounds all intermediate errors by induction. Conservative, includes subnormals.
    """
    q,a,budget=_check(c); n=len(q)
    if not isinstance(p,dict) or set(p)!={'name','groups'} or not isinstance(p['name'],str) or len(p['name'])>80 or not isinstance(p['groups'],list) or len(p['groups'])>n: raise ValueError('Invalid plan')
    reconstructed=[F(0)]*n; seen=set(); adds=0; coeff=[]
    for g in p['groups']:
        if not isinstance(g,dict) or set(g)!={'coefficient','lags'} or not isinstance(g['lags'],list) or not g['lags']: raise ValueError('Invalid group')
        v=number(g['coefficient']); coeff.append(abs(v)); ids=g['lags']; adds+=len(ids)-1
        for lag in ids:
            if type(lag)!=int or not 0<=lag<n or lag in seen: raise ValueError('Duplicate or invalid lag')
            seen.add(lag); reconstructed[lag]=v
    mul=len(coeff); adds+=max(0,mul-1); ops=mul+adds
    gain=max([F(1)]+coeff); B=max(F(1),n*a,a*sum(map(abs,reconstructed)))
    E=ops*(2*B*U+ETA)*gain
    if E>=B or 2*B>=F.from_float(float.fromhex('0x1.fffffffffffffp+1023')): raise ValueError('No finite rounding certificate')
    residual=a*sum(abs(x-y) for x,y in zip(q,reconstructed)); total=residual+E
    return {'schema':'skell.fir.certificate/1','contract_sha256':digest(c),'plan_sha256':digest(p),'exact_transfer':residual==0,'coefficient_error_bound':up(residual),'rounding_error_bound':up(E),'absolute_error_bound':up(total),'exact_bound_rational':rational(total),'multiplications':mul,'additions':adds,'history_samples':n-1,'accepted':total<=budget}

def verify(c,p,cert):
    actual=certify(c,p)
    if actual!=cert or not actual['accepted']: raise ValueError('Certificate mismatch or error budget exceeded')
    return actual

def discover(c):
    rows=[{'plan':p,'certificate':certify(c,p)} for p in candidates(c)]
    eligible=[r for r in rows if r['certificate']['accepted']]
    if not eligible: raise ValueError('No candidate meets requested error budget')
    best=min(eligible,key=lambda r:(r['certificate']['multiplications'],r['certificate']['additions'],r['certificate']['absolute_error_bound']))
    return {'schema':'skell.fir.discovery/1','contract':c,'candidates':rows,'selected':best,'ranking':'multiplications then additions then error; benchmark required'}

def linear_contraction(matrix,drive,bounds):
    """Exact real affine map |x'| <= |A| |x| + drive, weighted infinity norm.
    drive is nonnegative absolute input contribution; no rounded runtime guarantee.
    """
    if not isinstance(matrix,list) or not 1<=len(matrix)<=16: raise ValueError('Invalid matrix size')
    n=len(matrix)
    if any(not isinstance(r,list) or len(r)!=n for r in matrix) or len(drive)!=n or len(bounds)!=n: raise ValueError('Shape mismatch')
    A=[[abs(number(v)) for v in r] for r in matrix]; d=list(map(number,drive)); w=list(map(number,bounds))
    if min(w)<=0 or min(d)<0: raise ValueError('Invalid state domain')
    sums=[sum(a*b for a,b in zip(row,w)) for row in A]; k=max(v/b for v,b in zip(sums,w)); nxt=[v+b for v,b in zip(sums,d)]
    return {'schema':'skell.affine.real/1','weighted_contraction':rational(k),'strict_contraction':k<1,'invariant':all(v<=b for v,b in zip(nxt,w)),'next_abs_bounds':[up(v) for v in nxt],'scope':'exact-real affine state map; no binary64 or arbitrary feedback claim'}

def native(c,p,cert,name='fir',avx2=False):
    verify(c,p,cert)
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',name): raise ValueError('Invalid native symbol')
    n=len(c['taps']); lines=['#include <cstddef>','#include <chrono>']
    if avx2: lines+=['#include <immintrin.h>']
    lines+=['// Caller-owned window: N-1 history samples oldest-first, then block input.', '// Output must not alias window. Caller enforces finite samples/domain and RN-even, gradual underflow.',f'extern "C" void {name}(const double* w, double* y, std::size_t count) noexcept {{','  std::size_t i=0;']
    def expr(vec):
        body=[]; vs=[]
        for j,g in enumerate(p['groups']):
            off=[n-1-l for l in g['lags']]; val=float(g['coefficient']).hex(); var=f'g{j}'; vs.append(var)
            load=lambda k:f'_mm256_loadu_pd(w+i+{k})' if vec else f'w[i+{k}]'
            body.append(f'    {"__m256d" if vec else "double"} {var} = {load(off[0])};')
            for k in off[1:]: body.append(f'    {var} = '+(f'_mm256_add_pd({var}, {load(k)})' if vec else f'{var} + {load(k)}')+';')
            body.append(f'    {var} = '+(f'_mm256_mul_pd({var}, _mm256_set1_pd({val}))' if vec else f'{var} * {val}')+';')
        z='_mm256_setzero_pd()' if vec else '0.0'; typ='__m256d' if vec else 'double'
        body.append(f'    {typ} acc = {vs[0] if vs else z};')
        for v in vs[1:]:body.append('    acc = '+(f'_mm256_add_pd(acc, {v})' if vec else f'acc + {v}')+';')
        body.append('    _mm256_storeu_pd(y+i, acc);' if vec else '    y[i] = acc;');return body
    if avx2:lines+=['  for (; count-i>=4; i+=4) {']+expr(True)+['  }']
    lines+=['  for (; i<count; ++i) {']+expr(False)+['  }','}',f'extern "C" double {name}_timed(const double* w, double* y, std::size_t count) noexcept {{', '  const auto begin=std::chrono::steady_clock::now();',f'  {name}(w,y,count);','  return std::chrono::duration<double,std::nano>(std::chrono::steady_clock::now()-begin).count();','}']
    return '\n'.join(lines)+'\n'

def shift_state(c,p,cert):
    """Compact exact state-space realization: x'=shift(x,u), y=D*u+C*x.
    The caller's history is unchanged in meaning across plans; do not transform DSP state.
    """
    verify(c,p,cert);n=len(c['taps']);t=[0.]*n
    for g in p['groups']:
        for lag in g['lags']:t[lag]=g['coefficient']
    return {'schema':'skell.fir.shift-state/1','state_order':'newest-first','state_size':n-1,'initial_state':[0.]*(n-1),'state_update':'x0=input; xi=previous x[i-1] simultaneously','output_direct':t[0],'output_state_coefficients':t[1:],'source_contract_sha256':digest(c),'plan_sha256':digest(p),'output_error_bound':cert['absolute_error_bound'],'note':'Exact-real realization; generated block ABI stores the same history oldest-first.'}

def native_state_wrapper(c,p,cert,name='fir',max_block=1024):
    """Bounded, no-allocation stateful block adapter. Caller owns disjoint buffers.
    Input/output may alias exactly. On invalid count returns false without mutation.
    Caller ensures pointers, finite domain, FP environment; no other aliasing permitted.
    """
    verify(c,p,cert)
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',name) or type(max_block)!=int or not 1<=max_block<=8192:raise ValueError('Invalid adapter')
    h=len(c['taps'])-1
    return f'''#include <cstddef>
#include <cstring>
extern "C" void {name}(const double*,double*,std::size_t) noexcept;
// history: {h} doubles (oldest first), scratch: {h+max_block} doubles.
extern "C" bool {name}_process(double* history,double* scratch,const double* input,double* output,std::size_t count) noexcept {{
    if (count > {max_block}) return false;
    if (!count) return true;
    if (!scratch || !input || !output{' || !history' if h else ''}) return false;
    {'std::memcpy(scratch,history,'+str(h)+'*sizeof(double));' if h else '(void)history;'}
    std::memcpy(scratch+{h},input,count*sizeof(double));
    {name}(scratch,output,count);
    {'std::memcpy(history,scratch+count,'+str(h)+'*sizeof(double));' if h else ''}
    return true;
}}
'''

def rune_source(c,p,cert):
    """Rune 2 recipe source for small explicit FIR expressions. Requires actual compiler
    checkout to qualify. Use no optimizer to preserve certificate operation ordering.
    """
    verify(c,p,cert);n=len(c['taps'])
    if n>8:raise ValueError('Rune pilot supports at most eight scalar lag inputs')
    lines=['skelly rune 2','skell recipe fir with '+', '.join(f'x{i} as number' for i in range(n))+' yields number']
    groups=[]
    for j,g in enumerate(p['groups']):
        v=f'g{j}';groups.append(v);ls=g['lags'];lines.append(f'    skell let {v}s = '+' + '.join(f'x{i}' for i in ls));lines.append(f'    skell let {v} = {v}s * {repr(float(g["coefficient"]))}')
    lines+=['    skell return '+(' + '.join(groups) if groups else '0.0'),'skell end','reveal fir','awaken'];return '\n'.join(lines)+'\n'
