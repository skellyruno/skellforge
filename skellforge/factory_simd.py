"""Exact stateless gain/mix DAG lowering, with x86-64 SSE2 specialization.

Compile-time hardware selection; scalar fallback for other architectures.
No SIMD claim for recursive filters or nonlinear algorithms.
"""
from __future__ import annotations
import math
from .factory_v2 import graph
from .factory_dsp import LIMITS

def generate(nodes,edges,values,*,simd=True,fast_io=True):
    ir=graph(nodes,edges)
    by_id={n['id']:n for n in ir['nodes']}
    if any(n['kind'] not in ('input','output','gain','mix') for n in by_id.values()):
        raise ValueError('Stateless SIMD requires gain/mix graph')
    if set(values)!={k for k,n in by_id.items() if n['kind']=='gain'}:
        raise ValueError('Missing or unknown gain')
    for v in values.values():
        if type(v) not in (int,float) or not math.isfinite(v) or not LIMITS['gain'][0]<=v<=LIMITS['gain'][1]:
            raise ValueError('Invalid gain')
    # Never interpolate external graph IDs into C++ symbols.
    symbol={k:'v'+str(i) for i,k in enumerate(ir['order'])}
    incoming={k:[] for k in by_id}
    for a,b in ir['edges']:incoming[b].append(symbol[a])
    channels=by_id['input']['channels']
    code=r'''
#include <cmath>
#include <limits>
#include <cstddef>
#include <new>
#include <cstring>
#include <type_traits>
#if defined(FORGE_ENABLE_SIMD) && (defined(__x86_64__) || defined(_M_X64))
#include <emmintrin.h>
#define FORGE_SSE2 1
#endif
static inline double clean(double v)noexcept{return std::isfinite(v)&&std::abs(v)>=1e-30?v:0.;}
#ifdef FORGE_SSE2
static inline __m128d clean2(__m128d x)noexcept{
    auto a=_mm_andnot_pd(_mm_set1_pd(-0.),x);
    return _mm_and_pd(x,_mm_and_pd(_mm_cmpge_pd(a,_mm_set1_pd(1e-30)),
                                   _mm_cmple_pd(a,_mm_set1_pd(std::numeric_limits<double>::max()))));
}
#endif
'''
    code=(' #define FORGE_ENABLE_SIMD 1\n' if simd else '')+code
    for k in ir['order']:
        if k in values:code+=f'static const double p{symbol[k][1:]}=std::pow(10.,{float(values[k])!r}/20.);\n'
    for vector in (False,True):
        typ='__m128d' if vector else 'double'
        code+=('#ifdef FORGE_SSE2\n' if vector else '')+f'static inline {typ} tick{2 if vector else 1}({typ} x)noexcept{{\n'
        for k in ir['order']:
            n=by_id[k];src=incoming[k];kind=n['kind'];name=symbol[k]
            if kind=='input':expr='x'
            elif kind=='gain':expr=f'_mm_mul_pd({src[0]},_mm_set1_pd(p{name[1:]}))' if vector else f'{src[0]}*p{name[1:]}'
            elif kind=='mix':
                if vector:
                    expr=src[0]
                    for v in src[1:]:expr=f'_mm_add_pd({expr},{v})'
                    expr=f'_mm_div_pd({expr},_mm_set1_pd({len(src)}.))'
                else:expr='('+'+'.join(src)+f')/{len(src)}.'
            else:expr=src[0]
            if kind!='output':expr=('clean2' if vector else 'clean')+'('+expr+')'
            code+=f'    const {typ} {name}={expr};\n'
        code+=f'    return {symbol["output"]};\n}}\n'+('#endif\n' if vector else '')
    code+=f'constexpr unsigned channels={channels};\n'+r'''
extern "C" unsigned forge_vector_width()noexcept{
#ifdef FORGE_SSE2
    return 2;
#else
    return 1;
#endif
}
template<class T> static int render(const T* const* in,T* const* out,unsigned count,std::size_t n)noexcept{
    if(count!=channels||n>1048576)return 0;
    if(!n)return 1;
    if(!in||!out)return 0;
    for(unsigned c=0;c<count;++c)if(!in[c]||!out[c])return 0;
    if(count==2&&(out[0]==out[1]||out[0]==in[1]||out[1]==in[0]))return 0;
    for(unsigned c=0;c<count;++c){
        std::size_t f=0;
#ifdef FORGE_SSE2
        for(;f+1<n;f+=2){
            __m128d x=_mm_set_pd(static_cast<double>(in[c][f+1]),static_cast<double>(in[c][f]));
            alignas(16) double result[2];_mm_store_pd(result,tick2(x));
            for(unsigned j=0;j<2;++j)out[c][f+j]=std::abs(result[j])>std::numeric_limits<T>::max()?T(0):static_cast<T>(result[j]);
        }
#endif
        for(;f<n;++f){const double v=tick1(static_cast<double>(in[c][f]));out[c][f]=std::abs(v)>std::numeric_limits<T>::max()?T(0):static_cast<T>(v);}
    }
    return 1;
}
extern "C" int forge_stateless32(const float* const* i,float* const* o,unsigned c,std::size_t n)noexcept{return render(i,o,c,n);}
extern "C" int forge_stateless64(const double* const* i,double* const* o,unsigned c,std::size_t n)noexcept{return render(i,o,c,n);}
'''
    if fast_io:
        old='''            __m128d x=_mm_set_pd(static_cast<double>(in[c][f+1]),static_cast<double>(in[c][f]));
            alignas(16) double result[2];_mm_store_pd(result,tick2(x));
            for(unsigned j=0;j<2;++j)out[c][f+j]=std::abs(result[j])>std::numeric_limits<T>::max()?T(0):static_cast<T>(result[j]);'''
        new='''            if constexpr(std::is_same_v<T,double>){
                // Every graph node already guarantees finite double output.
                _mm_storeu_pd(out[c]+f,tick2(_mm_loadu_pd(in[c]+f)));
            }else{
                // Load exactly two float samples; avoid alignment or
                // aliasing assumptions and avoid overreading a short block.
                __m128i packed{};std::memcpy(&packed,in[c]+f,2*sizeof(float));
                auto y=tick2(_mm_cvtps_pd(_mm_castsi128_ps(packed)));
                const auto magnitude=_mm_andnot_pd(_mm_set1_pd(-0.),y);
                y=_mm_and_pd(y,_mm_cmple_pd(magnitude,_mm_set1_pd(std::numeric_limits<float>::max())));
                const auto rounded=_mm_cvtpd_ps(y);
                std::memcpy(out[c]+f,&rounded,2*sizeof(float));
            }'''
        if code.count(old)!=1:raise RuntimeError('Reviewed SIMD transport changed')
        code=code.replace(old,new)
    return code
