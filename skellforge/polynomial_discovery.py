"""Restricted nonlinear waveshaper synthesis, with independent exact polynomial check.
Bounds apply to binary64 RN-even, no FMA, gradual underflow, |x|<=amplitude.
"""
from fractions import Fraction as F
from .filter_discovery import number,digest,up,U,ETA,rational
import re

def contract(coefficients,amplitude=1.,budget=1e-10):
    if not isinstance(coefficients,list) or not 1<=len(coefficients)<=32:raise ValueError('1..32 coefficients required')
    q=list(map(number,coefficients));a=number(amplitude);b=number(budget)
    if not 0<a<=1 or not 0<=b<=1 or any(abs(v)>1 for v in q):raise ValueError('Outside waveshaper domain')
    return {'schema':'skell.polynomial/1','coefficients':list(map(float,q)),'amplitude':float(a),'budget':float(b)}

def validate(c):
    if c!=contract(c['coefficients'],c['amplitude'],c['budget']):raise ValueError('Invalid polynomial contract')
    return list(map(number,c['coefficients'])),number(c['amplitude']),number(c['budget'])

def generate(c):
    q,_,_=validate(c)
    def build(name,step,offset):
        nodes=[{'op':'input'}]
        def add(op,**kw):nodes.append(dict(op=op,**kw));return len(nodes)-1
        x=0 if step==1 else add('mul',a=0,b=0)
        vals=q[offset::step];v=add('const',value=float(vals[-1]))
        for co in vals[-2::-1]:
            v=add('mul',a=v,b=x)
            if co:v=add('add',a=v,b=add('const',value=float(co)))
        if offset:v=add('mul',a=v,b=0)
        return {'name':name,'nodes':nodes,'output':v}
    yield build('horner',1,0)
    if len(q)>2 and all(v==0 for v in q[1::2]):yield build('even-factor',2,0)
    if len(q)>2 and all(v==0 for v in q[::2]):yield build('odd-factor',2,1)

def certify(c,p):
    q,a,b=validate(c);nodes=p.get('nodes');out=p.get('output')
    if set(p)!={'name','nodes','output'} or p['name'] not in ('horner','even-factor','odd-factor') or not isinstance(nodes,list) or not 1<=len(nodes)<=128 or type(out)!=int or out!=len(nodes)-1:raise ValueError('Invalid polynomial plan')
    polys=[];bounds=[];errs=[];mul=adds=0
    for i,n in enumerate(nodes):
        op=n.get('op')
        if i==0 and n=={'op':'input'}:poly={1:F(1)};B=a;E=F(0)
        elif op=='const' and set(n)=={'op','value'}:v=number(n['value']);poly={0:v};B=abs(v);E=F(0)
        elif op in ('add','mul') and set(n)=={'op','a','b'}:
            j,k=n['a'],n['b'];
            if type(j)!=int or type(k)!=int or not 0<=j<i or not 0<=k<i:raise ValueError('Invalid operation dependencies')
            P,Q=polys[j],polys[k];L,R=bounds[j],bounds[k];e,f=errs[j],errs[k];poly={}
            if op=='add':
                adds+=1;B=L+R;E=e+f
                for v,w in list(P.items())+list(Q.items()):poly[v]=poly.get(v,F(0))+w
            else:
                mul+=1;B=L*R;E=L*f+R*e+e*f
                for v,w in P.items():
                    for z,t in Q.items():
                        if v+z>31:raise ValueError('Polynomial degree exceeds limit')
                        poly[v+z]=poly.get(v+z,F(0))+w*t
            E+=U*(B+E)+ETA
        else:raise ValueError('Invalid polynomial node')
        if B+E>2**100:raise ValueError('Magnitude exceeds bounded domain')
        if any(v.numerator.bit_length()>65536 or v.denominator.bit_length()>65536 for v in [B,E,*poly.values()]):raise ValueError('Rational certificate exceeds complexity limit')
        polys.append(poly);bounds.append(B);errs.append(E)
    # Exact rational expansion, independent of candidate synthesis.
    got=polys[out];expected={i:v for i,v in enumerate(q) if v}
    if {i:v for i,v in got.items() if v}!=expected:raise ValueError('Transfer polynomial mismatch')
    E=errs[out];return {'schema':'skell.polynomial.cert/1','contract_sha256':digest(c),'plan_sha256':digest(p),'multiplications':mul,'additions':adds,'absolute_error_bound':up(E),'exact_bound_rational':rational(E),'accepted':E<=b,'exact_polynomial':True}

def discover(c):
    rows=[{'plan':p,'certificate':certify(c,p)} for p in generate(c)];valid=[r for r in rows if r['certificate']['accepted']]
    if not valid:raise ValueError('No candidate meets error budget')
    return {'contract':c,'candidates':rows,'selected':min(valid,key=lambda r:(r['certificate']['multiplications'],r['certificate']['additions']))}

def native(c,p,cert,name='waveshape'):
    if cert!=certify(c,p) or not cert['accepted'] or not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,63}',name):raise ValueError('Invalid native certificate')
    lines=['#include <cstddef>',f'extern "C" void {name}(const double* input,double* output,std::size_t count) noexcept {{',' for(std::size_t i=0;i<count;++i) {']
    for j,n in enumerate(p['nodes']):
        op=n['op'];s='input[i]' if op=='input' else float(n['value']).hex() if op=='const' else f'v{n["a"]} {"+" if op=="add" else "*"} v{n["b"]}'
        lines.append(f'  const double v{j} = {s};')
    lines+=['  output[i]=v'+str(p['output'])+';',' }','}'];return '\n'.join(lines)+'\n'
