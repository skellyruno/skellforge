"""Portable original signal plugin capsule, independent of the built-in effect catalog."""
from __future__ import annotations
import hashlib
import json
import math
import struct
import uuid
import zlib
from .factory_signal_ir import compile_signal,RUNTIME
from .factory_identity import canonical_uuid,class_ids,parameter_id

MAGIC=b'SKFGSG01'
HEADER=struct.Struct('<8sII16s16s16s32s')
PARAMS=struct.Struct('<4I4d4d')
VARIANT='signal-vst3-dev'

class SignalSession:
    def __init__(self,source,product=None,defaults=(.5,.5,.5,.5)):
        product=canonical_uuid(product or str(uuid.uuid4()))
        defaults=tuple(defaults)
        if len(defaults)!=4 or any(type(v) not in (float,int) or not math.isfinite(v) or not 0<=v<=1 for v in defaults):
            raise ValueError('Four finite normalized defaults required')
        program=compile_signal(source)
        ids=[parameter_id(product,'signal--p'+str(i)) for i in range(4)]
        if not all(ids) or len(set(ids))!=4:raise ValueError('Parameter identity collision')
        p,c=class_ids(product,VARIANT)
        params=[{'id':id,'key':'signal--p'+str(i),'label':'P'+str(i),'minimum':0.,'maximum':1.,
                 'default':float(defaults[i]),'normalized_default':float(defaults[i]),'unit':'ratio','logarithmic':False}
                for i,id in enumerate(ids)]
        contract={'schema':1,'product_uuid':product,'variant':VARIANT,'program_sha256':hashlib.sha256(program).hexdigest(),'parameters':params}
        fp=hashlib.sha256(json.dumps(contract,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
        self.prompt='Equation: '+source
        request=[line.removeprefix('# Forge request: ') for line in source.splitlines() if line.startswith('# Forge request: Design: ')]
        if len(request)==1 and len(request[0])<=512:self.prompt=request[0]
        self.report=None
        self.spec={'schema':1,'product_uuid':product,'variant':VARIANT,'source':source,'defaults':list(defaults)}
        self.manifest=dict(contract,processor_fuid=p,controller_fuid=c,host_state_fingerprint=fp,host_state_bytes=64,
                           native_render_verified=False,program_registers=program[8])
        self.program=program
        self.values=dict(zip(ids,map(float,defaults)))
    def set(self,id,value):
        if id not in self.values or type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=1:
            raise ValueError('Invalid signal parameter')
        self.values[id]=float(value)
    def preset(self):
        return bytes.fromhex(self.manifest['host_state_fingerprint'])+struct.pack('<4d',*self.values.values())
    def capsule(self):
        m=self.manifest;p=m['parameters']
        data=HEADER.pack(MAGIC,HEADER.size+PARAMS.size+len(self.program)+4,1,uuid.UUID(m['product_uuid']).bytes,
                         bytes.fromhex(m['processor_fuid']),bytes.fromhex(m['controller_fuid']),bytes.fromhex(m['host_state_fingerprint']))
        data+=PARAMS.pack(*(x['id'] for x in p),*(x['default'] for x in p),*(self.values[x['id']] for x in p))+self.program
        return data+struct.pack('<I',zlib.crc32(data)&0xffffffff)
    def export_instant(self,path):
        from pathlib import Path
        path=Path(path)
        with path.open('xb') as f:f.write(self.capsule())
        return path
    def export(self,path):
        import zipfile
        from pathlib import Path
        path=Path(path)
        with zipfile.ZipFile(path,'x',zipfile.ZIP_DEFLATED) as z:
            z.writestr('signal-session.json',json.dumps(self.spec,indent=2,allow_nan=False))
            z.writestr('manifest.json',json.dumps(self.manifest,indent=2,allow_nan=False))
            z.writestr('studio.forgepreset',self.preset())
            z.writestr('instant.skellgraph',self.capsule())
        return path
    @classmethod
    def open(cls,path):
        import zipfile
        from pathlib import Path
        path=Path(path)
        if path.stat().st_size>200000:raise ValueError('Oversize signal project')
        with zipfile.ZipFile(path) as z:
            names=z.namelist()
            if len(names)!=len(set(names)) or set(names)!={'signal-session.json','manifest.json','studio.forgepreset','instant.skellgraph'}:
                raise ValueError('Unexpected signal project entries')
            def read(name,limit):
                if z.getinfo(name).file_size>limit:raise ValueError('Oversize signal project field')
                return z.read(name)
            spec=json.loads(read('signal-session.json',16384))
            if set(spec)!={'schema','product_uuid','variant','source','defaults'} or spec['schema']!=1 or spec['variant']!=VARIANT:
                raise ValueError('Unsupported signal project')
            session=cls(spec['source'],spec['product_uuid'],spec['defaults'])
            if session.manifest!=json.loads(read('manifest.json',16384)):raise ValueError('Signal contract changed')
            preset=read('studio.forgepreset',64)
            if len(preset)!=64 or preset[:32]!=session.preset()[:32]:raise ValueError('Signal preset mismatch')
            for id,v in zip(session.values,struct.unpack('<4d',preset[32:])):session.set(id,v)
            if read('instant.skellgraph',1352)!=session.capsule():raise ValueError('Signal capsule differs')
            return session
    def snapshot(self):
        s=SignalSession(self.spec['source'],self.spec['product_uuid'],self.spec['defaults'])
        for id,v in self.values.items():s.set(id,v)
        return s

HEADER_CPP=r'''#pragma once
#include <cstddef>
#include <cstdint>
extern "C" {
struct ForgeSignalEvent {std::uint32_t offset,id;double value;};
void* forge_signal_capsule_create(double,std::size_t,const unsigned char*,std::size_t) noexcept;
void forge_signal_capsule_destroy(void*) noexcept;
// Read after a completed process call on its serialized owner; no concurrent render.
int forge_signal_capsule_read_state(void*,unsigned,unsigned,double*) noexcept;
int forge_signal_capsule_process32(void*,const float*const*,float*const*,std::size_t,const ForgeSignalEvent*,unsigned) noexcept;
int forge_signal_capsule_process64(void*,const double*const*,double*const*,std::size_t,const ForgeSignalEvent*,unsigned) noexcept;
}
'''
CAPSULE_CPP=r'''
#include <memory>
#include <type_traits>
#include "ForgeSignalCapsule.h"
namespace signal_capsule {
struct Handle {
    void* program=nullptr;
    std::size_t maxFrames=0;
    std::array<std::uint32_t,4> ids{};
    ~Handle(){forge_signal_destroy(program);}
};
bool nonzero(const unsigned char* p,unsigned n)noexcept{for(unsigned i=0;i<n;++i)if(p[i])return true;return false;}
bool valid(double x)noexcept{return std::isfinite(x)&&x>=0.&&x<=1.;}
int index(const Handle& h,std::uint32_t id)noexcept{for(unsigned i=0;i<4;++i)if(h.ids[i]==id)return int(i);return -1;}
template<class T> int span(Handle& h,const T*const* in,T*const* out,std::size_t a,std::size_t b)noexcept{
    if(a==b)return 1;
    const T* src[]{in[0]+a,in[1]+a};T* dst[]{out[0]+a,out[1]+a};
    if constexpr(std::is_same_v<T,float>)return forge_signal_process32(h.program,src,dst,b-a);
    else return forge_signal_process64(h.program,src,dst,b-a);
}
template<class T> int render(void* p,const T*const* in,T*const* out,std::size_t n,const ForgeSignalEvent* events,unsigned k)noexcept{
    if(!p||k>4096||(!events&&k))return 0;
    auto& h=*static_cast<Handle*>(p);
    if(n>h.maxFrames||(n&&(!in||!out||!in[0]||!in[1]||!out[0]||!out[1]||out[0]==out[1]||out[0]==in[1]||out[1]==in[0])))return 0;
    unsigned last=0;
    for(unsigned i=0;i<k;++i){
        const auto& e=events[i];if(e.offset<last||e.offset>n||!valid(e.value)||index(h,e.id)<0)return 0;
        last=e.offset;
    }
    std::size_t a=0;
    for(unsigned i=0;i<k;++i){
        const auto& e=events[i];
        if(!span(h,in,out,a,e.offset))return 0;
        a=e.offset;forge_signal_set(h.program,static_cast<unsigned>(index(h,e.id)),e.value);
    }
    return span(h,in,out,a,n);
}
}
extern "C" void* forge_signal_capsule_create(double rate,std::size_t frames,const unsigned char* p,std::size_t n)noexcept{
    using namespace signal_capsule;
    constexpr std::size_t prefix=176;
    if(!p||n<prefix+32+4||n>prefix+16+12*96+8||!std::isfinite(rate)||rate<8000.||rate>192000.||
        !frames||frames>1048576||std::memcmp(p,"SKFGSG01",8)||u32(p+8)!=n||u32(p+12)!=1||crc(p,n-4)!=u32(p+n-4))return nullptr;
    if(!nonzero(p+16,16)||!nonzero(p+32,16)||!nonzero(p+48,16)||!nonzero(p+64,32)||std::memcmp(p+32,p+48,16)==0)return nullptr;
    std::unique_ptr<Handle> h(new(std::nothrow)Handle);if(!h)return nullptr;
    h->maxFrames=frames;
    for(unsigned i=0;i<4;++i){
        const auto id=u32(p+96+4*i);const double initial=f64(p+112+8*i),target=f64(p+144+8*i);
        if(!id||index(*h,id)>=0||!valid(initial)||!valid(target))return nullptr;
        h->ids[i]=id;
    }
    h->program=forge_signal_create_at_rate(rate,p+prefix,n-prefix-4);
    if(!h->program)return nullptr;
    for(unsigned i=0;i<4;++i)if(!forge_signal_set(h->program,i,f64(p+144+8*i)))return nullptr;
    return h.release();
}
extern "C" void forge_signal_capsule_destroy(void* p)noexcept{delete static_cast<signal_capsule::Handle*>(p);}
extern "C" int forge_signal_capsule_read_state(void* p,unsigned channel,unsigned slot,double* out)noexcept{
    if(!p)return 0;
    return forge_signal_read_state(static_cast<signal_capsule::Handle*>(p)->program,channel,slot,out);
}
extern "C" int forge_signal_capsule_process32(void* p,const float*const* i,float*const* o,std::size_t n,const ForgeSignalEvent* e,unsigned k)noexcept{return signal_capsule::render(p,i,o,n,e,k);}
extern "C" int forge_signal_capsule_process64(void* p,const double*const* i,double*const* o,std::size_t n,const ForgeSignalEvent* e,unsigned k)noexcept{return signal_capsule::render(p,i,o,n,e,k);}
'''
def emit(folder):
    from pathlib import Path
    folder=Path(folder);folder.mkdir()
    (folder/'signal.cpp').write_text(RUNTIME+CAPSULE_CPP,encoding='utf-8')
    (folder/'ForgeSignalCapsule.h').write_text(HEADER_CPP,encoding='utf-8')
    (folder/'signal.def').write_text('EXPORTS\n'+''.join('    forge_signal_capsule_'+s+'\n' for s in ('create','destroy','process32','process64','read_state')),encoding='ascii')
    (folder/'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.20)\nproject(ForgeSignalCapsule LANGUAGES CXX)\nadd_library(forge-signal SHARED signal.cpp)\ntarget_compile_features(forge-signal PRIVATE cxx_std_17)\nif(MSVC)\n target_sources(forge-signal PRIVATE signal.def)\n target_compile_options(forge-signal PRIVATE /O2 /fp:strict)\n set_property(TARGET forge-signal PROPERTY MSVC_RUNTIME_LIBRARY MultiThreaded)\nelse()\n target_compile_options(forge-signal PRIVATE -O3 -fno-fast-math -ffp-contract=off)\nendif()\n',encoding='utf-8')
if __name__=='__main__':
    import sys
    emit(sys.argv[1])
