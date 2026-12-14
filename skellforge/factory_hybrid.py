"""Compose independently generated research kernels and pinned production-derived DSP.

This is a portable, bounded stereo serial compiler. Original algorithms retain
immutable creation settings. Reused controls are serialized span-boundary
updates. No production VST3 or hot swapping is implied.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import pathlib
import re

from .factory_identity import canonical_uuid, class_ids
from .factory_v2 import token
from .factory_core_chain import generate as core_generate, CORE_REV, FLANG_REV
from .factory_lab import generate as lab_generate
from .factory_temporal import generate as temporal_generate, FAMILIES
from .factory_project import load
from .factory_live import generate as live_generate

def scoped(source,prefix,old):
    # These are reviewed generated sources, not arbitrary C++. Keep all
    # includes at global scope; isolate every C++ class/helper/config in a
    # distinct namespace so mixed candidates cannot violate ODR.
    lines=source.splitlines()
    includes=[x for x in lines if x.startswith('#include ')]
    body='\n'.join(x for x in lines if not x.startswith('#include '))
    for suffix in ('create','destroy','process32','process64','set','latency'):
        body=re.sub(r'\b'+old+'_'+suffix+r'\b',prefix+'_'+suffix,body)
    return '\n'.join(includes)+'\nnamespace '+prefix+' {\n'+body+'\n}\n'

def generate(spec):
    if not isinstance(spec,dict) or set(spec)!={'schema','product_uuid','variant','chain'} or type(spec['schema']) is not int or spec['schema']!=1:
        raise ValueError('Expected hybrid chain schema 1')
    product=canonical_uuid(spec['product_uuid'])
    variant=token(spec['variant'])
    chain=spec['chain']
    if not isinstance(chain,list) or not 1<=len(chain)<=12:
        raise ValueError('Hybrid chain requires 1..12 stereo components')
    names=set(); groups=[]; canonical=[]
    for n in chain:
        if not isinstance(n,dict) or n.get('source') not in ('reuse','original','original-live'):
            raise ValueError('Component must explicitly choose reuse or original')
        expected={'id','source','kind','values'}|({'candidate'} if n['source']!='reuse' else set())
        if set(n)!=expected or not isinstance(n['values'],dict):
            raise ValueError('Invalid component fields')
        name=token(n['id']);kind=token(n['kind'])
        if name in names:raise ValueError('Duplicate component ID')
        names.add(name)
        if n['source']=='original' and n['candidate']=='skellcore':
            raise ValueError('Existing core comparator must use reuse strategy')
        canonical.append(dict(n))
        if n['source']=='reuse':
            entry={'id':name,'kind':kind,'values':n['values']}
            if groups and groups[-1][0]=='reuse' and len(groups[-1][1])<8:
                groups[-1][1].append(entry)
            else:groups.append(('reuse',[entry]))
        else:groups.append((n['source'],dict(n)))
    if sum(n['kind']=='pitch' for n in chain)>1:
        raise ValueError('Only one pitch stage is supported')
    files={};stages=[];parameters=[];creation=[];declarations=[];creates=[];destroys=[];latencies=[];dispatch=[];calls={32:[],64:[]}
    seen=set()
    for i,(origin,entry) in enumerate(groups):
        prefix=f'forge_stage_{i:02d}'
        if origin in ('reuse','original-live'):
            if origin=='reuse':src,m=core_generate({'schema':1,'product_uuid':product,'variant':variant,'chain':entry})
            else:src,m=live_generate(product,entry)
            old='forge_core'
            for p in m['parameters']:
                if p['id'] in seen:raise ValueError('Cross-stage parameter collision')
                seen.add(p['id']);parameters.append(p)
                dispatch.append(f'case {p["id"]}u: return {prefix}_set(s.states[{i}],id,v);')
            creation.extend(m['creation_settings'])
            declarations.extend([f'int {prefix}_set(void*,std::uint32_t,double) noexcept;',
                                 f'unsigned {prefix}_latency(void*) noexcept;'])
            latencies.append(f'{prefix}_latency(s.states[{i}])')
        else:
            if entry['kind']=='pitch':
                raise ValueError('Research pitch has variable delay; not qualified for hybrid PDC')
            emitter=temporal_generate if entry['kind'] in FAMILIES else lab_generate
            src,m=emitter(entry['kind'],entry['candidate'],entry['values'])
            old='lab'
            creation.extend({'key':entry['id']+'--'+k,'value':v,'origin':'original-fixed'} for k,v in m['settings'].items())
        name=prefix+'.cpp';files[name]=scoped(src,prefix,old)
        stages.append({'index':i,'source':origin,'components':[n['id'] for n in entry] if origin=='reuse' else [entry['id']],
                       'file':name,'sha256':hashlib.sha256(files[name].encode()).hexdigest(),'contract':m})
        declarations.extend([f'void* {prefix}_create(double) noexcept;',f'void {prefix}_destroy(void*) noexcept;'])
        creates.append(f's->states[{i}]={prefix}_create(rate);if(!s->states[{i}])return nullptr;')
        destroys.append(f'if(states[{i}]){prefix}_destroy(states[{i}]);')
        for bits,T in ((32,'float'),(64,'double')):
            declarations.append(f'int {prefix}_process{bits}(void*,const {T}* const*,{T}* const*,std::size_t) noexcept;')
            calls[bits].append(f'if(!{prefix}_process{bits}(s.states[{i}],source,out,n))return 0;source=next;')
    if len(parameters)>64:raise ValueError('Too many live parameters')
    runtime='#include <array>\n#include <cstddef>\n#include <cstdint>\n#include <cmath>\n#include <memory>\n#include <new>\nextern "C" {\n'+'\n'.join(declarations)+'\n}\n'
    runtime+=f'struct HybridState {{std::array<void*,{len(stages)}> states{{}};std::size_t maxFrames=0;\n~HybridState() noexcept {{'+'\n'.join(destroys)+'\n}};\n'
    runtime+=r'''
extern "C" void* forge_hybrid_create(double rate,std::size_t maxFrames) noexcept {
    if(!std::isfinite(rate)||rate<8000.||rate>192000.||!maxFrames||maxFrames>1048576)return nullptr;
    std::unique_ptr<HybridState> s(new(std::nothrow) HybridState);
    if(!s)return nullptr;
    s->maxFrames=maxFrames;
'''+ '\n'.join(creates)+'\nreturn s.release();}\n'
    runtime+='extern "C" void forge_hybrid_destroy(void* p) noexcept {delete static_cast<HybridState*>(p);}\n'
    runtime+='extern "C" unsigned forge_hybrid_latency(void* p) noexcept {if(!p)return 0;auto& s=*static_cast<HybridState*>(p);(void)s;return '+('+'.join(latencies) or '0u')+';}\n'
    runtime+='extern "C" int forge_hybrid_set(void* p,std::uint32_t id,double v) noexcept {if(!p||!std::isfinite(v))return 0;auto& s=*static_cast<HybridState*>(p);(void)s;switch(id){\n'+'\n'.join(dispatch)+'\ndefault:return 0;}}\n'
    for bits,T in ((32,'float'),(64,'double')):
        runtime+=f'''
extern "C" int forge_hybrid_process{bits}(void* p,const {T}* const* in,{T}* const* out,std::size_t n) noexcept {{
    if(!p)return 0;
    auto& s=*static_cast<HybridState*>(p);
    if(n>s.maxFrames)return 0;
    if(!n)return 1;
    if(!in||!out||!in[0]||!in[1]||!out[0]||!out[1]||out[0]==out[1]||
       out[0]==in[1]||out[1]==in[0])return 0;
    const {T}* next[]={{out[0],out[1]}};
    const {T}* const* source=in;
'''+ '\n'.join(calls[bits])+'\nreturn 1;}\n'
    files['hybrid.cpp']=runtime
    proc,ctrl=class_ids(product,variant)
    manifest={'schema':1,'source_kind':'hybrid_generated_serial','product_uuid':product,'variant':variant,
              'processor_fuid':proc,'controller_fuid':ctrl,'chain':canonical,'stages':stages,
              'parameters':parameters,'creation_settings':creation,'channels':2,
              'skellcore_revision':CORE_REV,'skellflang_revision':FLANG_REV,
              'runtime_sha256':hashlib.sha256(runtime.encode()).hexdigest(),
              'supported_rates':[8000,192000],
              'latency':'sum of declared integer backend delays; original ADAA has fractional phase coloration',
              'state_automation_verified':False,'vst3_export_verified':False,'release_qualified':False}
    return files,manifest

def export(spec,out):
    files,manifest=generate(spec)
    out.mkdir()
    for name,source in files.items():(out/name).write_text(source,encoding='utf-8',newline='\n')
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    return manifest

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--spec',type=pathlib.Path,required=True)
    p.add_argument('--out',type=pathlib.Path,required=True)
    a=p.parse_args()
    try:export(load(a.spec),a.out)
    except (ValueError,TypeError,KeyError,OSError) as e:p.error(str(e))
    return 0

if __name__=='__main__':raise SystemExit(main())
