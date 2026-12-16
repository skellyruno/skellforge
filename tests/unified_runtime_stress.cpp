// Instrument only linked generated runtime C++ allocation/free calls. This
// does not intercept the OS, malloc, SDK or arbitrary dynamically linked code.
#include <atomic>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <iterator>
#include <new>
#include <thread>
#include <vector>
#ifdef _WIN32
#include <malloc.h>
#endif
namespace {
thread_local bool guarded=false;
thread_local std::size_t allocations=0,frees=0;
void* alloc(std::size_t n){if(guarded)++allocations;if(auto* p=std::malloc(n?n:1))return p;throw std::bad_alloc();}
void freeMem(void* p)noexcept{if(p&&guarded)++frees;std::free(p);}
void* alignedAlloc(std::size_t n,std::size_t a){if(guarded)++allocations;
#ifdef _WIN32
    if(auto* p=_aligned_malloc(n?n:1,a))return p;
#else
    void* p=nullptr;if(posix_memalign(&p,a,n?n:1)==0)return p;
#endif
    throw std::bad_alloc();}
void alignedFree(void* p)noexcept{if(p&&guarded)++frees;
#ifdef _WIN32
    _aligned_free(p);
#else
    std::free(p);
#endif
}
}
void* operator new(std::size_t n){return alloc(n);} void* operator new[](std::size_t n){return alloc(n);}
void operator delete(void* p)noexcept{freeMem(p);} void operator delete[](void* p)noexcept{freeMem(p);}
void operator delete(void* p,std::size_t)noexcept{freeMem(p);} void operator delete[](void* p,std::size_t)noexcept{freeMem(p);}
void* operator new(std::size_t n,std::align_val_t a){return alignedAlloc(n,static_cast<std::size_t>(a));}
void* operator new[](std::size_t n,std::align_val_t a){return alignedAlloc(n,static_cast<std::size_t>(a));}
void operator delete(void* p,std::align_val_t)noexcept{alignedFree(p);} void operator delete[](void* p,std::align_val_t)noexcept{alignedFree(p);}
void operator delete(void* p,std::size_t,std::align_val_t)noexcept{alignedFree(p);} void operator delete[](void* p,std::size_t,std::align_val_t)noexcept{alignedFree(p);}
extern "C" {
struct Event{std::uint32_t offset,id;double value;};
void* forge_product_create(double,unsigned,const unsigned char*,std::size_t)noexcept;
void forge_product_destroy(void*)noexcept;
unsigned forge_product_latency(void*)noexcept;
unsigned forge_product_state_size(void*)noexcept;
int forge_product_get_state(void*,unsigned char*,std::size_t)noexcept;
int forge_product_set_state(void*,const unsigned char*,std::size_t)noexcept;
int forge_product_process64(void*,const double*const*,double*const*,std::size_t,const Event*,unsigned)noexcept;
int forge_product_process32(void*,const float*const*,float*const*,std::size_t,const Event*,unsigned)noexcept;
}
static void require(bool ok,const char* why){if(!ok){std::cerr<<why<<'\n';std::abort();}}
struct Result{std::uint64_t digest=14695981039346656037ull;std::size_t blocks=0,frames=0;};
static void digest(Result& r,const void* ptr,std::size_t n){const auto* b=static_cast<const unsigned char*>(ptr);for(std::size_t i=0;i<n;++i)r.digest=(r.digest^b[i])*1099511628211ull;}
static std::uint32_t u32(const unsigned char* p){return std::uint32_t(p[0])|(std::uint32_t(p[1])<<8)|(std::uint32_t(p[2])<<16)|(std::uint32_t(p[3])<<24);}
template<class T> static Result run(const std::vector<unsigned char>& capsule,unsigned seed,unsigned blocks){
    const double rate=seed%2?48000.:96000.;
    void* h=forge_product_create(rate,257,capsule.data(),capsule.size());require(h!=nullptr,"prepare");
    const auto bytes=forge_product_state_size(h);require(bytes==112,"two five-control stages");
    std::array<unsigned char,112> original{},state{};require(forge_product_get_state(h,original.data(),bytes)==1,"state");
    std::array<T,257> l{},r{},a{},b{};const T* in[]={l.data(),r.data()};T* out[]={a.data(),b.data()};
    auto process=[&](std::size_t n,const Event* e,unsigned k){if constexpr(sizeof(T)==4)return forge_product_process32(h,in,out,n,e,k);else return forge_product_process64(h,in,out,n,e,k);};
    Result result{};allocations=frees=0;
    for(unsigned j=0;j<blocks;++j){
        const auto n=std::size_t(j%3==0?64:j%3==1?127:257);
        for(std::size_t i=0;i<n;++i){const double phase=.019*(i+result.frames+13*seed);l[i]=static_cast<T>(.2*std::sin(phase));r[i]=static_cast<T>(.6*l[i]);}
        const Event e{static_cast<std::uint32_t>(n/2),u32(capsule.data()+48+12*(j%10)),.1+.1*(j%8)};
        if(j%257==0)require(forge_product_set_state(h,original.data(),bytes)==1,"restore");
        guarded=true;const auto ok=process(n,&e,1);guarded=false;
        require(ok==1,"callback");require(allocations==0&&frees==0,"C++ allocation/free during callback");
        for(std::size_t i=0;i<n;++i)require(std::isfinite(a[i])&&std::isfinite(b[i]),"finite output");
        digest(result,a.data(),n*sizeof(T));digest(result,b.data(),n*sizeof(T));
        ++result.blocks;result.frames+=n;
    }
    require(forge_product_get_state(h,state.data(),bytes)==1,"final state");digest(result,state.data(),bytes);forge_product_destroy(h);return result;
}
int main(int argc,char** argv){
    require(argc==2,"capsule argument");std::ifstream in(argv[1],std::ios::binary);std::vector<unsigned char> capsule((std::istreambuf_iterator<char>(in)),{});require(capsule.size()>168,"capsule");
    // Verify that allocation instrumentation is live, rather than a vacuous zero.
    guarded=true;auto* probe=::operator new(13);::operator delete(probe);guarded=false;require(allocations==1&&frees==1,"guard positive control");
    constexpr unsigned blocks=4096;std::array<Result,4> baseline{},parallel{};
    for(unsigned i=0;i<4;++i)baseline[i]=i%2?run<float>(capsule,i,blocks):run<double>(capsule,i,blocks);
    std::array<std::thread,4> workers;
    for(unsigned i=0;i<4;++i)workers[i]=std::thread([&,i]{parallel[i]=i%2?run<float>(capsule,i,blocks):run<double>(capsule,i,blocks);});
    std::size_t frames=0;
    for(unsigned i=0;i<4;++i){workers[i].join();require(baseline[i].digest==parallel[i].digest&&parallel[i].blocks==blocks,"parallel parity");frames+=parallel[i].frames;}
    std::cout<<"PASS: "<<2*4*blocks<<" instrumented callbacks ("<<4*blocks<<" concurrent), "<<frames<<" concurrent frames, four independent instances, zero observed C++ new/delete, digest parity\n";
}
