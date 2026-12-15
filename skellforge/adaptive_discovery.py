"""Bounded zero-reset IIR bank synthesis. Fixed coefficients, binary64 RN-even.
Independent exact-real residue map plus uniform roundoff bound; no arbitrary IIR claim.
"""
from fractions import Fraction as F
from .filter_discovery import number, up, digest, rational, U, ETA
import math,re

def contract(poles,gains,amplitude=1.,budget=1e-9):
    if not isinstance(poles,list) or not isinstance(gains,list) or not 1<=len(poles)==len(gains)<=64:raise ValueError('Expected 1..64 parallel first-order sections')
    p=list(map(number,poles));g=list(map(number,gains));a=number(amplitude);b=number(budget)
    if any(abs(x)>=1 for x in p) or any(abs(x)>65536 for x in g) or not 0<a<=65536 or not 0<=b<=65536:raise ValueError('Outside stable bounded domain')
    return {'schema':'skell.iir-bank/1','poles':list(map(float,p)),'gains':list(map(float,g)),'amplitude':float(a),'budget':float(b),'initial_state':'zero','arithmetic':'binary64 RN-even, gradual underflow, no FMA'}

def validate(c):
    if not isinstance(c,dict) or c!=contract(c['poles'],c['gains'],c['amplitude'],c['budget']):raise ValueError('Invalid contract')
    return list(map(number,c['poles'])),list(map(number,c['gains'])),number(c['amplitude']),number(c['budget'])

def certify(c,plan):
    p,g,a,b=validate(c)
    if not isinstance(plan,dict) or set(plan)!={'name','groups'} or plan['name'] not in ('direct','shared-poles','coalesced') or not isinstance(plan['groups'],list) or not 1<=len(plan['groups'])<=len(p):raise ValueError('Invalid plan')
    seen=set();residual=F(0);abs_terms=[];err_terms=[];state_bounds=[];outmul=0;state_map=[]
    for j,group in enumerate(plan['groups']):
        if not isinstance(group,dict) or set(group)!={'indices','pole','weights'}:raise ValueError('Invalid group')
        ids=group['indices'];w=group['weights'];pole=number(group['pole']);q=abs(pole)
        if not isinstance(ids,list) or not ids or any(type(i)!=int or i<0 or i>=len(p) or i in seen or p[i]!=pole for i in ids) or len(set(ids))!=len(ids):raise ValueError('Invalid state mapping')
        seen.update(ids);state_map.extend([i,j] for i in ids)
        if not isinstance(w,list) or len(w) not in (1,len(ids)):raise ValueError('Invalid gain weights')
        weights=list(map(number,w))
        if len(weights)==len(ids) and weights!=[g[i] for i in ids]:raise ValueError('Invalid unmerged weights')
        # Exact-real state bound and uniform rounded recurrence bound. For |s|<=B,
        # each step product/add roundoff <= u*(q B)+eta and u*(q B+a+err1)+eta.
        # Choose B by solving the rounded invariant inequality exactly.
        alpha=q*(1+U)**2;beta=a*(1+U)+ETA*(2+U)
        if alpha>=1:raise ValueError('No rounded contraction certificate')
        B=beta/(1-alpha);local=U*q*B+ETA+U*((1+U)*q*B+a+ETA)+ETA
        state_err=local/(1-q);state_bounds.append(up(B))
        residual+=abs(sum(weights)-sum(g[i] for i in ids))*a/(1-q)
        for v in weights:
            mag=abs(v)*B;abs_terms.append(mag*(1+U)+ETA);err_terms.append(abs(v)*state_err+U*mag+ETA)
        outmul+=len(weights)
    if seen!=set(range(len(p))):raise ValueError('Missing source state')
    # Sequential sum of rounded products; use a conservative gamma bound.
    m=len(abs_terms); gamma=(m-1)*U/(1-(m-1)*U);sumerr=gamma*sum(abs_terms)+(m-1)*ETA/(1-(m-1)*U)
    total=residual+sum(err_terms)+sumerr
    return {'schema':'skell.iir-bank.certificate/1','contract_sha256':digest(c),'plan_sha256':digest(plan),'exact_transfer':residual==0,'state_mapping':sorted(state_map),'state_bounds':state_bounds,'coefficient_error_bound':up(residual),'absolute_error_bound':up(total),'exact_bound_rational':rational(total),'multiplications':len(state_bounds)+outmul,'additions':len(state_bounds)+m-1,'state_count':len(state_bounds),'accepted':total<=b,'scope':'uniform output error vs exact-real zero-reset recurrence for bounded inputs; no state migration from arbitrary unequal histories'}

def discover(c):
    p,g,_,_=validate(c);groups={}
    for i,x in enumerate(p):groups.setdefault(x,[]).append(i)
    direct={'name':'direct','groups':[{'indices':[i],'pole':float(x),'weights':[float(g[i])]} for i,x in enumerate(p)]}
    shared={'name':'shared-poles','groups':[{'indices':ids,'pole':float(x),'weights':[float(g[i]) for i in ids]} for x,ids in groups.items()]}
    merged={'name':'coalesced','groups':[{'indices':ids,'pole':float(x),'weights':[float(sum(g[i] for i in ids))]} for x,ids in groups.items()]}
    rows=[{'plan':plan,'certificate':certify(c,plan)} for plan in (direct,shared,merged)]
    eligible=[r for r in rows if r['certificate']['accepted']]
    if not eligible:raise ValueError('No candidate meets error budget')
    return {'contract':c,'candidates':rows,'selected':min(eligible,key=lambda r:(r['certificate']['multiplications'],r['certificate']['additions']))}

def native(c,p,cert,name):
    if cert!=certify(c,p) or not cert['accepted'] or not re.fullmatch('[a-zA-Z][a-zA-Z0-9_]{0,63}',name):raise ValueError('Invalid certificate or symbol')
    lines=['#include <cstddef>','#include <chrono>',f'extern "C" void {name}(double* state,const double* input,double* output,std::size_t count) noexcept {{',' for(std::size_t i=0;i<count;++i){','  const double x=input[i];'];terms=[]
    for j,group in enumerate(p['groups']):
        lines.append(f'  const double s{j}=state[{j}]*{float(group["pole"]).hex()}+x; state[{j}]=s{j};')
        terms.extend(f'(s{j}*{float(w).hex()})' for w in group['weights'])
    lines+=['  output[i]='+'+'.join(terms)+';',' }','}',f'extern "C" double {name}_timed(double* s,const double* x,double* y,std::size_t n) noexcept {{',' const auto start=std::chrono::steady_clock::now();',f' {name}(s,x,y,n);',' return std::chrono::duration<double,std::nano>(std::chrono::steady_clock::now()-start).count();','}'];return '\n'.join(lines)+'\n'
