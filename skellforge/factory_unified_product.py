"""Unified graph product contract, native automation/state bridge and DEV export.

This is a native host ABI, NOT a VST3 module. No external dependencies or
network downloads. Structural optimization finishes before product identity
is frozen. Existing graph, signal and spectral capsules remain unchanged.
"""
from __future__ import annotations
from dataclasses import asdict
import hashlib
import json
import math
from pathlib import Path
import struct
import uuid
import zlib
import zipfile
from .factory_identity import canonical_uuid,class_ids,parameter_id
from .factory_unified_dsp import Stage,compile_graph,design_graph,battle_graph,emit as emit_graph

def digest(b):return hashlib.sha256(b).hexdigest()
def json_bytes(obj):return json.dumps(obj,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def normalized(v):return type(v) in (int,float) and math.isfinite(v) and 0<=v<=1

class Product:
    def __init__(self,stages,product=None):
        self.product=canonical_uuid(product or str(uuid.uuid4()))
        self.graph=compile_graph(stages)
        self.spec={'schema':1,'product_uuid':self.product,'stages':json.loads(json_bytes([asdict(s) for s in self.graph['stages']]))}
        params=[]
        for c in self.graph['controls']:
            key=c['key'];pid=parameter_id(self.product,'unified--'+key)
            params.append({'key':key,'id':pid,'stage':c['stage'],'slot':c['slot'],
                           'label':c['stage'].replace('_',' ').title()+' '+('Mix' if c['slot']==4 else 'P'+str(c['slot'])),
                           'minimum':0.,'maximum':1.,'default':c['default'],'unit':'ratio'})
        if any(not p['id'] for p in params) or len({p['id'] for p in params})!=len(params):raise ValueError('Control identity collision')
        p,c=class_ids(self.product,'unified-graph-dev')
        self.manifest={'schema':1,'product_uuid':self.product,'variant':'unified-graph-dev',
                       'processor_fuid':p,'controller_fuid':c,'graph_sha256':self.graph['sha256'],
                       'latency_samples':self.graph['latency_samples'],'parameters':params,
                       'host_state_bytes':32+8*len(params)}
        self.manifest['state_fingerprint']=digest(json_bytes(self.manifest))
        self.values={p['id']:float(p['default']) for p in params}
    @property
    def prompt(self):
        return 'Unified graph: '+' → '.join(s.key+' ('+s.kind+')' for s in self.graph['stages'])
    def snapshot(self):
        obj=Product(self.graph['stages'],self.product)
        obj.restore(self.preset())
        return obj
    def export_instant(self,path):
        with Path(path).open('xb') as stream:stream.write(self.instant_pack())
        return Path(path)
    @classmethod
    def from_description(cls,description,product=None):
        return cls(design_graph(description)['stages'],product)
    def set(self,pid,value):
        if pid not in self.values or not normalized(value):raise ValueError('Invalid parameter')
        self.values[pid]=float(value)
    def preset(self):
        return bytes.fromhex(self.manifest['state_fingerprint'])+struct.pack('<'+'d'*len(self.values),*self.values.values())
    def restore(self,state):
        if len(state)!=self.manifest['host_state_bytes'] or state[:32]!=bytes.fromhex(self.manifest['state_fingerprint']):
            raise ValueError('Product state incompatible')
        values=struct.unpack('<'+'d'*len(self.values),state[32:])
        if not all(normalized(v) for v in values):raise ValueError('Invalid product state')
        self.values.update(zip(self.values,values))
    def capsule(self):
        # Ordered parameters map directly to graph stage/slot; CRC is integrity,
        # not authenticity. Product identity is frozen in the fingerprint.
        graph=self.graph['capsule'];params=self.manifest['parameters']
        data=struct.pack('<8sII32s',b'SKFUP001',len(graph),len(params),
                         bytes.fromhex(self.manifest['state_fingerprint']))
        data+=b''.join(struct.pack('<Id',p['id'],self.values[p['id']]) for p in params)+graph
        return data+struct.pack('<I',zlib.crc32(data)&0xffffffff)
    def instant_pack(self):
        # VST3 registration envelope, separate from the native product ABI.
        # Initial adapter editor supports at most four five-control stages.
        if len(self.graph['stages'])>4:raise ValueError('Unified Instant editor supports at most four stages')
        payload=self.capsule()
        data=struct.pack('<8sII16s16s16s32s',b'SKFGUP01',96+len(payload)+4,len(self.graph['stages']),
                         uuid.UUID(self.product).bytes,bytes.fromhex(self.manifest['processor_fuid']),
                         bytes.fromhex(self.manifest['controller_fuid']),
                         bytes.fromhex(self.manifest['state_fingerprint']))+payload
        return data+struct.pack('<I',zlib.crc32(data)&0xffffffff)
    def export(self,path):
        # Source project only; do not claim a DLL or VST3 was built.
        entries={'project.json':json_bytes(self.spec),'manifest.json':json_bytes(self.manifest),
                 'preset.bin':self.preset(),'product.skellgraph':self.capsule()}
        with zipfile.ZipFile(path,'x',zipfile.ZIP_DEFLATED) as z:
            for name,b in entries.items():z.writestr(name,b)
        return Path(path)
    @classmethod
    def open(cls,path):
        if Path(path).stat().st_size>262144:raise ValueError('Oversize product project')
        with zipfile.ZipFile(path) as z:
            expected={'project.json','manifest.json','preset.bin','product.skellgraph'}
            if len(z.namelist())!=4 or set(z.namelist())!=expected:raise ValueError('Unexpected project entries')
            def read(name,limit):
                if z.getinfo(name).file_size>limit:raise ValueError('Oversize field')
                return z.read(name)
            spec=json.loads(read('project.json',100000))
            if set(spec)!={'schema','product_uuid','stages'} or spec['schema']!=1:raise ValueError('Unsupported project')
            obj=cls([Stage(**s) for s in spec['stages']],spec['product_uuid'])
            if obj.manifest!=json.loads(read('manifest.json',32768)):raise ValueError('Contract mismatch')
            obj.restore(read('preset.bin',352))
            if obj.capsule()!=read('product.skellgraph',20000):raise ValueError('Capsule mismatch')
            return obj

def develop(description,render,train,holdout,*,max_latency_ms,product=None):
    """End-to-end research pipeline: compile, battle, freeze winning identity.
    render executes bare graph capsules; independent qualification is required
    for the frozen product as well. No release claim from synthetic tests.
    """
    graph=design_graph(description)
    report=battle_graph(render,graph['stages'],train,holdout,max_latency_ms=max_latency_ms)
    return Product(report['accepted']['stages'],product),report

BRIDGE=r'''
namespace product {
struct Event{std::uint32_t offset,id;double value;};
struct Handle{
    void* graph=nullptr;
    unsigned count=0,capacity=0;
    std::array<std::uint32_t,40> ids{};
    std::array<double,40> values{};
    std::array<unsigned char,32> fingerprint{};
    ~Handle(){forge_graph_destroy(graph);}
};
bool valid(double v)noexcept{return std::isfinite(v)&&v>=0.&&v<=1.;}
int index(const Handle& h,unsigned id)noexcept{for(unsigned i=0;i<h.count;++i)if(h.ids[i]==id)return int(i);return -1;}
void write64(unsigned char* dst,double v)noexcept{
    std::uint64_t u;std::memcpy(&u,&v,8);for(unsigned i=0;i<8;++i)dst[i]=static_cast<unsigned char>(u>>(8*i));
}
void set(Handle& h,unsigned i,double v)noexcept{forge_graph_set(h.graph,i/5,i%5,v);h.values[i]=v;}
template<class T> int span(Handle& h,const T*const* in,T*const* out,std::size_t a,std::size_t b)noexcept{
    if(a==b)return 1;
    const T* src[2]={in[0]+a,in[1]+a};T* dst[2]={out[0]+a,out[1]+a};
    if constexpr(std::is_same_v<T,float>)return forge_graph_process32(h.graph,src,dst,b-a);
    else return forge_graph_process64(h.graph,src,dst,b-a);
}
template<class T> int render(void* p,const T*const* in,T*const* out,std::size_t n,const Event* e,unsigned k)noexcept{
    if(!p||k>4096||(!e&&k))return 0;
    auto& h=*static_cast<Handle*>(p);
    if(n>h.capacity||(n&&(!in||!out||!in[0]||!in[1]||!out[0]||!out[1]||
       out[0]==out[1]||out[0]==in[1]||out[1]==in[0])))return 0;
    unsigned last=0;
    for(unsigned i=0;i<k;++i){
        if(e[i].offset<last||e[i].offset>n||!valid(e[i].value)||index(h,e[i].id)<0)return 0;
        last=e[i].offset;
    }
    std::size_t a=0;
    for(unsigned i=0;i<k;++i){
        if(!span(h,in,out,a,e[i].offset))return 0;
        a=e[i].offset;set(h,unsigned(index(h,e[i].id)),e[i].value);
    }
    return span(h,in,out,a,n);
}
}
extern "C" void* forge_product_create(double rate,unsigned capacity,const unsigned char* p,std::size_t n)noexcept{
    using namespace product;
    if(!p||n<48+60+16+4||n>20000||std::memcmp(p,"SKFUP001",8)||crc(p,n-4)!=u32(p+n-4))return nullptr;
    const unsigned bytes=u32(p+8),count=u32(p+12);
    if(!count||count>40||count%5||bytes<16||std::size_t(bytes)+48+12*count+4!=n)return nullptr;
    const auto* graph=p+48+12*count;
    if(std::memcmp(graph,"SKFUG001",8)||u32(graph+8)!=count/5)return nullptr;
    std::unique_ptr<Handle> h(new(std::nothrow)Handle);if(!h)return nullptr;
    h->count=count;h->capacity=capacity;
    std::memcpy(h->fingerprint.data(),p+16,32);
    if(std::all_of(h->fingerprint.begin(),h->fingerprint.end(),[](auto v){return v==0;}))return nullptr;
    for(unsigned i=0;i<count;++i){
        const auto id=u32(p+48+12*i);const auto v=f64(p+52+12*i);
        if(!id||index(*h,id)>=0||!valid(v))return nullptr;
        h->ids[i]=id;h->values[i]=v;
    }
    h->graph=forge_graph_create(rate,capacity,graph,bytes);if(!h->graph)return nullptr;
    for(unsigned i=0;i<count;++i)set(*h,i,h->values[i]);
    return h.release();
}
extern "C" void forge_product_destroy(void* p)noexcept{delete static_cast<product::Handle*>(p);}
extern "C" unsigned forge_product_latency(void* p)noexcept{return p?forge_graph_latency(static_cast<product::Handle*>(p)->graph):0;}
extern "C" unsigned forge_product_state_size(void* p)noexcept{return p?32+8*static_cast<product::Handle*>(p)->count:0;}
extern "C" int forge_product_get_state(void* p,unsigned char* dst,std::size_t n)noexcept{
    if(!p||!dst||n!=forge_product_state_size(p))return 0;
    auto& h=*static_cast<product::Handle*>(p);std::memcpy(dst,h.fingerprint.data(),32);
    for(unsigned i=0;i<h.count;++i)product::write64(dst+32+8*i,h.values[i]);return 1;
}
extern "C" int forge_product_set_state(void* p,const unsigned char* src,std::size_t n)noexcept{
    if(!p||!src||n!=forge_product_state_size(p))return 0;
    auto& h=*static_cast<product::Handle*>(p);
    if(std::memcmp(src,h.fingerprint.data(),32))return 0;
    for(unsigned i=0;i<h.count;++i)if(!product::valid(f64(src+32+8*i)))return 0;
    for(unsigned i=0;i<h.count;++i)product::set(h,i,f64(src+32+8*i));
    return 1;
}
extern "C" int forge_product_process32(void* p,const float*const* i,float*const* o,std::size_t n,const product::Event* e,unsigned k)noexcept{return product::render(p,i,o,n,e,k);}
extern "C" int forge_product_process64(void* p,const double*const* i,double*const* o,std::size_t n,const product::Event* e,unsigned k)noexcept{return product::render(p,i,o,n,e,k);}
'''
def emit(folder):
    p=Path(folder);emit_graph(p)
    cpp=p/'unified.cpp'
    cpp.write_text(cpp.read_text(encoding='utf-8')+'\n#include <type_traits>\n'+BRIDGE,encoding='utf-8')
    exports=p/'unified.def'
    with exports.open('a',encoding='ascii') as f:
        for s in ('create','destroy','latency','state_size','get_state','set_state','process32','process64'):
            f.write('    forge_product_'+s+'\n')

def emit_adapter(folder):
    """Generate static host bridge source with isolated legacy signal symbols."""
    p=Path(folder);emit(p)
    cpp=p/'unified.cpp'
    symbols=('create_at_rate','create','destroy','set','process32','process64','read_state')
    prefix=''.join('#define forge_signal_'+s+' forge_unified_signal_'+s+'\n' for s in symbols)
    cpp.write_text(prefix+cpp.read_text(encoding='utf-8'),encoding='utf-8')
    (p/'ForgeUnifiedProduct.h').write_text('''#pragma once
#include <cstddef>
#include <cstdint>
extern "C" {
struct ForgeProductEvent {std::uint32_t offset,id;double value;};
void* forge_product_create(double,unsigned,const unsigned char*,std::size_t) noexcept;
void forge_product_destroy(void*) noexcept;
unsigned forge_product_latency(void*) noexcept;
int forge_product_process32(void*,const float*const*,float*const*,std::size_t,const ForgeProductEvent*,unsigned) noexcept;
int forge_product_process64(void*,const double*const*,double*const*,std::size_t,const ForgeProductEvent*,unsigned) noexcept;
}
''',encoding='utf-8')

if __name__=='__main__':
    import sys
    emit_adapter(sys.argv[1])
