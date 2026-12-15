"""Restricted certified graph -> actual Rune 2 source and checked block adapter.
The caller invokes a separately pinned SkellLang compiler with --no-opt.
No arbitrary C++ execution or claims about shipping plugin ABI.
"""
from fractions import Fraction
from . import behavioral_ir as bi, domain_runtime as dr, shared_contract as sc


def _literal(value):
    v=float(value)
    # Exact short dyadic literals avoid a decimal round-trip contract with an
    # unqualified parser. Unsupported constants fail closed.
    text=repr(v)
    if 'e' in text or len(text)>16 or Fraction(text)!=Fraction.from_float(v):
        raise ValueError('Rune graph lowering requires exact short dyadic constants')
    if v==0. and text.startswith('-'):raise ValueError('Rune signed zero literal not qualified')
    return text


def lower(g,out,cert,doc,path,*,max_frames=4096):
    bi.verify(g,out,cert,doc,path)
    params=bi.parameter_order(out);states=cert['state_order']
    if len(params)+len(states)>12 or len(states)>8 or len(out['nodes'])>96:
        raise ValueError('Rune graph lowering budget')
    inputs=['sample']+[f'p{i}' for i in range(len(params))]+[f's{i}' for i in range(len(states))]
    decl=', '.join(x+' as number' for x in inputs)
    refs={};body=[]
    for n in out['nodes']:
        op=n['op'];i=n['id'];v='v'+str(len(refs));refs[i]=v
        if op=='sample':expr='sample'
        elif op=='const':expr=_literal(n['value'])
        elif op=='parameter':expr='p'+str(params.index(n['ref']))
        elif op=='state':expr='s'+str(states.index(n['ref']))
        else:
            a,b=(refs[k] for k in n['args']);expr=f"{a} { {'add':'+','sub':'-','mul':'*'}[op] } {b}"
        body.append(f'    skell let {v} = {expr}')
    roots=[('graphout',out['output'])]+[(f'graphstate{i}',out['updates'][k]) for i,k in enumerate(states)]
    rune=['skelly rune 2']
    for name,key in roots:
        rune.extend([f'skell recipe {name} with {decl} yields number',*body,'    skell return '+refs[key],'skell end'])
    rune.extend(['reveal '+name for name,_ in roots]+['awaken'])
    cpp,meta=dr.checked_source(g,out,cert,doc,path,max_frames=max_frames)
    start=cpp.index('extern "C" double skell_process(');end=cpp.index('extern "C" void skell_block(',start)
    declarations=[f'extern "C" double sk_{name}({", ".join(["double"]*len(inputs))});' for name,_ in roots]
    args=', '.join(['x']+[f'p[{i}]' for i in range(len(params))]+[f's[{i}]' for i in range(len(states))])
    impl=['extern "C" double skell_process(double x,const double* p,double* s) noexcept {',' (void)p; (void)s;',f' const double y=sk_graphout({args});']
    impl += [f' const double next{i}=sk_graphstate{i}({args});' for i in range(len(states))]
    impl += [f' s[{i}]=next{i};' for i in range(len(states))]+[' return y;','}']
    cpp=cpp[:start]+'\n'.join(declarations+impl)+'\n'+cpp[end:]
    rune='\n'.join(rune)+'\n'
    return rune,cpp,{**meta,'backend':'actual Rune 2 LLVM scalar lowering; --no-opt required','rune_sha256':sc.sha(rune),'source_graph_sha256':sc.sha(out),'scope':'certified caller-owned block; compiler and ABI qualification required; not a VST3'}
