"""Fixed, zero-reset cascaded biquads. Exact transfer equality + conservative f64 bounds.
No coefficient automation, arbitrary state migration, or host WCET claim.
"""
from fractions import Fraction as F
from .filter_discovery import number, digest, up, U, ETA
import math,re


def contract(sections, amplitude=1., budget=1e-8):
    if not isinstance(sections,list) or not 1<=len(sections)<=8: raise ValueError('Need 1..8 [b0,b1,b2,a1,a2] sections')
    out=[]
    for s in sections:
        if not isinstance(s,list) or len(s)!=5: raise ValueError('Invalid section')
        q=list(map(number,s)); a,b=q[3:];
        if max(map(abs,q))>64 or not (abs(b)<1 and 1+a+b>0 and 1-a+b>0): raise ValueError('Unstable or out-of-domain section')
        out.append(list(map(float,q)))
    A,B=number(amplitude),number(budget)
    if not 0<A<=64 or not 0<=B<=64: raise ValueError('Invalid numerical domain')
    return {'schema':'skell.biquad-cascade/1','sections':out,'amplitude':float(A),'budget':float(B),'reset':'zero','arithmetic':'binary64 RN-even gradual underflow; no FMA'}


def _validate(c):
    if not isinstance(c,dict) or c!=contract(c['sections'],c['amplitude'],c['budget']): raise ValueError('Invalid contract')
    return [list(map(number,s)) for s in c['sections']]


def trim(p):
    while len(p)>1 and not p[-1]:p.pop()
    return p


def mul(p,q):
    r=[F(0)]*(len(p)+len(q)-1)
    for i,a in enumerate(p):
        for j,b in enumerate(q):r[i+j]+=a*b
    return trim(r)


def divmod_poly(p,q):
    p=trim(p[:]);q=trim(q[:]);
    if q==[0]:raise ValueError('Zero polynomial divisor')
    r=[F(0)]*max(1,len(p)-len(q)+1)
    while p!=[0] and len(p)>=len(q):
        k=len(p)-len(q);v=p[-1]/q[-1];r[k]=v
        for j,t in enumerate(q):p[j+k]-=v*t
        trim(p)
    return trim(r),p


def gcd(p,q):
    while q!=[0]:p,q=q,divmod_poly(p,q)[1]
    return [v/p[-1] for v in p]


def transfer(sections):
    num=den=[F(1)]
    for s in sections:num=mul(num,s[:3]);den=mul(den,[F(1),*s[3:]])
    return num,den


def reduction(s):
    n,d=trim(s[:3]),trim([F(1),*s[3:]]);g=gcd(n,d);n,r=divmod_poly(n,g);d,t=divmod_poly(d,g)
    assert r==t==[0]
    scale=d[0];n=[x/scale for x in n];d=[x/scale for x in d]
    q=(n+[F(0)]*3)[:3]+(d[1:]+[F(0)]*2)[:2]
    # Do not introduce coefficient rounding or unstable cancellations.
    if any(abs(v)>64 or number(float(v))!=v for v in q):return s
    return q


def mm(A,B):return [[sum(a*b for a,b in zip(r,col)) for col in zip(*B)] for r in A]
def norm(A):return max(sum(map(abs,r)) for r in A)


def resolvent(a,b):
    # Exact power contraction accommodates stable complex poles even when |A| is not contractive.
    A=[[-a,-b],[F(1),F(0)]];P=[[F(1),F(0)],[F(0),F(1)]];total=F(0)
    for k in range(1,65):
        total+=norm(P);P=mm(P,A);q=norm(P)
        if q<1:return total/(1-q),k,q
    raise ValueError('No power contraction within 64 steps; abstain')


def ops(s):
    # Native emits only nonzero terms, skips multiplication by +1/-1.
    return sum(v not in (0,1,-1) for v in s),sum(v!=0 for v in s[3:])+max(0,sum(v!=0 for v in s[:3])-1)


def stage(s,amp,prior):
    b0,b1,b2,a,b=s;H,k,q=resolvent(a,b);L=abs(a)+abs(b);G=sum(map(abs,s[:3]));gamma=4*U/(1-4*U);eta=4*ETA/(1-4*U)
    # w=x-a*w1-b*w2, ≤4 rounded operations; perturbation affects first state only.
    den=1-H*gamma*L
    if den<=0:raise ValueError('Rounded state cannot be certified')
    W=H*(amp*(1+gamma)+eta)/den;local=gamma*(amp+L*W)+eta
    # Output evaluation ≤5 operations, including direct and sparse forms.
    go=5*U/(1-5*U);eo=5*ETA/(1-5*U);out_round=go*G*W+eo
    gain=G*H;err=gain*(prior+local)+out_round
    out=G*W+out_round
    # Restrict intermediate magnitude far below overflow; certification includes subnormals.
    if max(W,out,amp+L*W,G*W,err)>F(2)**500:raise ValueError('Excessive intermediate magnitude')
    return out,err,{'state_bound':up(W),'power_steps':k,'power_norm':up(q),'ideal_gain_bound':up(gain)}


def certify(c,p):
    source=_validate(c)
    if not isinstance(p,dict) or set(p)!={'name','sections'} or not isinstance(p['name'],str) or len(p['name'])>80 or not isinstance(p['sections'],list) or len(p['sections'])>8:raise ValueError('Invalid plan')
    target=_validate(contract(p['sections'],c['amplitude'],c['budget'])) if p['sections'] else []
    n,d=transfer(source);nn,dd=transfer(target)
    if mul(n,dd)!=mul(nn,d):raise ValueError('Transfer function mismatch')
    def bound(rows):
        amp=number(c['amplitude']);err=F(0);states=[]
        for s in rows:amp,err,info=stage(s,amp,err);states.append(info)
        return err,states
    base,_=bound(source);err,states=bound(target);pair=base+err
    m,a=map(sum,zip(*(ops(s) for s in target))) if target else (0,0)
    return {'schema':'skell.biquad-certificate/1','contract_sha256':digest(c),'plan_sha256':digest(p),'exact_transfer':True,'absolute_error_bound':up(err),'difference_bound_vs_original':up(pair),'multiplications':m,'additions':a,'state_count':2*sum(any(s[1:]) for s in target),'sections':states,'accepted':pair<=number(c['budget']),'scope':'zero-reset fixed coefficients; pairwise bound vs rounded direct-form-II baseline; no state migration'}


def discover(c):
    src=_validate(c);reduced=[reduction(s) for s in src];ident=[F(1),F(0),F(0),F(0),F(0)];reduced=[s for s in reduced if s!=ident]
    # Fold adjacent pure gains only if exact binary64 and safe. Also try whole-cascade identity.
    folded=[]
    for s in reduced:
        if folded and s[1:]==[0]*4 and folded[-1][1:]==[0]*4:
            g=s[0]*folded[-1][0]
            if abs(g)<=64 and number(float(g))==g:folded[-1]=[g,*[F(0)]*4];continue
        folded.append(s)
    plans=[('direct',src),('cancel-common-factors',reduced),('fold-gains',[s for s in folded if s!=ident])]
    n,d=transfer(src)
    if n==d:plans.append(('identity',[]))
    rows=[]
    for name,ss in plans:
        p={'name':name,'sections':[list(map(float,s)) for s in ss]};rows.append({'plan':p,'certificate':certify(c,p)})
    eligible=[r for r in rows if r['certificate']['accepted']]
    if not eligible:raise ValueError('No candidate meets paired output error budget')
    return {'contract':c,'candidates':rows,'selected':min(eligible,key=lambda r:(r['certificate']['multiplications'],r['certificate']['additions'],r['certificate']['state_count']))}


def native(c,p,cert,name='biquad'):
    if cert!=certify(c,p) or not cert['accepted'] or not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,63}',name):raise ValueError('Invalid certificate or symbol')
    lines=['#include <cstddef>','// Caller owns disjoint state (2 doubles per non-memoryless section), initialized to zero.','// Exact in-place input/output permitted. Finite input domain, RN-even, no FMA.',f'extern "C" void {name}(double* s,const double* x,double* y,std::size_t n) noexcept {{',' (void)s;',' for(std::size_t i=0;i<n;++i){','  double v=x[i];']
    def term(v,var):return var if v==1 else f'(-{var})' if v==-1 else f'({v.hex()}*{var})'
    offset=0
    for j,(b0,b1,b2,a,b) in enumerate(p['sections']):
        if not any((b1,b2,a,b)):
            lines.append('  v='+ (term(b0,'v') if b0 else '0.0')+';');continue
        l=f's[{offset}]';r=f's[{offset+1}]';offset+=2;w=f'w{j}';expr='v'+''.join('-'+term(v,k) for v,k in [(a,l),(b,r)] if v)
        terms=[term(v,k) for v,k in [(b0,w),(b1,l),(b2,r)] if v];lines.extend([f'  const double {w}={expr};','  v='+('+'.join(terms) if terms else '0.0')+';',f'  {r}={l}; {l}={w};'])
    return '\n'.join(lines+['  y[i]=v;',' }','}'])+'\n'
