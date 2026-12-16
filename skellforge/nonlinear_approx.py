"""Certified dyadic-grid tanh interpolation. No libm accuracy assumption in certificate."""
from fractions import Fraction as F
from functools import lru_cache
from .filter_discovery import number, digest, U, ETA, up
import math,re


def contract(domain=4.,budget=1e-4):
    d,b=number(domain),number(budget)
    if d not in (1,2,4,8) or not 0<b<=1:raise ValueError('Domain must be 1,2,4,8 and budget in (0,1]')
    return {'schema':'skell.tanh/1','domain':float(d),'budget':float(b),'arithmetic':'binary64 RN-even, gradual underflow, no FMA','scope':'absolute error against real tanh on declared finite domain'}


def _validate(c):
    if not isinstance(c,dict) or c!=contract(c['domain'],c['budget']):raise ValueError('Invalid tanh contract')
    return number(c['domain']),number(c['budget'])


@lru_cache(maxsize=8192)
def knot(x):
    # tanh(x)=(exp(2x)-1)/(exp(2x)+1), monotonic rational map.
    # Positive exponential Taylor partial sum is a lower bound. For j>=96,
    # successive term ratio <= 16/97; geometric tail bounds the remainder.
    z=2*x;t=s=F(1)
    for j in range(1,97):t=t*z/j;s+=t
    upper=s+(t*z/97)/(1-z/98)
    lo=(s-1)/(s+1);hi=(upper-1)/(upper+1)
    y=float((lo+hi)/2);err=max(abs(F.from_float(y)-lo),abs(F.from_float(y)-hi))
    return y,err


def certify(c,p):
    d,b=_validate(c)
    if not isinstance(p,dict) or set(p)!={'name','steps_per_unit','table'} or p['name']!='dyadic-linear' or type(p['steps_per_unit'])!=int or p['steps_per_unit'] not in (8,16,32,64,128,256,512):raise ValueError('Invalid plan')
    k=p['steps_per_unit'];n=int(d)*k
    if not isinstance(p['table'],list) or len(p['table'])!=n+1:raise ValueError('Invalid table')
    err=F(0)
    for i,y in enumerate(p['table']):
        exact,epsilon=knot(F(i,k));err=max(err,abs(number(y)-number(exact))+epsilon)
    # |tanh''| <= 2, linear interpolation error <= 2*h^2/8. 
    # z=x*k is exact power-of-two scaling, t=z-floor(z) exact by Sterbenz
    # (or z<1 and floor=0); 1-t and interpolation arithmetic rounded.
    # Table magnitudes <=1 for candidates; reject arbitrary out-of-range knots.
    if any(not 0<=number(v)<=1 for v in p['table']):raise ValueError('Table outside [0,1]')
    interp=F(1,4*k*k);rounding=8*U/(1-8*U)+8*ETA/(1-8*U);total=err+interp+rounding
    return {'schema':'skell.tanh-certificate/1','contract_sha256':digest(c),'plan_sha256':digest(p),'knot_error_bound':up(err),'interpolation_error_bound':up(interp),'absolute_error_bound':up(total),'table_bytes':8*(n+1),'accepted':total<=b,'multiplications':3,'additions':3,'scope':'real tanh, finite bounded input, fixed dyadic grid; table load and branch cost not included'}


def discover(c):
    d,b=_validate(c);rows=[]
    for k in (8,16,32,64,128,256,512):
        p={'name':'dyadic-linear','steps_per_unit':k,'table':[knot(F(i,k))[0] for i in range(int(d)*k+1)]};cert=certify(c,p);rows.append({'plan':p,'certificate':cert})
        if cert['accepted']:return {'contract':c,'candidates':rows,'selected':rows[-1]}
    raise ValueError('No table meets budget within memory limit')


def native(c,p,cert,name='tanh_approx'):
    if cert!=certify(c,p) or not cert['accepted'] or not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,63}',name):raise ValueError('Invalid certificate or symbol')
    k=p['steps_per_unit'];n=len(p['table'])-1;table=','.join(float(v).hex() for v in p['table']);d=float(c['domain']).hex()
    return f'''#include <cmath>\n#include <cstddef>\nstatic constexpr double {name}_table[] = {{{table}}};
extern "C" double {name}(double x) noexcept {{
 if(!std::isfinite(x) || std::abs(x)>{d}) return std::tanh(x); // safe fallback outside certificate
 const double z=std::abs(x)*{k}.0; const auto i=static_cast<std::size_t>(z);
 if(i>={n}) return std::copysign({name}_table[{n}],x);
 const double t=z-static_cast<double>(i);
 return std::copysign((1.0-t)*{name}_table[i]+t*{name}_table[i+1],x);
}}
extern "C" void {name}_block(const double* x,double* y,std::size_t n) noexcept {{for(std::size_t i=0;i<n;++i)y[i]={name}(x[i]);}}
'''
