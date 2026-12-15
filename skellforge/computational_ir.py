"""Bounded, explicit binary64 sample graph with simultaneous state commits.
No inference of original DSP. Optimization preserves ordered pure expressions.
"""
from __future__ import annotations
import copy, math, re, operator
from . import shared_contract as sc
SCHEMA='skell.computation/1'
OPS={'add':operator.add,'sub':operator.sub,'mul':operator.mul}
MAX_NODES=256

def name(s):
    if not isinstance(s,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,47}',s):raise ValueError('Invalid graph identifier')
    return s

def finite(v):
    if type(v) not in (int,float):raise ValueError('Expected finite binary64 number')
    try:v=float(v)
    except OverflowError:raise ValueError('Number out of range') from None
    if not math.isfinite(v):raise ValueError('Nonfinite input')
    return v

def _validate(g,doc):
    if not isinstance(g,dict) or set(g)!={'schema','core_sha256','states','nodes','output','updates'} or g['schema']!=SCHEMA or g['core_sha256']!=doc['core_sha256']:raise ValueError('Graph contract mismatch')
    if len(sc.canonical(g))>128*1024:raise ValueError('Graph budget')
    params={p['id'] for p in doc['core']['parameters']};states=g['states'];nodes=g['nodes']
    if not isinstance(states,dict) or len(states)>32 or not isinstance(nodes,list) or not 1<=len(nodes)<=MAX_NODES:raise ValueError('Graph size budget')
    for s,v in states.items():name(s);finite(v)
    seen=set()
    for n in nodes:
        if not isinstance(n,dict) or not {'id','op'}<=set(n):raise ValueError('Invalid node')
        i=name(n['id']);op=n['op']
        if i in seen or not isinstance(op,str):raise ValueError('Duplicate node or invalid operation')
        keys={'id','op'}
        if op=='sample':pass
        elif op=='const':keys.add('value');finite(n.get('value'))
        elif op in ('parameter','state'):
            keys.add('ref');r=n.get('ref');allowed=params if op=='parameter' else states
            if not isinstance(r,str) or r not in allowed:raise ValueError('Unknown binding')
        elif op in OPS:
            keys.add('args');a=n.get('args')
            if not isinstance(a,list) or len(a)!=2 or any(not isinstance(x,str) or x not in seen for x in a):raise ValueError('Missing/forward/cyclic operand')
        else:raise ValueError('Unsupported operation')
        if set(n)!=keys:raise ValueError('Unknown node fields')
        seen.add(i)
    u=g['updates'];o=g['output']
    if not isinstance(o,str) or o not in seen or not isinstance(u,dict) or set(u)!=set(states) or any(not isinstance(v,str) or v not in seen for v in u.values()):raise ValueError('Invalid graph roots or state updates')
    return g

def validate(g,doc,path):
    sc.validate(doc,path);return _validate(g,doc)

def _opt(g):
    # Exact ordered common-subexpression elimination; no algebraic reassociation.
    aliases={};keys={};unique=[]
    for old in g['nodes']:
        n=copy.deepcopy(old);i=n['id']
        if 'args' in n:n['args']=[aliases[a] for a in n['args']]
        k=sc.canonical({x:y for x,y in n.items() if x!='id'})
        if k in keys:aliases[i]=keys[k]
        else:keys[k]=i;aliases[i]=i;unique.append(n)
    out=copy.deepcopy(g);out['output']=aliases[g['output']];out['updates']={k:aliases[v] for k,v in g['updates'].items()}
    live={out['output'],*out['updates'].values()}
    for n in reversed(unique):
        if n['id'] in live:live.update(n.get('args',[]))
    out['nodes']=[n for n in unique if n['id'] in live]
    return out

def optimize(g,doc,path):
    validate(g,doc,path);out=_opt(g);_validate(out,doc)
    count=lambda x:sum(n['op'] in OPS for n in x['nodes'])
    cert={'schema':'skell.computation-certificate/1','input_sha256':sc.sha(g),'output_sha256':sc.sha(out),'rules':['ordered-identical-pure-node-CSE','unreachable-pure-node-elimination'],'arithmetic_before':count(g),'arithmetic_after':count(out),'scope':'Binary64, fixed rounding, no observable FP flags/traps, no reassociation; preserves output and simultaneous state transitions. Not original plugin equivalence.'}
    return out,cert

def verify(g,out,cert,doc,path):
    expected,c=optimize(g,doc,path)
    if sc.canonical(expected)!=sc.canonical(out) or sc.canonical(c)!=sc.canonical(cert):raise ValueError('Transformation certificate mismatch')
    return True

class Reference:
    def __init__(self,g,doc,path):
        validate(g,doc,path);self.g=copy.deepcopy(g);self.params=copy.deepcopy(doc['core']['parameters']);self.reset()
    def reset(self):self.state={k:finite(v) for k,v in self.g['states'].items()}
    def sample(self,x,params):
        x=finite(x);expected={p['id']:p for p in self.params};used={n['ref'] for n in self.g['nodes'] if n['op']=='parameter'}
        if not isinstance(params,dict) or not used<=set(params) or set(params)-set(expected):raise ValueError('Parameter binding mismatch')
        p={}
        for k,v in params.items():
            v=finite(v);spec=expected[k]
            if not spec['min']<=v<=spec['max'] or (spec['kind']=='toggle' and v not in (0,1)):raise ValueError('Parameter range')
            p[k]=v
        vals={}
        for n in self.g['nodes']:
            op=n['op']
            if op=='sample':v=x
            elif op=='const':v=float(n['value'])
            elif op=='state':v=self.state[n['ref']]
            elif op=='parameter':v=p[n['ref']]
            else:v=OPS[op](*(vals[a] for a in n['args']))
            vals[n['id']]=v
        self.state={k:vals[v] for k,v in self.g['updates'].items()}
        return vals[self.g['output']]
    def block(self,samples,parameters):
        # Offline reference only; commit the whole block or restore initial state.
        initial=self.state.copy()
        try:return [self.sample(x,p) for x,p in zip(samples,parameters,strict=True)]
        except Exception:
            self.state=initial
            raise

def native_source(g,doc,path):
    validate(g,doc,path);states=sorted(g['states']);params=sorted({n['ref'] for n in g['nodes'] if n['op']=='parameter'});ids={n['id']:f'v{i}' for i,n in enumerate(g['nodes'])}
    lines=['// Generated reference kernel; not the SkellNative production ABI.','#include <limits>','#include <cstddef>','static_assert(sizeof(double)==8 && std::numeric_limits<double>::is_iec559);','extern "C" void skell_reset(double* s) noexcept {','    (void)s;']
    for i,k in enumerate(states):lines.append(f'    s[{i}] = {float(g["states"][k]).hex()};')
    lines.extend(['}','extern "C" double skell_process(double x, const double* p, double* s) noexcept {','    (void)x; (void)p; (void)s;'])
    for n in g['nodes']:
        op=n['op'];i=ids[n['id']]
        if op=='sample':e='x'
        elif op=='const':e=float(n['value']).hex()
        elif op=='parameter':e=f'p[{params.index(n["ref"])}]'
        elif op=='state':e=f's[{states.index(n["ref"])}]'
        else:a,b=[ids[k] for k in n['args']];e=f'{a} '+{'add':'+','sub':'-','mul':'*'}[op]+f' {b}'
        lines.append(f'    [[maybe_unused]] const double {i} = {e};')
    for i,k in enumerate(states):lines.append(f'    s[{i}] = {ids[g["updates"][k]]};')
    lines.extend(['    return '+ids[g['output']]+';','}'])
    return '\n'.join(lines)+'\n',{'graph_sha256':sc.sha(g),'core_sha256':g['core_sha256'],'parameter_order':params,'state_order':states,'state_bytes':8*len(states),'compiler_policy':'IEEE binary64, fixed round-to-nearest, no fast-math/FMA/FTZ, no observable FP traps or flags; caller supplies nonaliasing arrays and valid parameter ranges','production_native_abi':False}
