"""Bounded original signal-program compiler; no eval, external code or toolchain.

The research IR is register based, with explicit previous-frame state reads
and simultaneous state updates. The native interpreter is built once.
"""
from __future__ import annotations
import ast
import math
import re
import struct
import zlib

OPS=('const','input','param','state','add','sub','mul','div','neg','abs','min','max','tanh','sqrt','dt','exp','delay','sin','tanpi','delay_cubic','stereo_peak','log')
LIMIT=96
RECORD=struct.Struct('<BBBBd')
HEADER=struct.Struct('<8sBB4B2x')
NO=255
def clean(v):
    return max(-32.,min(32.,v)) if math.isfinite(v) and abs(v)>=1e-30 else 0.
def evaluate(op,a,b=0.):
    if op=='add':v=a+b
    elif op=='sub':v=a-b
    elif op=='mul':v=a*b
    elif op=='div':v=a/b if abs(b)>=1e-12 else 0.
    elif op=='neg':v=-a
    elif op=='abs':v=abs(a)
    elif op=='min':v=min(a,b)
    elif op=='max':v=max(a,b)
    elif op=='tanh':v=math.tanh(a)
    elif op=='sqrt':v=math.sqrt(max(0.,a))
    elif op=='exp':v=math.exp(a)
    elif op=='sin':v=math.sin(a)
    elif op=='log':v=math.log(max(1e-12,a))
    elif op=='tanpi':v=math.tan(math.pi*max(0.,min(.4,a)))
    else:raise ValueError('Unknown operation')
    return clean(v)
class Compiler:
    def __init__(self,optimize):
        self.optimize=optimize;self.code=[];self.seen={};self.locals={}
    def add(self,op,a=0,b=0,slot=0,imm=0.):
        if self.optimize and op in ('add','sub','mul','div','neg','abs','min','max'):
            x=self.code[a]
            y=self.code[b] if op not in ('neg','abs') else (0,0,0,0,0.)
            if x[0]==y[0]==0:
                return self.add('const',imm=evaluate(op,x[4],y[4]))
        rec=(OPS.index(op),a,b,slot,imm)
        key=RECORD.pack(*rec)
        if self.optimize and key in self.seen:return self.seen[key]
        if len(self.code)>=LIMIT:raise ValueError('Signal program exceeds register budget')
        i=len(self.code);self.code.append(rec);self.seen[key]=i;return i
    def expression(self,node,depth=0):
        if depth>24:raise ValueError('Signal expression too deep')
        child=lambda n:self.expression(n,depth+1)
        if isinstance(node,ast.Constant) and type(node.value) in (int,float):
            v=node.value
            if not -32<=v<=32 or not math.isfinite(v):raise ValueError('Invalid constant')
            return self.add('const',imm=clean(float(v)))
        if isinstance(node,ast.Name):
            if node.id in self.locals:return self.locals[node.id]
            if node.id=='x':return self.add('input')
            if node.id=='dt':return self.add('dt')
            if node.id=='stereo_peak':return self.add('stereo_peak')
            if re.fullmatch('[ps][0-3]',node.id):
                return self.add('param' if node.id[0]=='p' else 'state',slot=int(node.id[1]))
        if isinstance(node,ast.BinOp):
            op={ast.Add:'add',ast.Sub:'sub',ast.Mult:'mul',ast.Div:'div'}.get(type(node.op))
            if op:return self.add(op,child(node.left),child(node.right))
        if isinstance(node,ast.UnaryOp) and isinstance(node.op,ast.USub):return self.add('neg',child(node.operand))
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and not node.keywords:
            name=node.func.id
            if name in ('abs','tanh','sqrt','exp','sin','tanpi','log') and len(node.args)==1:return self.add(name,child(node.args[0]))
            if name in ('min','max','delay','delay_cubic') and len(node.args)==2:return self.add(name,child(node.args[0]),child(node.args[1]))
        raise ValueError('Unsupported signal expression: '+type(node).__name__)

def compile_signal(text,*,optimize=True):
    if not isinstance(text,str) or len(text)>8192:raise ValueError('Invalid program length')
    try:tree=ast.parse(text,mode='exec')
    except (SyntaxError,RecursionError) as exc:raise ValueError('Invalid signal program') from exc
    if not 1<=len(tree.body)<=21:raise ValueError('Expected out, optional s0..s3 and up to sixteen local t0..t15 assignments')
    c=Compiler(optimize);outputs={}
    for stmt in tree.body:
        if not isinstance(stmt,ast.Assign) or len(stmt.targets)!=1 or not isinstance(stmt.targets[0],ast.Name):
            raise ValueError('Expected a single assignment')
        name=stmt.targets[0].id
        if re.fullmatch(r't(?:[0-9]|1[0-5])',name):
            if name in c.locals:raise ValueError('Local is single-assignment: '+name)
            c.locals[name]=c.expression(stmt.value);continue
        if name not in ('out','s0','s1','s2','s3') or name in outputs:raise ValueError('Invalid or repeated output')
        outputs[name]=c.expression(stmt.value)
    if 'out' not in outputs:raise ValueError('Missing output')
    # Remove dead instructions after exact common-subexpression/constant fold.
    if optimize:
        reachable=set()
        def visit(i):
            if i in reachable:return
            reachable.add(i);op,a,b,_,_=c.code[i]
            if op>=4 and op not in (14,20):visit(a)
            if OPS[op] in ('add','sub','mul','div','min','max','delay','delay_cubic'):visit(b)
        for i in outputs.values():visit(i)
        remap={old:new for new,old in enumerate(sorted(reachable))}
        code=[]
        for i in sorted(reachable):
            op,a,b,slot,imm=c.code[i]
            code.append((op,remap[a] if op>=4 and op not in (14,20) else 0,remap[b] if OPS[op] in ('add','sub','mul','div','min','max','delay','delay_cubic') else 0,slot,imm))
        outputs={k:remap[v] for k,v in outputs.items()}
    else:code=c.code
    delays=sum(r[0] in (16,19) for r in code)
    if delays>4:raise ValueError('Signal program supports at most four delay lines')
    magic=b'SKSIG005' if any(r[0]>=20 for r in code) else b'SKSIG004' if any(r[0]>=17 for r in code) else b'SKSIG003' if delays else b'SKSIG002' if any(r[0]>=14 for r in code) else b'SKSIG001'
    data=HEADER.pack(magic,len(code),outputs['out'],*(outputs.get('s'+str(i),NO) for i in range(4)))+b''.join(RECORD.pack(*r) for r in code)
    return data+struct.pack('<I',zlib.crc32(data)&0xffffffff)

def reference(program,samples,params=(0.,0.,0.,0.),*,rate=48000.,peer_samples=None):
    """Independent scalar interpreter for regression, not the production runtime."""
    if not math.isfinite(rate) or not 8000<=rate<=192000:raise ValueError('Invalid signal rate')
    _,n,out,*updates=HEADER.unpack_from(program)
    records=[RECORD.unpack_from(program,HEADER.size+i*RECORD.size) for i in range(n)]
    state=[0.]*4;result=[]
    # Independent reference uses linear history instead of a ring buffer.
    histories={i:[] for i,r in enumerate(records) if r[0] in (16,19)}
    if peer_samples is None:pairs=((x,x) for x in samples)
    else:
        samples,peer_samples=tuple(samples),tuple(peer_samples)
        if len(samples)!=len(peer_samples):raise ValueError('Stereo reference lengths differ')
        pairs=zip(samples,peer_samples)
    for x,peer in pairs:
        values=[]
        for i,(op,a,b,slot,imm) in enumerate(records):
            if op==0:v=imm
            elif op==1:v=clean(x)
            elif op==2:v=clean(params[slot])
            elif op==3:v=state[slot]
            elif op==14:v=1./rate
            elif op==20:v=max(abs(clean(x)),abs(clean(peer)))
            elif op in (16,19):
                history=histories[i];lag=min(.25*rate,max(2. if op==19 else 1.,values[b]/(1./rate)))
                whole=int(lag);fraction=lag-whole
                newer=history[-whole] if whole<=len(history) else 0.
                older=history[-whole-1] if whole+1<=len(history) else 0.
                if op==16:v=clean(newer+(older-newer)*fraction)
                else:
                    before=history[-whole+1] if whole-1<=len(history) else 0.
                    after=history[-whole-2] if whole+2<=len(history) else 0.
                    t=fraction
                    v=clean(newer+.5*t*(older-before+t*(2*before-5*newer+4*older-after+t*(3*(newer-older)+after-before))))
                history.append(values[a])
            else:v=evaluate(OPS[op],values[a],values[b] if b<len(values) else 0.)
            values.append(v)
        result.append(values[out]);state=[state[i] if k==NO else values[k] for i,k in enumerate(updates)]
    return result

def softclip_candidates():
    """Generate distinct rational transfer functions, not fixed engine presets."""
    for a in (.25,.5,1.,1.5,2.,3.):
        for b in (.25,.5,1.,1.5,2.,3.):
            for c in (0.,.25,.5,1.):
                yield f'out = x * (1 + {a} * x * x) / (1 + {b} * x * x + {c} * x * x * x * x)'

def search_transfer(native_eval,train,holdout):
    # The callback must execute the compiled IR in the native runtime.
    # Holdout is never used to select a winner.
    train=tuple(train);holdout=tuple(holdout)
    if not 8<=len(train)<=4096 or not 8<=len(holdout)<=4096:raise ValueError('Invalid fixture sizes')
    if any(not math.isfinite(x) or not math.isfinite(y) or abs(x)>32 or abs(y)>32 for x,y in train+holdout):
        raise ValueError('Invalid transfer fixture')
    def error(program,data):
        actual=native_eval(program,[x for x,y in data])
        if len(actual)!=len(data) or not all(math.isfinite(v) for v in actual):raise ValueError('Invalid native result')
        return math.sqrt(sum((v-y)**2 for v,(_,y) in zip(actual,data))/len(data))
    baseline=compile_signal('out = x')
    best=None;count=0
    for text in softclip_candidates():
        program=compile_signal(text)
        score=error(program,train);count+=1
        row=(score,program[8],text,program)
        if best is None or row[:3]<best[:3]:best=row
    score,ops,text,program=best
    old=error(baseline,holdout);new=error(program,holdout)
    return {'source':text,'registers':ops,'candidate_count':count,'train_rms':score,
            'holdout_baseline_rms':old,'holdout_candidate_rms':new,
            'selected':new<old*.95,'release_qualified':False}

RUNTIME=r'''
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstddef>
#include <cstring>
#include <limits>
#include <new>
#include <vector>
#include <utility>
namespace {
constexpr unsigned limit=96,no=255;
struct Op{unsigned op,a,b,slot;double imm;};
struct Delay {
    std::array<std::vector<double>,2> samples;
    std::array<std::size_t,2> cursor{};
    void prepare(std::size_t size){for(auto& plane:samples)plane.assign(size,0.);}
    double tick(double input,double seconds,double dt,unsigned ch,bool cubic=false)noexcept{
        auto& plane=samples[ch];auto& pos=cursor[ch];const auto size=plane.size();
        const double lag=std::clamp(seconds/dt,cubic?2.:1.,.25/dt);
        const auto whole=static_cast<std::size_t>(lag);const double frac=lag-static_cast<double>(whole);
        const auto newer=pos>=whole?pos-whole:pos+size-whole;
        const auto older=newer?newer-1:size-1;
        double output=plane[newer]+(plane[older]-plane[newer])*frac;
        if(cubic){
            const auto before=plane[newer+1==size?0:newer+1],after=plane[older?older-1:size-1];
            const auto a=plane[newer],b=plane[older],t=frac;
            output=a+.5*t*(b-before+t*(2*before-5*a+4*b-after+t*(3*(a-b)+after-before)));
        }
        plane[pos]=input;if(++pos==size)pos=0;return output;
    }
};
struct Program{
    std::array<Op,limit> code{};unsigned n=0,out=0;
    std::array<unsigned,4> updates{};
    std::array<double,4> params{};
    std::array<std::array<double,4>,2> states{};
    double dt=1./48000.,framePeak=0.;
    bool usesStereoPeak=false;
    std::array<double,limit> registers{};
    std::array<bool,limit> invariant{};
    std::array<unsigned,limit> dynamic{};
    unsigned dynamicCount=0,delayCount=0;
#if defined(FORGE_SIGNAL_STEREO_SHARE) && !defined(FORGE_SIGNAL_NO_HOIST)
    std::array<unsigned,limit> rightDynamic{};
    unsigned rightCount=0;
#endif
    std::array<unsigned,limit> delayIndex{};
    std::array<Delay,4> delays;
};
double clean(double x)noexcept{return std::isfinite(x)&&std::abs(x)>=1e-30?std::clamp(x,-32.,32.):0.;}
std::uint32_t crc(const unsigned char* p,std::size_t n)noexcept{
    std::uint32_t c=0xffffffffu;for(std::size_t i=0;i<n;++i){c^=p[i];for(unsigned k=0;k<8;++k)c=(c>>1)^(0xedb88320u&(0u-(c&1u)));}return c^0xffffffffu;
}
std::uint32_t u32(const unsigned char* p)noexcept{return std::uint32_t(p[0])|(std::uint32_t(p[1])<<8)|(std::uint32_t(p[2])<<16)|(std::uint32_t(p[3])<<24);}
double f64(const unsigned char* p)noexcept{std::uint64_t b=0;for(unsigned i=0;i<8;++i)b|=std::uint64_t(p[i])<<(8*i);double x;std::memcpy(&x,&b,8);return x;}
bool binary(unsigned op)noexcept{return (op>=4&&op<=7)||op==10||op==11||op==16||op==19;}
#if defined(FORGE_SIGNAL_STEREO_SHARE) && !defined(FORGE_SIGNAL_NO_HOIST)
// Greatest fixed point: zero-initialized state slots remain equal across
// channels only if their simultaneous update depends on shared values.
// Local input and channel-owned delay history are never shareable. Cyclic
// dependencies are eliminated transitively when any slot is channel-local.
// The proof applies to the existing finite sanitizer and exact instruction
// order, with identical parameter events on both channels.
void planStereo(Program& p)noexcept{
    std::array<bool,4> sharedState{true,true,true,true};
    std::array<bool,limit> shared{};
    auto classify=[&]()noexcept{
        for(unsigned i=0;i<p.n;++i){
            const auto& r=p.code[i];
            if(p.invariant[i]||r.op==20)shared[i]=true;
            else if(r.op==1||r.op==16||r.op==19)shared[i]=false;
            else if(r.op==3)shared[i]=sharedState[r.slot];
            else shared[i]=shared[r.a]&&(!binary(r.op)||shared[r.b]);
        }
    };
    if(p.usesStereoPeak){
        bool changed;
        do{
            classify();changed=false;
            for(unsigned i=0;i<4;++i)if(sharedState[i]&&p.updates[i]!=no&&!shared[p.updates[i]]){
                sharedState[i]=false;changed=true;
            }
        }while(changed);
        classify();
    }
    for(unsigned j=0;j<p.dynamicCount;++j){
        const auto i=p.dynamic[j];
        if(!shared[i])p.rightDynamic[p.rightCount++]=i;
    }
}
#endif
bool decode(Program& p,const unsigned char* data,std::size_t bytes)noexcept{
    if(!data||bytes<32||bytes>16+12*limit+4||(std::memcmp(data,"SKSIG001",8)!=0&&std::memcmp(data,"SKSIG002",8)!=0&&std::memcmp(data,"SKSIG003",8)!=0&&std::memcmp(data,"SKSIG004",8)!=0&&std::memcmp(data,"SKSIG005",8)!=0)||crc(data,bytes-4)!=u32(data+bytes-4))return false;
    const unsigned maxOp=std::memcmp(data,"SKSIG005",8)==0?21u:std::memcmp(data,"SKSIG004",8)==0?19u:std::memcmp(data,"SKSIG003",8)==0?16u:std::memcmp(data,"SKSIG002",8)==0?15u:13u;
    p.n=data[8];p.out=data[9];if(!p.n||p.n>limit||p.out>=p.n||bytes!=16+12*p.n+4||data[14]||data[15])return false;
    for(unsigned i=0;i<4;++i){p.updates[i]=data[10+i];if(p.updates[i]!=no&&p.updates[i]>=p.n)return false;}
    for(unsigned i=0;i<p.n;++i){
        const auto* q=data+16+12*i;Op v{q[0],q[1],q[2],q[3],f64(q+4)};
        if(v.op>maxOp||!std::isfinite(v.imm))return false;
        if(v.op==0){if(v.a||v.b||v.slot||v.imm!=clean(v.imm))return false;}
        else if(v.op<=3||v.op==14||v.op==20){if(v.a||v.b||v.imm!=0.||v.slot>3||((v.op==1||v.op==14||v.op==20)&&v.slot))return false;}
        else if(v.a>=i||v.slot||v.imm!=0.||(binary(v.op)?v.b>=i:v.b!=0))return false;
        if(v.op==16||v.op==19){if(p.delayCount>=p.delays.size())return false;p.delayIndex[i]=p.delayCount++;}
        if(v.op==20)p.usesStereoPeak=true;
        p.code[i]=v;
        p.invariant[i]=v.op==0||v.op==2||v.op==14||(v.op>=4&&v.op!=14&&v.op!=16&&v.op!=19&&v.op!=20&&p.invariant[v.a]&&(!binary(v.op)||p.invariant[v.b]));
        if(!p.invariant[i])p.dynamic[p.dynamicCount++]=i;
    }
#if defined(FORGE_SIGNAL_STEREO_SHARE) && !defined(FORGE_SIGNAL_NO_HOIST)
    planStereo(p);
#endif
    return true;
}
// Every register is assigned before its use. Cached values are invariant
// over a parameter epoch, never across a parameter change.
double instruction(Program& p,unsigned i,double x,unsigned channel)noexcept{
    const auto& r=p.code[i];const auto& v=p.registers;double z=0.;
    switch(r.op){
        case 0:z=r.imm;break;case 1:z=x;break;case 2:z=p.params[r.slot];break;case 3:z=p.states[channel][r.slot];break;
        case 4:z=v[r.a]+v[r.b];break;case 5:z=v[r.a]-v[r.b];break;
        case 6:z=v[r.a]*v[r.b];break;case 7:z=std::abs(v[r.b])>=1e-12?v[r.a]/v[r.b]:0.;break;
        case 8:z=-v[r.a];break;case 9:z=std::abs(v[r.a]);break;
        case 10:z=std::min(v[r.a],v[r.b]);break;case 11:z=std::max(v[r.a],v[r.b]);break;
        case 12:z=std::tanh(v[r.a]);break;case 13:z=std::sqrt(std::max(0.,v[r.a]));break;
        case 14:z=p.dt;break;case 15:z=std::exp(v[r.a]);break;
        case 16:z=p.delays[p.delayIndex[i]].tick(v[r.a],v[r.b],p.dt,channel);break;
        case 17:z=std::sin(v[r.a]);break;
        case 18:z=std::tan(3.14159265358979323846*std::clamp(v[r.a],0.,.4));break;
        case 19:z=p.delays[p.delayIndex[i]].tick(v[r.a],v[r.b],p.dt,channel,true);break;
        case 20:z=p.framePeak;break;
        case 21:z=std::log(std::max(1e-12,v[r.a]));break;
    }
    return clean(z);
}
void refresh(Program& p)noexcept{
#ifndef FORGE_SIGNAL_NO_HOIST
    for(unsigned i=0;i<p.n;++i)if(p.invariant[i])p.registers[i]=instruction(p,i,0.,0);
#else
    (void)p;
#endif
}
double tick(Program& p,double x,unsigned channel)noexcept{
#ifdef FORGE_SIGNAL_NO_HOIST
    for(unsigned i=0;i<p.n;++i)p.registers[i]=instruction(p,i,x,channel);
#else
#ifdef FORGE_SIGNAL_STEREO_SHARE
    // Left executes the complete dynamic schedule. Its shared registers
    // remain valid for the right channel in this same sample frame.
    const auto& schedule=channel?p.rightDynamic:p.dynamic;
    const auto count=channel?p.rightCount:p.dynamicCount;
    for(unsigned j=0;j<count;++j){
        const auto i=schedule[j];p.registers[i]=instruction(p,i,x,channel);
    }
#else
    for(unsigned j=0;j<p.dynamicCount;++j){
        const auto i=p.dynamic[j];p.registers[i]=instruction(p,i,x,channel);
    }
#endif
#endif
    for(unsigned i=0;i<4;++i)if(p.updates[i]!=no)p.states[channel][i]=p.registers[p.updates[i]];
    return p.registers[p.out];
}
template<class T> int process(void* handle,const T*const* in,T*const* out,std::size_t frames)noexcept{
    if(!handle||frames>1048576)return 0;
    if(!frames)return 1;
    if(!in||!out||!in[0]||!in[1]||!out[0]||!out[1]||out[0]==out[1]||out[0]==in[1]||out[1]==in[0])return 0;
    auto& p=*static_cast<Program*>(handle);
    for(std::size_t i=0;i<frames;++i){const auto l=in[0][i],r=in[1][i];if(p.usesStereoPeak)p.framePeak=std::max(std::abs(clean(l)),std::abs(clean(r)));out[0][i]=static_cast<T>(tick(p,l,0));out[1][i]=static_cast<T>(tick(p,r,1));}
    return 1;
}
}
extern "C" void* forge_signal_create_at_rate(double rate,const unsigned char* data,std::size_t bytes)noexcept{
    if(!std::isfinite(rate)||rate<8000.||rate>192000.)return nullptr;
    try{
        Program p;if(!decode(p,data,bytes))return nullptr;p.dt=1./rate;
        const auto size=static_cast<std::size_t>(std::ceil(.25/p.dt))+3;
        for(unsigned i=0;i<p.delayCount;++i)p.delays[i].prepare(size);
        refresh(p);return new(std::nothrow)Program(std::move(p));
    }catch(...){return nullptr;}
}
extern "C" void* forge_signal_create(const unsigned char* data,std::size_t bytes)noexcept{
    return forge_signal_create_at_rate(48000.,data,bytes);
}
extern "C" void forge_signal_destroy(void* p)noexcept{delete static_cast<Program*>(p);}
extern "C" int forge_signal_set(void* h,unsigned slot,double value)noexcept{
    if(!h||slot>=4||!std::isfinite(value)||value<0.||value>1.)return 0;
    auto& p=*static_cast<Program*>(h);
    if(p.params[slot]!=value){p.params[slot]=value;refresh(p);}
    return 1;
}
// Serialized processing-owner observation, not a cross-thread meter API.
// The caller must publish a separate synchronized copy to any UI.
extern "C" int forge_signal_read_state(void* h,unsigned channel,unsigned slot,double* out)noexcept{
    if(!h||!out||channel>=2||slot>=4)return 0;
    *out=static_cast<const Program*>(h)->states[channel][slot];return 1;
}
extern "C" int forge_signal_process64(void* h,const double*const* i,double*const* o,std::size_t n)noexcept{return process(h,i,o,n);}
extern "C" int forge_signal_process32(void* h,const float*const* i,float*const* o,std::size_t n)noexcept{return process(h,i,o,n);}
'''
