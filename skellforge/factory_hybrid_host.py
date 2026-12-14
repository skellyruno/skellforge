"""Prepared host-facing ABI for the hybrid vocal compiler.

Normalizes the actual live controls, validates bounded sample-offset events
before writing audio, serializes parameter targets and reports integer backend
latency. Original research stages retain fixed settings. This is a portable
host adapter, not yet a native VST3 or concurrent state mailbox.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
from .factory_hybrid import generate as hybrid_generate
from .factory_project import load

CPP=r'''
#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#include <new>
extern "C" {
void* forge_hybrid_create(double,std::size_t)noexcept;
void forge_hybrid_destroy(void*)noexcept;
unsigned forge_hybrid_latency(void*)noexcept;
int forge_hybrid_set(void*,std::uint32_t,double)noexcept;
int forge_hybrid_process32(void*,const float* const*,float* const*,std::size_t)noexcept;
int forge_hybrid_process64(void*,const double* const*,double* const*,std::size_t)noexcept;
struct ForgeHybridEvent {std::uint32_t offset,id;double value;};
}
static_assert(sizeof(double)==8&&std::numeric_limits<double>::is_iec559);
using Values=std::array<double,count>;
struct Host {
    void* engine=nullptr;std::size_t frames=0;Values values{};
    ~Host()noexcept{forge_hybrid_destroy(engine);}
};
inline bool valid(double n)noexcept{return std::isfinite(n)&&n>=0.&&n<=1.;}
inline int indexOf(std::uint32_t id)noexcept{
    for(unsigned i=0;i<count;++i)if(controls[i].id==id)return static_cast<int>(i);
    return -1;
}
inline double plain(unsigned i,double n)noexcept{
    const auto& p=controls[i];
    if(n==p.normalized)return p.initial;
    if(n==0.)return p.lo;if(n==1.)return p.hi;
    return p.logarithmic?p.lo*std::pow(p.hi/p.lo,n):p.lo+(p.hi-p.lo)*n;
}
inline bool apply(Host& h,unsigned i,double value)noexcept{
    if(h.values[i]==value)return true;
    if(!forge_hybrid_set(h.engine,controls[i].id,plain(i,value)))return false;
    h.values[i]=value;return true;
}
extern "C" void* forge_host_create(double rate,std::size_t frames)noexcept{
    auto* h=new(std::nothrow)Host;
    if(!h)return nullptr;
    h->engine=forge_hybrid_create(rate,frames);h->frames=frames;
    if(!h->engine){delete h;return nullptr;}
    for(unsigned i=0;i<count;++i)h->values[i]=controls[i].normalized;
    return h;
}
extern "C" void forge_host_destroy(void* p)noexcept{delete static_cast<Host*>(p);}
extern "C" unsigned forge_host_latency(void* p)noexcept{
    return p?forge_hybrid_latency(static_cast<Host*>(p)->engine):0u;
}
extern "C" unsigned forge_host_parameter_count()noexcept{return count;}
extern "C" std::uint32_t forge_host_parameter_id(unsigned i)noexcept{return i<count?controls[i].id:0u;}
extern "C" int forge_host_parameter_get(void* p,std::uint32_t id,double* out)noexcept{
    const int i=indexOf(id);if(!p||i<0||!out)return 0;
    *out=static_cast<Host*>(p)->values[static_cast<unsigned>(i)];return 1;
}
template<class T> int span(Host& h,const T* const* in,T* const* out,std::size_t begin,std::size_t end)noexcept{
    if(begin==end)return 1;
    const T* a[]{in[0]+begin,in[1]+begin};T* b[]{out[0]+begin,out[1]+begin};
    if constexpr(sizeof(T)==sizeof(float))return forge_hybrid_process32(h.engine,a,b,end-begin);
    else return forge_hybrid_process64(h.engine,a,b,end-begin);
}
template<class T> int automated(void* p,const T* const* in,T* const* out,std::size_t n,const ForgeHybridEvent* e,unsigned k)noexcept{
    if(!p||k>4096||(!e&&k))return 0;
    auto& h=*static_cast<Host*>(p);
    if(n>h.frames)return 0;
    if(n&&(!in||!out||!in[0]||!in[1]||!out[0]||!out[1]||out[0]==out[1]||out[0]==in[1]||out[1]==in[0]))return 0;
    std::uint32_t last=0;
    for(unsigned i=0;i<k;++i){
        if(e[i].offset<last||e[i].offset>n||indexOf(e[i].id)<0||!valid(e[i].value))return 0;
        last=e[i].offset;
    }
    std::size_t pos=0;
    for(unsigned i=0;i<k;++i){
        if(!span(h,in,out,pos,e[i].offset))return 0;
        pos=e[i].offset;
        if(!apply(h,static_cast<unsigned>(indexOf(e[i].id)),e[i].value))return 0;
    }
    return span(h,in,out,pos,n);
}
extern "C" int forge_host_process32(void* p,const float* const* in,float* const* out,std::size_t n,const ForgeHybridEvent* e,unsigned k)noexcept{return automated(p,in,out,n,e,k);}
extern "C" int forge_host_process64(void* p,const double* const* in,double* const* out,std::size_t n,const ForgeHybridEvent* e,unsigned k)noexcept{return automated(p,in,out,n,e,k);}
constexpr std::size_t bytes=32+8*count;
extern "C" std::size_t forge_host_state_size()noexcept{return bytes;}
extern "C" int forge_host_state_save(void* p,unsigned char* dst,std::size_t n)noexcept{
    if(!p||!dst||n!=bytes)return 0;
    auto& h=*static_cast<Host*>(p);std::memcpy(dst,fingerprint,32);
    for(unsigned i=0;i<count;++i){
        std::uint64_t bits=0;std::memcpy(&bits,&h.values[i],8);
        for(unsigned b=0;b<8;++b)dst[32+i*8+b]=static_cast<unsigned char>(bits>>(8*b));
    }
    return 1;
}
extern "C" int forge_host_state_restore(void* p,const unsigned char* src,std::size_t n)noexcept{
    if(!p||!src||n!=bytes||std::memcmp(src,fingerprint,32)!=0)return 0;
    Values v{};
    for(unsigned i=0;i<count;++i){
        std::uint64_t bits=0;
        for(unsigned b=0;b<8;++b)bits|=std::uint64_t(src[32+i*8+b])<<(8*b);
        std::memcpy(&v[i],&bits,8);if(!valid(v[i]))return 0;
    }
    auto& h=*static_cast<Host*>(p);
    for(unsigned i=0;i<count;++i)if(!apply(h,i,v[i]))return 0;
    return 1;
}
'''
def generate(spec):
    files,m=hybrid_generate(spec)
    import math
    params=[]
    for p in m['parameters']:
        lo,hi,default=p['minimum'],p['maximum'],p['default']
        logarithmic=p['unit']=='Hz' and lo>0
        normalized=math.log(default/lo)/math.log(hi/lo) if logarithmic else (default-lo)/(hi-lo)
        params.append({**p,'logarithmic':logarithmic,'normalized_default':normalized})
    # Reject control-free products at this host boundary, rather than silently
    # constructing an unusable interactive editor.
    if not 1<=len(params)<=64:raise ValueError('Host requires 1..64 live controls')
    contract={'schema':1,'product_uuid':m['product_uuid'],'parameters':params,
              'creation_settings':m['creation_settings'],
              'stage_sources':[s['sha256'] for s in m['stages']]}
    fingerprint=hashlib.sha256(json.dumps(contract,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).digest()
    header='#include <cstdint>\nstruct Control{std::uint32_t id;double lo,hi,initial,normalized;bool logarithmic;};\n'
    header+='constexpr Control controls[]={\n'
    for p in params:
        header+=f'{{{p["id"]}u,{p["minimum"]!r},{p["maximum"]!r},{p["default"]!r},{p["normalized_default"]!r},{str(p["logarithmic"]).lower()}}},\n'
    header+='};\nconstexpr unsigned count=sizeof(controls)/sizeof(controls[0]);\n'
    header+='constexpr unsigned char fingerprint[]={'+','.join(map(str,fingerprint))+'};\n'
    files['host.cpp']=header+CPP
    m.update(parameters=params,host_abi='hybrid-host-v1',host_state_bytes=32+8*len(params),
             host_state_fingerprint=fingerprint.hex(),host_source_sha256=hashlib.sha256(files['host.cpp'].encode()).hexdigest(),
             automation='ordered normalized step events, stage-specific smoothing',
             state_automation_verified=False)
    return files,m

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--spec',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    files,m=generate(load(a.spec));a.out.mkdir()
    for name,s in files.items():(a.out/name).write_text(s,encoding='utf-8',newline='\n')
    (a.out/'manifest.json').write_text(json.dumps(m,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    return 0
if __name__=='__main__':raise SystemExit(main())
