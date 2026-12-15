"""Build-once graph runtime for compiler-free original DSP previews.

Reuses the exact optimized generated kernels; graphs are bounded data, not
executable source. No dependency on a compiler at runtime.
"""
from __future__ import annotations
import json
from pathlib import Path
from .factory_live import optimized_cpp,CONTROLS

KINDS=list(CONTROLS)
def descriptor(manifest):
    chain=manifest['chain']
    if not 1<=len(chain)<=6 or any(n['source']!='original-live' for n in chain):
        raise ValueError('Instant runtime supports 1–6 original EQ/compressor/saturation stages')
    by_key={p['key']:p for p in manifest['parameters']}
    result=[]
    for n in chain:
        key=n['kind'],n['candidate'];fields=CONTROLS[key]
        params=[by_key[n['id']+'--'+field] for field in fields]
        result.append({'kind':KINDS.index(key),'ids':[p['id'] for p in params],
                       'defaults':[p['default'] for p in params],
                       'normalized':[p['normalized_default'] for p in params]})
    return result

def cpp():
    original=optimized_cpp()
    body=original[:original.index('extern "C" void* forge_core_create')]
    includes='\n'.join(l for l in body.splitlines() if l.startswith('#include '))
    body='\n'.join(l for l in body.splitlines() if not l.startswith('#include '))
    old='explicit State(double r) noexcept:rate(r)'
    if body.count(old)!=1 or body.count('defaults[i]')!=1:raise RuntimeError('Kernel constructor changed')
    body=body.replace(old,'explicit State(double r,const double* initial) noexcept:rate(r)').replace('defaults[i]','initial[i]')
    source=includes+'\n#include <variant>\n#include <type_traits>\n#include <memory>\n'
    for i,fields in enumerate(CONTROLS.values()):
        source+=f'namespace engine{i} {{\nconstexpr unsigned kind={i},count={len(fields)};\n'+body+'\n}\n'
    source+='constexpr unsigned counts[]={'+','.join(str(len(x)) for x in CONTROLS.values())+'};\n'
    for index,name in ((0,'low'),(1,'high')):
        source+=f'constexpr double {name}[3][4]={{'+','.join('{'+','.join(str(v[index]) for v in fields.values())+'}' for fields in CONTROLS.values())+'};\n'
    from .factory_instant_pack import PACK_CPP
    return '#include <cstring>\n'+source+RUNTIME+PACK_CPP

RUNTIME=r'''
struct StageDescriptor {std::uint32_t kind,count,ids[4];double defaults[4],normalized[4];};
struct ForgeHybridEvent {std::uint32_t offset,id;double value;};
using Engine=std::variant<std::monostate,engine0::State,engine1::State,engine2::State>;
struct Stage {StageDescriptor d{};Engine engine;std::array<double,4> values{};};
struct Graph {std::array<Stage,6> stages;unsigned count=0;std::size_t maxFrames=0;};
static bool valid(double x)noexcept{return std::isfinite(x)&&x>=0.&&x<=1.;}
static double plain(const StageDescriptor& d,unsigned i,double x)noexcept{
    const auto lo=low[d.kind][i],hi=high[d.kind][i];
    if(x==d.normalized[i])return d.defaults[i];
    if(x==0.)return lo;if(x==1.)return hi;
    return d.kind==0&&i==0?lo*std::pow(hi/lo,x):lo+(hi-lo)*x;
}
static bool find(Graph& g,std::uint32_t id,unsigned& s,unsigned& p)noexcept{
    for(s=0;s<g.count;++s)for(p=0;p<g.stages[s].d.count;++p)if(g.stages[s].d.ids[p]==id)return true;
    return false;
}
extern "C" unsigned forge_instant_abi()noexcept{return 1;}
extern "C" void* forge_instant_create(double rate,std::size_t frames,const StageDescriptor* d,unsigned count)noexcept{
    if(!d||!count||count>6||!frames||frames>1048576||!std::isfinite(rate)||rate<8000.||rate>192000.)return nullptr;
    std::unique_ptr<Graph> g(new(std::nothrow)Graph);if(!g)return nullptr;
    g->maxFrames=frames;
    for(unsigned s=0;s<count;++s){
        const auto& v=d[s];if(v.kind>=3||v.count!=counts[v.kind])return nullptr;
        auto& stage=g->stages[s];stage.d=v;
        for(unsigned p=0;p<v.count;++p){
            unsigned a,b;
            if(!v.ids[p]||find(*g,v.ids[p],a,b)||!valid(v.normalized[p])||!std::isfinite(v.defaults[p])||
               v.defaults[p]<low[v.kind][p]||v.defaults[p]>high[v.kind][p])return nullptr;
            for(unsigned i=0;i<p;++i)if(v.ids[i]==v.ids[p])return nullptr;
            const double expected=v.kind==0&&p==0?std::log(v.defaults[p]/low[v.kind][p])/std::log(high[v.kind][p]/low[v.kind][p]):
                (v.defaults[p]-low[v.kind][p])/(high[v.kind][p]-low[v.kind][p]);
            if(std::abs(expected-v.normalized[p])>1e-12)return nullptr;
            stage.values[p]=v.normalized[p];
        }
        switch(v.kind){
            case 0:stage.engine.emplace<1>(rate,v.defaults);break;
            case 1:stage.engine.emplace<2>(rate,v.defaults);break;
            case 2:stage.engine.emplace<3>(rate,v.defaults);break;
        }
        ++g->count;
    }
    return g.release();
}
extern "C" void forge_instant_destroy(void* p)noexcept{delete static_cast<Graph*>(p);}
static void apply(Graph& g,std::uint32_t id,double v)noexcept{
    unsigned s,p;if(!find(g,id,s,p))return;
    auto& stage=g.stages[s];if(stage.values[p]==v)return;
    const double x=plain(stage.d,p,v);
    std::visit([&](auto& engine){if constexpr(!std::is_same_v<std::decay_t<decltype(engine)>,std::monostate>)engine.controls[p].target=x;},stage.engine);
    stage.values[p]=v;
}
template<class T> static void span(Graph& g,const T*const* in,T*const* out,std::size_t a,std::size_t b)noexcept{
    if(a==b)return;
    const T* next[]{out[0],out[1]};const T*const* source=in;
    for(unsigned s=0;s<g.count;++s){
        std::visit([&](auto& e){
            if constexpr(!std::is_same_v<std::decay_t<decltype(e)>,std::monostate>){
                for(std::size_t i=a;i<b;++i){
                    const auto f=e.process({engine0::clean(source[0][i]),engine0::clean(source[1][i])});
                    out[0][i]=static_cast<T>(f[0]);out[1][i]=static_cast<T>(f[1]);
                }
            }
        },g.stages[s].engine);
        source=next;
    }
}
template<class T> static int process(void* p,const T*const* in,T*const* out,std::size_t n,const ForgeHybridEvent* e,unsigned k)noexcept{
    if(!p||k>4096||(!e&&k))return 0;
    auto& g=*static_cast<Graph*>(p);
    if(n>g.maxFrames||(n&&(!in||!out||!in[0]||!in[1]||!out[0]||!out[1]||out[0]==out[1]||out[0]==in[1]||out[1]==in[0])))return 0;
    unsigned last=0;
    for(unsigned i=0;i<k;++i){
        unsigned s,j;if(e[i].offset<last||e[i].offset>n||!valid(e[i].value)||!find(g,e[i].id,s,j))return 0;
        last=e[i].offset;
    }
    std::size_t a=0;
    for(unsigned i=0;i<k;++i){span(g,in,out,a,e[i].offset);a=e[i].offset;apply(g,e[i].id,e[i].value);}
    span(g,in,out,a,n);return 1;
}
extern "C" int forge_instant_process32(void* p,const float*const* i,float*const* o,std::size_t n,const ForgeHybridEvent* e,unsigned k)noexcept{return process(p,i,o,n,e,k);}
extern "C" int forge_instant_process64(void* p,const double*const* i,double*const* o,std::size_t n,const ForgeHybridEvent* e,unsigned k)noexcept{return process(p,i,o,n,e,k);}
'''
# These worker definitions are shared by the desktop audition and qualification.
BIND=r'''
import ctypes as c
class StageDescriptor(c.Structure):
    _fields_=[('kind',c.c_uint32),('count',c.c_uint32),('ids',c.c_uint32*4),
              ('defaults',c.c_double*4),('normalized',c.c_double*4)]
def prepare_instant(d,rate,frames,descriptors):
    if not 1<=len(descriptors)<=6:raise ValueError('Invalid instant graph')
    arr=(StageDescriptor*len(descriptors))()
    for i,s in enumerate(descriptors):
        n=len(s['ids'])
        if not 1<=n<=4 or len(s['defaults'])!=n or len(s['normalized'])!=n:raise ValueError('Invalid stage')
        arr[i].kind=s['kind'];arr[i].count=n
        for j in range(n):
            arr[i].ids[j]=s['ids'][j];arr[i].defaults[j]=s['defaults'][j];arr[i].normalized[j]=s['normalized'][j]
    d.forge_instant_abi.restype=c.c_uint
    if d.forge_instant_abi()!=1:raise ValueError('Unexpected instant runtime ABI')
    d.forge_instant_create.argtypes=[c.c_double,c.c_size_t,c.POINTER(StageDescriptor),c.c_uint]
    d.forge_instant_create.restype=c.c_void_p
    return d.forge_instant_create(rate,frames,arr,len(arr))
'''
def emit(folder):
    folder=Path(folder);folder.mkdir()
    from .factory_instant_pack import HEADER_CPP
    (folder/'instant.cpp').write_text(cpp(),encoding='utf-8')
    (folder/'ForgeInstant.h').write_text(HEADER_CPP,encoding='utf-8')
    (folder/'instant.def').write_text('EXPORTS\n'+''.join('    forge_instant_'+s+'\n' for s in ('abi','create','destroy','process32','process64','create_blob')),encoding='ascii')
    (folder/'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.20)\nproject(ForgeInstant LANGUAGES CXX)\nadd_library(forge-instant SHARED instant.cpp)\ntarget_compile_features(forge-instant PRIVATE cxx_std_17)\nif(MSVC)\n target_sources(forge-instant PRIVATE instant.def)\n target_compile_options(forge-instant PRIVATE /O2 /fp:strict)\n set_property(TARGET forge-instant PROPERTY MSVC_RUNTIME_LIBRARY MultiThreaded)\nelse()\n target_compile_options(forge-instant PRIVATE -O3 -fno-fast-math -ffp-contract=off)\nendif()\n',encoding='utf-8')
if __name__=='__main__':
    import sys
    emit(sys.argv[1])
