"""Portable bounded Instant graph exchange, no executable code in the payload."""
from __future__ import annotations
import math
import struct
import uuid
import zlib

MAGIC=b'SKFGPK01'
HEADER=struct.Struct('<8sII16s16s16s32s')
STAGE=struct.Struct('<II4I4d4d4d')

def encode(manifest,values):
    from .factory_instant import descriptor
    stages=descriptor(manifest)
    params=manifest['parameters']
    if set(values)!={p['id'] for p in params} or any(type(x) not in (int,float) or not math.isfinite(x) or not 0<=x<=1 for x in values.values()):
        raise ValueError('Invalid graph parameter targets')
    identity=[uuid.UUID(manifest['product_uuid']).bytes,bytes.fromhex(manifest['processor_fuid']),bytes.fromhex(manifest['controller_fuid'])]
    fp=bytes.fromhex(manifest['host_state_fingerprint'])
    if any(len(x)!=16 or not any(x) for x in identity) or identity[1]==identity[2] or len(fp)!=32 or not any(fp):
        raise ValueError('Invalid graph identity')
    size=HEADER.size+len(stages)*STAGE.size+4
    data=bytearray(HEADER.pack(MAGIC,size,len(stages),*identity,fp))
    for s in stages:
        n=len(s['ids'])
        pad=lambda a:a+[0]*(4-n)
        data.extend(STAGE.pack(s['kind'],n,*pad(s['ids']),*pad(s['defaults']),*pad(s['normalized']),*pad([values[i] for i in s['ids']])))
    data.extend(struct.pack('<I',zlib.crc32(data)&0xffffffff))
    return bytes(data)

# C++ parser intentionally does not trust Python or a compiler at runtime.
# CRC is an accidental-corruption check, not authentication.
PACK_CPP=r'''
namespace graphpack {
constexpr std::size_t header=96,record=120,limit=header+6*record+4;
static_assert(sizeof(double)==8&&std::numeric_limits<double>::is_iec559);
static std::uint32_t u32(const unsigned char* p)noexcept{
    return std::uint32_t(p[0])|(std::uint32_t(p[1])<<8)|(std::uint32_t(p[2])<<16)|(std::uint32_t(p[3])<<24);
}
static double f64(const unsigned char* p)noexcept{
    std::uint64_t bits=0;for(unsigned i=0;i<8;++i)bits|=std::uint64_t(p[i])<<(8*i);
    double v;std::memcpy(&v,&bits,8);return v;
}
static std::uint32_t crc(const unsigned char* p,std::size_t n)noexcept{
    std::uint32_t c=0xffffffffu;
    for(std::size_t i=0;i<n;++i){c^=p[i];for(unsigned k=0;k<8;++k)c=(c>>1)^(0xedb88320u&(0u-(c&1u)));}
    return c^0xffffffffu;
}
static bool nonzero(const unsigned char* p,std::size_t n)noexcept{
    for(std::size_t i=0;i<n;++i)if(p[i])return true;
    return false;
}
struct Decoded {
    std::array<StageDescriptor,6> stages{};
    std::array<ForgeHybridEvent,24> targets{};
    unsigned stageCount=0,targetCount=0;
};
static bool decode(const unsigned char* p,std::size_t n,Decoded& out)noexcept{
    if(!p||n<header+record+4||n>limit||std::memcmp(p,"SKFGPK01",8)!=0||u32(p+8)!=n)return false;
    const auto count=u32(p+12);
    if(!count||count>6||n!=header+count*record+4||crc(p,n-4)!=u32(p+n-4))return false;
    if(!nonzero(p+16,16)||!nonzero(p+32,16)||!nonzero(p+48,16)||!nonzero(p+64,32)||std::memcmp(p+32,p+48,16)==0)return false;
    out.stageCount=count;
    for(unsigned s=0;s<count;++s){
        const auto* q=p+header+s*record;auto& d=out.stages[s];
        d.kind=u32(q);d.count=u32(q+4);
        if(d.kind>=3||d.count!=counts[d.kind])return false;
        for(unsigned i=0;i<4;++i){
            d.ids[i]=u32(q+8+i*4);d.defaults[i]=f64(q+24+i*8);
            d.normalized[i]=f64(q+56+i*8);const auto target=f64(q+88+i*8);
            if(i>=d.count){
                if(d.ids[i]||d.defaults[i]!=0.||d.normalized[i]!=0.||target!=0.)return false;
                continue;
            }
            if(!d.ids[i]||!valid(d.normalized[i])||!valid(target)||!std::isfinite(d.defaults[i])||
               d.defaults[i]<low[d.kind][i]||d.defaults[i]>high[d.kind][i])return false;
            const double expected=d.kind==0&&i==0?std::log(d.defaults[i]/low[d.kind][i])/std::log(high[d.kind][i]/low[d.kind][i]):
                (d.defaults[i]-low[d.kind][i])/(high[d.kind][i]-low[d.kind][i]);
            if(std::abs(expected-d.normalized[i])>1e-12)return false;
            for(unsigned j=0;j<out.targetCount;++j)if(out.targets[j].id==d.ids[i])return false;
            out.targets[out.targetCount++]={0,d.ids[i],target};
        }
    }
    return true;
}
}
extern "C" void* forge_instant_create_blob(double rate,std::size_t frames,const unsigned char* data,std::size_t bytes)noexcept{
    graphpack::Decoded decoded;
    if(!graphpack::decode(data,bytes,decoded))return nullptr;
    void* p=forge_instant_create(rate,frames,decoded.stages.data(),decoded.stageCount);
    if(!p)return nullptr;
    if(!forge_instant_process64(p,nullptr,nullptr,0,decoded.targets.data(),decoded.targetCount)){
        forge_instant_destroy(p);return nullptr;
    }
    return p;
}
'''
HEADER_CPP=r'''#pragma once
// Build-time shared runtime API. No Python or C++ code in graph packs.
// Prepare/destroy off the audio thread; single serialized processor instance.
// Corresponding in-place planes supported; partial overlap unsupported.
#include <cstddef>
#include <cstdint>
extern "C" {
struct ForgeInstantEvent {std::uint32_t offset,id;double value;};
unsigned forge_instant_abi() noexcept;
void* forge_instant_create_blob(double rate,std::size_t maxFrames,const unsigned char* data,std::size_t bytes) noexcept;
void forge_instant_destroy(void*) noexcept;
int forge_instant_process32(void*,const float*const*,float*const*,std::size_t,const ForgeInstantEvent*,unsigned) noexcept;
int forge_instant_process64(void*,const double*const*,double*const*,std::size_t,const ForgeInstantEvent*,unsigned) noexcept;
}
'''
