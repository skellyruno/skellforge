"""Opt-in generated parameter/DSP runtime. Host wrappers are a separate gate."""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib

from .factory_dsp import lower
from .factory_identity import canonical_uuid, descriptors, initial_manifest
from .factory_prompt import parse


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError('Interactive lowering requires the reviewed fixed DSP ABI')
    return source.replace(old, new, 1)


def generate(prompt, product, variant='native-dev'):
    product = canonical_uuid(product)
    nodes, edges, values = parse(prompt)
    params, _ = descriptors(product, nodes, edges, values)
    manifest = initial_manifest(prompt, product, variant)
    return _generate(nodes, edges, values, params, manifest)


def _generate(nodes, edges, values, params, manifest, symbols=None):
    # Explicit graph projects lower stable external keys to compiler-safe symbols.
    # Existing prompt API uses the original symbols and remains byte-compatible.
    count = len(params)
    if not 1 <= count <= 32:
        raise ValueError('Interactive graph requires 1..32 adjustable controls')
    channels = nodes[0].channels
    contract = {k: manifest[k] for k in ('schema', 'product_uuid', 'graph', 'parameters', 'retired')}
    fingerprint = hashlib.sha256(json.dumps(contract, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).digest()
    # Stable descriptor ordering is shared by state, metadata and generated DSP.
    defaults = ','.join(repr(p.normalize(p.default)) for p in params)
    source = lower(nodes, edges, values)
    source = replace_once(source, 'struct State {', f'struct State {{\ndouble rate_;\ndouble normalized[{count}] = {{{defaults}}};')
    source = replace_once(source, 'explicit State(double rate) noexcept {', 'explicit State(double rate) noexcept : rate_(rate) {')
    ids = ','.join(str(p.id)+'u' for p in params)
    cases = []
    for i, p in enumerate(params):
        k = symbols[p.key] if symbols is not None else p.key
        if p.kind == 'lowpass':
            physical = f'(n=={p.normalize(p.default)!r}?{float(p.default)!r}:n==0.0?{p.minimum!r}:n==1.0?{p.maximum!r}:{p.minimum!r}*std::pow({p.maximum/p.minimum!r},n))'
            setup = f's.p_{k} = -std::expm1(-6.283185307179586 * std::min({physical}, s.rate_*0.49)/s.rate_);'
        else:
            physical = f'(n=={p.normalize(p.default)!r}?{float(p.default)!r}:n==0.0?{p.minimum!r}:n==1.0?{p.maximum!r}:{p.minimum!r}+({p.maximum-p.minimum!r})*n)'
            if p.kind == 'gain':
                setup = f's.p_{k} = std::pow(10.0, {physical}/20.0);'
            else:
                setup = f's.p_{k} = {physical}; s.norm_{k}=std::tanh(s.p_{k});'
        cases.append(f'case {i}: {setup} break;')
    # No ABI change to the fixed generator. Interactive exports explicitly
    # accept ordered step events, not implicit host ramp interpolation.
    source += '\n#include <cstdint>\n#include <cstring>\n'
    source += f'constexpr unsigned paramCount={count};\nconstexpr unsigned channelCount={channels};\n'
    source += f'static constexpr std::uint32_t ids[] = {{{ids}}};\n'
    source += 'static constexpr unsigned char fingerprint[] = {'+','.join(str(b) for b in fingerprint)+'};\n'
    source += 'static int indexOf(std::uint32_t id) noexcept { for(unsigned i=0;i<paramCount;++i) if(ids[i]==id) return static_cast<int>(i); return -1; }\n'
    source += 'static bool valid(double n) noexcept { return std::isfinite(n)&&n>=0&&n<=1; }\n'
    source += 'static void apply(State& s,unsigned i,double n) noexcept {\nif(s.normalized[i]==n) return;\ns.normalized[i]=n;\nswitch(i){\n'+'\n'.join(cases)+'\n}}\n'
    source += r'''
extern "C" {
struct ForgeEvent { std::uint32_t offset; std::uint32_t id; double value; };
unsigned forge_parameter_count() noexcept { return paramCount; }
std::uint32_t forge_parameter_id(unsigned index) noexcept { return index<paramCount?ids[index]:0; }
int forge_parameter_get(void* ptr,std::uint32_t id,double* out) noexcept {
    const int i=indexOf(id);
    if(!ptr||!out||i<0) return 0;
    *out=static_cast<State*>(ptr)->normalized[i]; return 1;
}
}
// Validate the full event list and buffers before touching audio or state.
// Equal offsets use supplied order; offset==frames updates the next block.
// Bound worst-case event work. Caller must serialize access to each instance.
template<class T> static int automated(void* ptr,const T* const* in,T* const* out,
      unsigned channels,std::size_t frames,const ForgeEvent* events,unsigned count) noexcept {
    if(!ptr||channels!=channelCount||frames>1048576||count>4096||(!events&&count)) return 0;
    if(frames) {
        if(!in||!out) return 0;
        for(unsigned c=0;c<channels;++c) {
            if(!in[c]||!out[c]) return 0;
            for(unsigned d=0;d<channels;++d) if(c!=d&&(out[c]==out[d]||out[c]==in[d])) return 0;
        }
    }
    std::uint32_t last=0;
    for(unsigned j=0;j<count;++j) {
        const auto& e=events[j];
        if(e.offset<last||e.offset>frames||indexOf(e.id)<0||!valid(e.value)) return 0;
        last=e.offset;
    }
    auto& s=*static_cast<State*>(ptr);
    unsigned j=0;
    // Process contiguous spans: no event checks inside the per-sample kernel.
    std::size_t cursor=0;
    while(cursor<frames||j<count) {
        while(j<count&&events[j].offset==cursor) {
            apply(s,static_cast<unsigned>(indexOf(events[j].id)),events[j].value); ++j;
        }
        const std::size_t end=j<count?events[j].offset:frames;
        for(unsigned c=0;c<channels;++c) for(std::size_t f=cursor;f<end;++f) {
            const double value=tick(s,c,static_cast<double>(in[c][f]));
            out[c][f]=std::abs(value)>static_cast<double>(std::numeric_limits<T>::max())?T(0):static_cast<T>(value);
        }
        cursor=end;
    }
    return 1;
}
extern "C" int forge_automate32(void* p,const float* const* i,float* const* o,unsigned n,std::size_t f,const ForgeEvent* e,unsigned k) noexcept { return automated(p,i,o,n,f,e,k); }
extern "C" int forge_automate64(void* p,const double* const* i,double* const* o,unsigned n,std::size_t f,const ForgeEvent* e,unsigned k) noexcept { return automated(p,i,o,n,f,e,k); }
// Portable preset state: exact contract fingerprint and IEEE-754 little-endian
// normalized values. No filter history. Restore only while processing stopped.
static_assert(sizeof(double)==8 && std::numeric_limits<double>::is_iec559);
constexpr std::size_t stateSize=32+8*paramCount;
extern "C" std::size_t forge_state_size() noexcept { return stateSize; }
extern "C" int forge_state_save(void* p,unsigned char* dst,std::size_t size) noexcept {
    if(!p||!dst||size!=stateSize) return 0;
    const auto& s=*static_cast<State*>(p);
    std::memcpy(dst,fingerprint,32);
    for(unsigned i=0;i<paramCount;++i) {
        std::uint64_t bits=0; std::memcpy(&bits,&s.normalized[i],8);
        for(unsigned b=0;b<8;++b) dst[32+i*8+b]=static_cast<unsigned char>(bits>>(8*b));
    }
    return 1;
}
extern "C" int forge_state_restore(void* p,const unsigned char* src,std::size_t size) noexcept {
    if(!p||!src||size!=stateSize||std::memcmp(src,fingerprint,32)!=0) return 0;
    double vals[paramCount]{};
    for(unsigned i=0;i<paramCount;++i) {
        std::uint64_t bits=0;
        for(unsigned b=0;b<8;++b) bits|=std::uint64_t(src[32+i*8+b])<<(8*b);
        std::memcpy(&vals[i],&bits,8);
        if(!valid(vals[i])) return 0;
    }
    auto& s=*static_cast<State*>(p);
    for(unsigned i=0;i<paramCount;++i) apply(s,i,vals[i]);
    return 1;
}
'''
    manifest.update(runtime_abi='forge-interactive-v1', automation='ordered-step-events',
                    state_format='fingerprint32-ieee754le-v1', state_bytes=32+8*count,
                    state_fingerprint=fingerprint.hex(),
                    ui_controls=[{'parameter_id':p.id,'key':p.key,'widget':'knob','unit':p.unit,
                                  'scale':'log' if p.kind=='lowpass' else 'linear'} for p in params])
    return source, manifest


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prompt',required=True)
    p.add_argument('--product-uuid',required=True)
    p.add_argument('--variant',default='native-dev')
    p.add_argument('--out',type=pathlib.Path,required=True,help='New directory for graph and manifest')
    a=p.parse_args()
    source,manifest=generate(a.prompt,a.product_uuid,a.variant)
    a.out.mkdir()
    (a.out/'graph.cpp').write_text(source,encoding='utf-8',newline='\n')
    (a.out/'manifest.json').write_text(json.dumps(manifest,indent=2,allow_nan=False)+'\n',encoding='utf-8',newline='\n')
    return 0


if __name__=='__main__':
    raise SystemExit(main())
