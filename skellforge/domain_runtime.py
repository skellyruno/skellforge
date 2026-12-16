"""Automatic bounded-invariant search and checked native reference ABI.
Offline synthesis only; no imported code execution. Boundedness is not stability.
"""
from __future__ import annotations
import math
from . import behavioral_ir as bi, computational_ir as ci, shared_contract as sc


def infer(g, doc, path, sample, *, steps=32, ceiling=1e12):
    ci.validate(g,doc,path)
    if type(steps) is not int or not 1<=steps<=64: raise ValueError('Invalid search budget')
    ceiling=ci.finite(ceiling)
    if not 1<=ceiling<=1e100: raise ValueError('Invalid state ceiling')
    lo,hi=bi._pair(sample)
    radii={k:max(1.,abs(ci.finite(v))) for k,v in g['states'].items()}
    # Search symmetric boxes, with the existing independent endpoint checker
    # serving as the final inductive proof. No simulated trace is a proof.
    for attempt in range(1,steps+1):
        if any(r>ceiling for r in radii.values()):break
        dom={'sample':[lo,hi],'states':{k:[-v,v] for k,v in radii.items()},'output':[-ceiling,ceiling]}
        try:
            result=bi._bounds(g,doc,dom)
        except ValueError:
            radii={k:r*2 for k,r in radii.items()}
            if not radii:break
            continue
        dom['output']=result['output']
        cert=bi.bounds(g,doc,path,dom)
        return {'attempts':attempt,'certificate':cert,'scope':'Sufficient symmetric interval invariant; full parameter ranges; no convergence claim'}
    raise ValueError('No bounded invariant established within search budget')


def checked_source(g,out,cert,doc,path,*,max_frames=4096):
    if type(max_frames) is not int or not 1<=max_frames<=65536:raise ValueError('Invalid frame limit')
    src,meta=bi.native_block(g,out,cert,doc,path)
    domain=cert['original_bounds']['domain'];porder=meta['parameter_order'];sorder=meta['state_order']
    spec={p['id']:p for p in doc['core']['parameters']}
    def condition(v,interval):
        a,b=bi._pair(interval)
        return f'(std::isfinite({v}) && {v} >= {a.hex()} && {v} <= {b.hex()})'
    lines=['#include <cstdint>','#include <cmath>','#include <cfenv>', '#if defined(__SSE2__) || defined(_M_X64)','#include <xmmintrin.h>','#endif',
           'namespace {','struct Span { std::uintptr_t lo, hi; };',
           'bool span(const double* p, std::size_t n, Span& s) noexcept {',
           ' if(!n){s={0,0};return true;} if(!p)return false;',
           ' const auto a=reinterpret_cast<std::uintptr_t>(p);',
           ' if(a%alignof(double) || n>(std::numeric_limits<std::uintptr_t>::max()-a)/sizeof(double))return false;',
           ' s={a,a+n*sizeof(double)};return true;}',
           'bool overlap(Span a,Span b) noexcept {return a.lo<a.hi && b.lo<b.hi && a.lo<b.hi && b.lo<a.hi;}',
           'bool fp_mode() noexcept {if(std::fegetround()!=FE_TONEAREST)return false;',
           '#if defined(__SSE2__) || defined(_M_X64)',
           ' if(_mm_getcsr() & ((1u<<15)|(1u<<6)|(3u<<13)))return false;',
           '#else',' return false; // non-x86 FP environment not yet qualified', '#endif',' return true;}','}',
           'extern "C" bool skell_checked_block(const double* x,const double* p,double* s,double* y,std::size_t frames) noexcept {',
           f' if(frames>{max_frames} || !fp_mode())return false;',
           ' if(frames==0)return true;',
           ' Span a{},b{},c{},d{};',
           f' if(!span(x,frames,a)||!span(p,frames*{len(porder)},b)||!span(s,{len(sorder)},c)||!span(y,frames,d))return false;',
           ' if((x!=y && overlap(a,d))||overlap(a,b)||overlap(a,c)||overlap(b,c)||overlap(b,d)||overlap(c,d))return false;']
    for i,k in enumerate(sorder):lines.append(f' if(!{condition(f"s[{i}]",domain["states"][k])})return false;')
    lines+=[' for(std::size_t i=0;i<frames;++i){',f'  if(!{condition("x[i]",domain["sample"])})return false;']
    for j,k in enumerate(porder):
        v=f'p[i*{len(porder)}+{j}]';sp=spec[k];cond=condition(v,[sp['min'],sp['max']])
        if sp['kind']=='toggle':cond+=f' && ({v}==0.0 || {v}==1.0)'
        lines.append(f'  if(!({cond}))return false;')
    lines+=[' }',' skell_block(x,p,s,y,frames);return true;','}']
    return src+'\n'.join(lines)+'\n',{**meta,'schema':'skell.checked-reference-block/1','max_frames':max_frames,'transactional_preflight':True,'fp_mode':'x86 SSE2 RN-even; FTZ/DAZ rejected; caller disables traps; compile strict FP','domain_certificate_sha256':sc.sha(cert['original_bounds']),'production_native_abi':False}
