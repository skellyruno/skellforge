"""R8 bounded behavioral contracts for authored binary64 graphs.
No source execution, no inference of original plugin equivalence.
"""
from __future__ import annotations
import copy, hashlib, math, operator, struct
from . import computational_ir as ci, shared_contract as sc

SCHEMA = 'skell.behavior/1'
RULES = ('constant-fold-finite-binary64', 'ordered-CSE', 'dead-pure-nodes')

def _pair(value):
    if not isinstance(value,list) or len(value)!=2: raise ValueError('Expected [lower, upper]')
    a,b=map(ci.finite,value)
    if a>b: raise ValueError('Reversed interval')
    return a,b

def _inside(a,b): return b[0]<=a[0] and a[1]<=b[1]

def _bounds(g, doc, domain):
    # For finite binary64 inputs each rounded +,-,* is monotone on the
    # appropriate sign region. Endpoint/corner evaluations enclose all
    # attainable binary64 values in round-to-nearest, with gradual underflow.
    if not isinstance(domain,dict) or set(domain)!={'sample','states','output'}: raise ValueError('Domain fields')
    sample=_pair(domain['sample']); target=_pair(domain['output'])
    if not isinstance(domain['states'],dict) or set(domain['states'])!=set(g['states']): raise ValueError('State domain mismatch')
    states={k:_pair(v) for k,v in domain['states'].items()}
    if any(not _inside((float(v),float(v)),states[k]) for k,v in g['states'].items()): raise ValueError('Initial state outside invariant')
    params={p['id']:_pair([p['min'],p['max']]) for p in doc['core']['parameters']}
    vals={}
    for n in g['nodes']:
        op=n['op']
        if op=='sample': v=sample
        elif op=='state': v=states[n['ref']]
        elif op=='parameter': v=params[n['ref']]
        elif op=='const': v=(float(n['value']),)*2
        else:
            a,b=(vals[i] for i in n['args']); corners=[ci.OPS[op](x,y) for x in a for y in b]
            if not all(math.isfinite(x) for x in corners): raise ValueError('Cannot prove finite node '+n['id'])
            v=min(corners),max(corners)
        vals[n['id']]=v
    o=vals[g['output']]; u={k:vals[v] for k,v in g['updates'].items()}
    if not _inside(o,target): raise ValueError('Output bound not established')
    if any(not _inside(v,states[k]) for k,v in u.items()): raise ValueError('State invariant not established')
    return {'output':list(o),'next_state':{k:list(v) for k,v in sorted(u.items())},'node_bounds':{k:list(v) for k,v in vals.items()}}

def bounds(g,doc,path,domain):
    ci.validate(g,doc,path)
    return _bound_certificate(g,doc,domain)

def _bound_certificate(g,doc,domain):
    return {'schema':'skell.interval-invariant/1','graph_sha256':sc.sha(g),'domain':copy.deepcopy(domain),'evidence':_bounds(g,doc,domain),'scope':'Finite binary64, round-to-nearest and gradual underflow; full declared parameter ranges; induction over simultaneous state updates. Boundedness, not asymptotic stability or original plugin equivalence.'}

def verify_bounds(g,doc,path,cert):
    if not isinstance(cert,dict) or 'domain' not in cert or sc.canonical(bounds(g,doc,path,cert['domain']))!=sc.canonical(cert): raise ValueError('Invariant certificate mismatch')
    return True

def _fold(g):
    out=copy.deepcopy(g); constants={}; nodes=[]
    for n in out['nodes']:
        if n['op']=='const': constants[n['id']]=float(n['value'])
        elif n['op'] in ci.OPS and all(a in constants for a in n['args']):
            v=ci.OPS[n['op']](*(constants[a] for a in n['args']))
            if math.isfinite(v):
                constants[n['id']]=v;n={'id':n['id'],'op':'const','value':v}
        nodes.append(n)
    out['nodes']=nodes
    return ci._opt(out)

def _normal(g):
    # Independent checker: bottom-up ordered semantic digests, not optimizer
    # replay or dependence on node identifiers. Binary64 bytes preserve -0.
    # Uses Python operators independently of ci.OPS and no CSE algorithm.
    dig={}; nums={}; ops={'add':operator.add,'sub':operator.sub,'mul':operator.mul}
    def leaf(v): return hashlib.sha256(b'const\0'+struct.pack('>d',v)).hexdigest()
    for n in g['nodes']:
        i,op=n['id'],n['op']
        if op=='const': nums[i]=float(n['value']);d=leaf(nums[i])
        elif op in ops:
            a,b=n['args']; v=ops[op](nums[a],nums[b]) if a in nums and b in nums else None
            if v is not None and math.isfinite(v): nums[i]=v;d=leaf(v)
            else:d=sc.sha([op,dig[a],dig[b]])
        else:d=sc.sha([op,n.get('ref')])
        dig[i]=d
    return {'output':dig[g['output']],'updates':{k:dig[v] for k,v in sorted(g['updates'].items())},'initial':{k:struct.pack('>d',float(v)).hex() for k,v in sorted(g['states'].items())}}

def parameter_order(g):return sorted({n['ref'] for n in g['nodes'] if n['op']=='parameter'})
def _count(g):return sum(n['op'] in ci.OPS for n in g['nodes'])

def _certificate(g,out,doc,path,domain):
    if not isinstance(out,dict):raise ValueError('Invalid transformed graph')
    sc.validate(doc,path);ci._validate(g,doc);ci._validate(out,doc)
    before=_bound_certificate(g,doc,domain);after=_bound_certificate(out,doc,domain)
    orig=_normal(g);candidate=_normal(out)
    if orig!=candidate:raise ValueError('Independent ordered semantic check failed')
    if not set(parameter_order(out))<=set(parameter_order(g)):raise ValueError('Parameter ABI expansion')
    if _count(out)>_count(g):raise ValueError('Arithmetic cost increased')
    return {'schema':SCHEMA,'source_sha256':sc.sha(g),'candidate_sha256':sc.sha(out),'core_sha256':g['core_sha256'],'rules':list(RULES),'arithmetic_before':_count(g),'arithmetic_after':_count(out),'parameter_order':parameter_order(g),'state_order':sorted(g['states']),'semantic_roots':orig,'original_bounds':before,'candidate_bounds':after,'scope':'Ordered binary64 expressions and finite constant folding; bounded domain; identical output and simultaneous state transitions. No arbitrary C++ or audio equivalence claim.'}

def optimize(g,doc,path,domain):
    ci.validate(g,doc,path);out=_fold(g);return out,_certificate(g,out,doc,path,domain)

def verify(g,out,cert,doc,path):
    if not isinstance(cert,dict) or not isinstance(cert.get('original_bounds'),dict):raise ValueError('Missing behavioral certificate')
    c=_certificate(g,out,doc,path,cert['original_bounds'].get('domain'))
    if sc.canonical(c)!=sc.canonical(cert):raise ValueError('Behavioral certificate mismatch')
    return True

def native_block(g,out,cert,doc,path):
    """Reference block ABI, original parameter order even if nodes removed.
    Frame-major automation, exact in-place x/y permitted; no other aliasing.
    Input/domain validation is caller responsibility; no runtime allocations.
    """
    verify(g,out,cert,doc,path)
    src,meta=ci.native_source(out,doc,path); original=cert['parameter_order']; used=meta['parameter_order']
    lines=['extern "C" void skell_block(const double* x, const double* p, double* s, double* y, std::size_t frames) noexcept {','    (void)p;','    for (std::size_t i=0; i<frames; ++i) {']
    if used:
        lines.append('        const double q[] = {'+', '.join(f'p[i*{len(original)}+{original.index(k)}]' for k in used)+'};')
        pp='q'
    else:pp='nullptr'
    lines+=['        y[i] = skell_process(x[i], '+pp+', s);','    }','}']
    return src+'\n'.join(lines)+'\n',{'schema':'skell.reference-block/1','certificate_sha256':sc.sha(cert),'parameter_order':original,'sample_function_parameter_order':used,'state_order':cert['state_order'],'state_bytes':meta['state_bytes'],'layout':'frame-major parameters; separate caller-owned state; x/y may exactly alias; no other aliasing; valid domain required','production_native_abi':False}
