"""Range-reduced rational synthesis with independent analytic binary64 bounds.
Fixed bounded real domains, round-to-nearest-even, gradual underflow, no FMA.
No imported code execution, no automatic promotion.
"""
from fractions import Fraction as F
import math,re
from .filter_discovery import U,ETA,number,digest,up

def contract(function='tanh',domain=4.,budget=1e-6):
    d,b=number(domain),number(budget)
    if function not in ('tanh','exp-negative') or d not in (1,2,4,8) or not 0<b<=1:raise ValueError('Unsupported function, domain or budget')
    return {'schema':'skell.rational/1','function':function,'domain':float(d),'budget':float(b),'arithmetic':'binary64 RN-even, gradual underflow, no FMA'}

def certify(c,p):
    if c!=contract(c['function'],c['domain'],c['budget']):raise ValueError('Invalid contract')
    if set(p)!= {'name','degree','reductions','coefficients'} or p['name']!='range-reduced-rational':raise ValueError('Invalid plan')
    n,k=p['degree'],p['reductions'];d=number(c['domain']);factor=2 if c['function']=='tanh' else 1
    if type(n)!=int or not 2<=n<=24 or type(k)!=int or not 0<=k<=6:raise ValueError('Invalid degree or reduction')
    t=F(factor)*d/(2**k)
    if t>1:raise ValueError('Reduced domain must be <= 1')
    q=[F(1,math.factorial(j)) for j in range(n+1)]
    if not isinstance(p['coefficients'],list) or list(map(number,p['coefficients']))!=[number(float(v)) for v in q]:raise ValueError('Coefficient mismatch')
    # Horner partial sum and error bounds, at t_max. Power-of-two input
    # scaling is exact except underflow; bound argument rounding by ETA.
    # Derivative of exp on [0,1] < 3. All sums positive.
    B=q[-1];E=abs(number(p['coefficients'][-1])-q[-1])
    for j in range(n-1,-1,-1):
        M=t*(B+E); em=U*M+ETA
        B=t*B+q[j]; E=t*E+em+abs(number(p['coefficients'][j])-q[j]);E+=U*(B+E)+ETA
    # Exact tail majorant at t_max, geometric ratio <= t/(n+2).
    tail=t**(n+1)/math.factorial(n+1)/(1-t/(n+2))
    # P>=1. Rational maps (P-1)/(P+1) and 1/P are 1-Lipschitz
    # on [1,infinity); use a conservative absolute evaluation envelope.
    # All computed quantities before division < 8, denominator >=1.
    initial=E+tail+3*ETA+64*U+64*ETA
    # Doubling map 2y/(1+y*y) has |derivative|<=2 on R;
    # exp squaring uses exact reference y in [0,1], approximate |y|<=1+err.
    err=initial
    for _ in range(k):
        if err>F(1,4):raise ValueError('Insufficient bounded intermediate domain')
        err=(2*err if c['function']=='tanh' else (2+err)*err)+64*U+64*ETA
    mul=1+n+(2*k if c['function']=='tanh' else k);adds=n+(2+k if c['function']=='tanh' else 0);divs=1+(k if c['function']=='tanh' else 0)
    return {'schema':'skell.rational-certificate/1','contract_sha256':digest(c),'plan_sha256':digest(p),'absolute_error_bound':up(err),'accepted':err<=number(c['budget']),'multiplications':mul,'additions':adds,'divisions':divs,'state_count':0,'table_bytes':0,'scope':'uniform absolute error vs real function on declared domain; no speed guarantee'}

def discover(c):
    rows=[]
    for k in range(7):
        for n in range(2,25):
            p={'name':'range-reduced-rational','degree':n,'reductions':k,'coefficients':[float(F(1,math.factorial(j))) for j in range(n+1)]}
            try:cert=certify(c,p)
            except ValueError:continue
            rows.append({'plan':p,'certificate':cert})
    good=[r for r in rows if r['certificate']['accepted']]
    if not good:raise ValueError('No rational candidate meets budget')
    # A static cost heuristic is not a timing result.
    best=min(good,key=lambda r:(r['certificate']['multiplications']+r['certificate']['additions']+8*r['certificate']['divisions'],r['certificate']['absolute_error_bound']))
    return {'contract':c,'candidates':rows,'selected':best}

def native(c,p,cert,name='rational_approx'):
    if cert!=certify(c,p) or not cert['accepted'] or not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,63}',name):raise ValueError('Invalid certificate or symbol')
    f=c['function'];k=p['reductions'];a=p['coefficients'];d=float(c['domain']).hex();factor=(2. if f=='tanh' else 1.)/(2**k)
    lines=['#include <cmath>','#include <cstddef>',f'extern "C" double {name}(double x) noexcept {{']
    if f=='tanh':lines += [f' if(!std::isfinite(x)||std::abs(x)>{d}) return std::tanh(x);',' const double t=std::abs(x)*'+factor.hex()+';']
    else:lines += [f' if(!std::isfinite(x)||x<0.0||x>{d}) return std::exp(-x);',' const double t=x*'+factor.hex()+';']
    lines += [' double p='+a[-1].hex()+';']+[' p=p*t+'+v.hex()+';' for v in a[-2::-1]]
    lines += [' double y=(p-1.0)/(p+1.0);' if f=='tanh' else ' double y=1.0/p;']
    lines += [' y=(2.0*y)/(1.0+y*y);' if f=='tanh' else ' y=y*y;']*k
    lines += [' return std::copysign(y,x);' if f=='tanh' else ' return y;','}',f'extern "C" void {name}_block(const double* x,double* y,std::size_t n) noexcept {{for(std::size_t i=0;i<n;++i)y[i]={name}(x[i]);}}']
    return '\n'.join(lines)+'\n'

def native_dispatch(c,p,cert,name='rational_approx'):
    """Portable scalar and x86 GNU/Clang AVX2; resolve once off audio thread.
    Caller-owned buffers may be identical or disjoint, not partially overlapping.
    Build with -fno-fast-math -ffp-contract=off. Windows MSVC scalar fallback.
    """
    scalar=native(c,p,cert,name);f=c['function'];k=p['reductions'];a=p['coefficients'];d=float(c['domain']).hex();factor=(2. if f=='tanh' else 1.)/(2**k)
    s=['#if (defined(__GNUC__) || defined(__clang__)) && (defined(__x86_64__) || defined(__i386__)) && !defined(_MSC_VER)', '#include <immintrin.h>', f'__attribute__((target("avx2"))) static void {name}_avx2(const double* x,double* y,std::size_t n) noexcept {{', ' const __m256d sign=_mm256_set1_pd(-0.0), one=_mm256_set1_pd(1.0);',' std::size_t i=0;',' for(;n-i>=4;i+=4){','  const __m256d v=_mm256_loadu_pd(x+i);', '  const __m256d m='+('_mm256_andnot_pd(sign,v);' if f=='tanh' else 'v;'),f'  const __m256d ok=_mm256_and_pd(_mm256_cmp_pd(m,_mm256_setzero_pd(),_CMP_GE_OQ),_mm256_cmp_pd(m,_mm256_set1_pd({d}),_CMP_LE_OQ));',f'  if(_mm256_movemask_pd(ok)!=15){{for(std::size_t j=0;j<4;++j)y[i+j]={name}(x[i+j]);continue;}}',f'  const __m256d t=_mm256_mul_pd(m,_mm256_set1_pd({factor.hex()}));',f'  __m256d p=_mm256_set1_pd({a[-1].hex()});']
    s += [f'  p=_mm256_add_pd(_mm256_mul_pd(p,t),_mm256_set1_pd({v.hex()}));' for v in a[-2::-1]]
    s += ['  __m256d out='+('_mm256_div_pd(_mm256_sub_pd(p,one),_mm256_add_pd(p,one));' if f=='tanh' else '_mm256_div_pd(one,p);')]
    s += [('  out=_mm256_div_pd(_mm256_add_pd(out,out),_mm256_add_pd(one,_mm256_mul_pd(out,out)));' if f=='tanh' else '  out=_mm256_mul_pd(out,out);')]*k
    # Sign variable also used for exp? avoid unused warning under -Werror.
    if f=='tanh':s += ['  out=_mm256_or_pd(out,_mm256_and_pd(v,sign));']
    else:s[3]=' const __m256d one=_mm256_set1_pd(1.0);'
    s += ['  _mm256_storeu_pd(y+i,out);',' }',f' for(;i<n;++i)y[i]={name}(x[i]);','}', '#endif', f'using {name}_fn=void(*)(const double*,double*,std::size_t) noexcept;',f'extern "C" {name}_fn {name}_select() noexcept {{', '#if (defined(__GNUC__) || defined(__clang__)) && (defined(__x86_64__) || defined(__i386__)) && !defined(_MSC_VER)', f' if(__builtin_cpu_supports("avx2"))return {name}_avx2;', '#endif',f' return {name}_block;', '}']
    return scalar+'\n'+'\n'.join(s)+'\n'
