"""Opt-in exact fusion of consecutive adjustable research stages.

Keep stage states, sanitization and float rounding boundaries. No fusion
across reused or fixed engines; no change to the pinned V16 product.
"""
from __future__ import annotations
import hashlib
import re
from .factory_hybrid_host import generate as reference

def generate(spec):
    files,m=reference(spec)
    groups=[]
    for stage in m['stages']:
        if stage['source']=='original-live':
            if groups and groups[-1][-1]+1==stage['index']:groups[-1].append(stage['index'])
            else:groups.append([stage['index']])
    groups=[g for g in groups if len(g)>1]
    runtime=files['hybrid.cpp'];report=[]
    for group in groups:
        names=[f'forge_stage_{i:02d}' for i in group]
        prefix=f'forge_fused_{group[0]:02d}'
        combined='\n'.join(files.pop(n+'.cpp') for n in names)
        combined+='\n#include <array>\n#include <cstddef>\n'
        combined+=f'''
template<class T> static int {prefix}_run(void* const* states,const T* const* in,T* const* out,std::size_t n)noexcept {{
    if(!states||n>1048576)return 0;
    if(!n)return 1;
    if(!in||!out||!in[0]||!in[1]||!out[0]||!out[1]||out[0]==out[1]||out[0]==in[1]||out[1]==in[0])return 0;
'''
        for i,name in zip(group,names):
            combined+=f'    if(!states[{i}])return 0;\n    auto& s{i}=*static_cast<{name}::State*>(states[{i}]);\n'
        combined+='    for(std::size_t f=0;f<n;++f){\n        T left=in[0][f],right=in[1][f];\n'
        for i,name in zip(group,names):
            combined+=f'        const auto y{i}=s{i}.process({{{name}::clean(left),{name}::clean(right)}});\n        left=static_cast<T>(y{i}[0]);right=static_cast<T>(y{i}[1]);\n'
        combined+='        out[0][f]=left;out[1][f]=right;\n    }\n    return 1;\n}\n'
        for bits,T in ((32,'float'),(64,'double')):
            combined+=f'extern "C" int {prefix}_{bits}(void* const* s,const {T}* const* i,{T}* const* o,std::size_t n)noexcept{{return {prefix}_run(s,i,o,n);}}\n'
            before='\n'.join(f'if(!{name}_process{bits}(s.states[{i}],source,out,n))return 0;source=next;' for i,name in zip(group,names))
            after=f'if(!{prefix}_{bits}(s.states.data(),source,out,n))return 0;source=next;'
            if runtime.count(before)!=1:raise ValueError('Reviewed hybrid dispatch changed')
            runtime=runtime.replace(before,after)
            decl=f'extern "C" int {prefix}_{bits}(void* const*,const {T}* const*,{T}* const*,std::size_t) noexcept;\n'
            runtime=runtime.replace('extern "C" {\n','extern "C" {\n'+decl.removeprefix('extern "C" '),1)
        # Keep logical source identities for preset compatibility. Physical
        # translation-unit fingerprints are independently recorded.
        name=prefix+'.cpp';files[name]=combined
        report.append({'file':name,'stages':group,'sha256':hashlib.sha256(combined.encode()).hexdigest(),
                       'intermediate_plane_roundtrips_removed':2*(len(group)-1)})
    files['hybrid.cpp']=runtime
    m.update(fusion={'schema':1,'groups':report,'preserves_stage_precision':True,'release_qualified':False},
             runtime_sha256=hashlib.sha256(runtime.encode()).hexdigest(),
             compiled_sources={name:hashlib.sha256(src.encode()).hexdigest() for name,src in files.items()})
    return files,m
