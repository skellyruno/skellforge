"""First original Forge DEV plugin catalog. Stable identities; offline export.

The generated reference is handwritten C++ independent of the signal IR.
No release claim; host, listening and sustained real-time tests are separate.
"""
from __future__ import annotations
import argparse,json,struct,hashlib
from pathlib import Path
from .factory_signal_plugin import SignalSession

CATALOG={
    'ember':{
        'name':'Skell Forge Ember','uuid':'9a6d71c2-4b8e-4a31-91d8-9a7f30b2e201',
        'description':'Parallel harmonic saturation with rate-aware tone smoothing.',
        'labels':['Drive','Tone','Blend','Level'],
        'ranges':['1–5x input drive','0.08–0.88 ms smoothing time','0–100% wet','0.5–1.5x output gain'],
        'defaults':[.35,.25,.65,.4],
        'source':'t0=tanh(x*(1+4*p0)); t1=exp(-dt/(.00008+.0008*p1)); t2=t0*(1-t1)+s0*t1; out=(x*(1-p2)+t2*p2)*(.5+p3); s0=t2',
        'reference':r'''
    const auto drive=1.+4.*p[0],tau=.00008+.0008*p[1];
    const auto a=std::exp(-s.dt/tau);
    const auto harmonic=std::tanh(clean(x*drive));
    const auto y=clean(harmonic*(1.-a)+s.first[ch]*a);
    s.first[ch]=y;
    return clean((x*(1.-p[2])+y*p[2])*(.5+p[3]));
''',
    },
    'strike':{
        'name':'Skell Forge Strike','uuid':'da73e204-1b9f-4e42-8b01-d3917cbe5202',
        'description':'Signed transient shaping with independent fast and slow envelopes.',
        'labels':['Punch','Attack','Body','Amount'],
        'ranges':['-100–100% transient emphasis','1–10 ms fast envelope','20–200 ms slow envelope','0–100% effect amount'],
        'defaults':[.75,.2,.3,.8],
        'source':'t0=abs(x); t1=exp(-dt/(.001+.009*p1)); t2=exp(-dt/(.02+.18*p2)); t3=t0*(1-t1)+s0*t1; t4=t0*(1-t2)+s1*t2; t5=min(1,max(0,4*(t3-t4))); out=x*(1+p3*(2*p0-1)*t5); s0=t3; s1=t4',
        'reference':r'''
    const auto a=std::exp(-s.dt/(.001+.009*p[1]));
    const auto b=std::exp(-s.dt/(.02+.18*p[2]));
    const auto mag=std::abs(x);
    const auto fast=clean(mag*(1.-a)+s.first[ch]*a);
    const auto slow=clean(mag*(1.-b)+s.second[ch]*b);
    s.first[ch]=fast;s.second[ch]=slow;
    const auto pulse=std::clamp(4.*(fast-slow),0.,1.);
    return clean(x*(1.+p[3]*(2.*p[0]-1.)*pulse));
''',
    },
    'ghost':{
        'name':'Skell Forge Ghost','uuid':'ce81b3a7-62d9-4d73-9522-ac9e4f6b8303',
        'description':'Cubic interpolated short echo with filtered wet path, no feedback.',
        'labels':['Time','Blend','Tone','Level'],
        'ranges':['15–200 ms delay','0–100% wet','0.1–1.1 ms wet smoothing time','0.5–1.5x output gain'],
        'defaults':[.3,.3,.3,.5],
        'source':'t0=delay_cubic(x,.015+.185*p0); t1=exp(-dt/(.0001+.001*p2)); t2=t0*(1-t1)+s0*t1; out=(x*(1-p1)+t2*p1)*(.5+p3); s0=t2',
        'reference':r'''
    const auto lag=std::clamp((.015+.185*p[0])/s.dt,2.,.25/s.dt);
    const auto whole=static_cast<std::size_t>(lag);
    const auto f=lag-static_cast<double>(whole);
    auto& h=s.history[ch];auto& pos=s.pos[ch];const auto n=h.size();
    const auto read=(pos+n-whole)%n;
    const auto before=h[(read+1)%n],newer=h[read],older=h[(read+n-1)%n],after=h[(read+n-2)%n];
    const auto delayed=clean(newer+.5*f*(older-before+f*(2*before-5*newer+4*older-after+f*(3*(newer-older)+after-before))));
    h[pos]=x;pos=(pos+1)%n;
    const auto a=std::exp(-s.dt/(.0001+.001*p[2]));
    const auto filtered=clean(delayed*(1.-a)+s.first[ch]*a);
    s.first[ch]=filtered;
    return clean((x*(1.-p[1])+filtered*p[1])*(.5+p[3]));
''',
    },
}
# Display-only mappings, normalized DSP/automation and state remain unchanged.
DISPLAY={
    'ember':[('x',1.,5.),('ms',.08,.88),('%',0.,100.),('x',.5,1.5)],
    'strike':[('%',-100.,100.),('ms',1.,10.),('ms',20.,200.),('%',0.,100.)],
    'ghost':[('ms',15.,200.),('%',0.,100.),('ms',.1,1.1),('x',.5,1.5)],
}
# Authored starting points, not listening-approved or automatically mastered.
BANK={
    'ember':{'Subtle Warmth':(.18,.2,.3,.5),'Vocal Edge':(.48,.1,.45,.42),'Bass Color':(.6,.48,.55,.38)},
    'strike':{'Drum Attack':(.9,.1,.45,.85),'Soft Transients':(.15,.2,.35,.7),'Gentle Punch':(.65,.35,.25,.45)},
    'ghost':{'Vocal Slap':(.33,.22,.35,.5),'Short Room':(.08,.18,.6,.5),'Dark Echo':(.82,.35,.8,.45)},
}
def preset_bank(key):
    d=CATALOG[key]
    return {'Default':tuple(d['defaults']),**BANK[key]}

def physical(key,slot,value):
    unit,lo,hi=DISPLAY[key][slot]
    return lo+(hi-lo)*value

CPP_HEAD=r'''
#include <array>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstddef>
#include <new>
#include <vector>
#include "GeneratedControls.h"
struct ForgeHybridEvent {std::uint32_t offset,id;double value;};
struct State{
    std::array<double,4> p{};
    std::array<double,2> first{},second{};
    std::array<std::vector<double>,2> history;
    std::array<std::size_t,2> pos{};
    double dt;
    explicit State(double rate):dt(1./rate){
        for(unsigned i=0;i<4;++i)p[i]=forge_generated::controls[i].normalizedDefault;
        if(USE_DELAY)for(auto& h:history)h.assign(static_cast<std::size_t>(std::ceil(.25*rate))+3,0.);
    }
};
static double clean(double x)noexcept{return std::isfinite(x)&&std::abs(x)>=1e-30?std::clamp(x,-32.,32.):0.;}
static double tick(State& s,double x,unsigned ch)noexcept{
    x=clean(x);const auto& p=s.p;
'''
CPP_TAIL=r'''
}
extern "C" void* forge_host_create(double rate,std::size_t)noexcept{try{return new State(rate);}catch(...){return nullptr;}}
extern "C" void forge_host_destroy(void* p)noexcept{delete static_cast<State*>(p);}
extern "C" unsigned forge_host_latency(void*)noexcept{return 0;}
template<class T> int run(void* p,const T*const* in,T*const* out,std::size_t n,const ForgeHybridEvent* e,unsigned k)noexcept{
    auto& s=*static_cast<State*>(p);unsigned j=0;
    for(std::size_t i=0;i<=n;++i){
        while(j<k&&e[j].offset==i){for(unsigned q=0;q<4;++q)if(forge_generated::controls[q].id==e[j].id)s.p[q]=e[j].value;++j;}
        if(i<n){const auto l=in[0][i],r=in[1][i];out[0][i]=static_cast<T>(tick(s,l,0));out[1][i]=static_cast<T>(tick(s,r,1));}
    }
    return j==k;
}
extern "C" int forge_host_process32(void* p,const float*const* i,float*const* o,std::size_t n,const ForgeHybridEvent* e,unsigned k)noexcept{return run(p,i,o,n,e,k);}
extern "C" int forge_host_process64(void* p,const double*const* i,double*const* o,std::size_t n,const ForgeHybridEvent* e,unsigned k)noexcept{return run(p,i,o,n,e,k);}
'''

def session(key):
    d=CATALOG[key]
    return SignalSession(d['source'],d['uuid'],d['defaults'])

def export(key,dest):
    d=CATALOG[key];s=session(key);m=s.manifest;dest=Path(dest)
    dest.mkdir(parents=True,exist_ok=False)
    ref=dest/'reference';ref.mkdir()
    (ref/'host.cpp').write_text(CPP_HEAD.replace('USE_DELAY','true' if key=='ghost' else 'false')+d['reference']+CPP_TAIL,encoding='utf-8')
    generic='Skell Forge '+d['uuid'].replace('-','')[:12].upper()
    (ref/'product.txt').write_text(generic+' DEV',encoding='ascii')
    (ref/'manifest.json').write_text(json.dumps(m,indent=2),encoding='utf-8')
    controls=['#pragma once','#include <cstdint>','#include <cstddef>','namespace forge_generated {',
       'struct Control{std::uint32_t id;const char* key;const char* title;const char* unit;double low,high,initial,normalizedDefault;bool logarithmic;};','inline constexpr Control controls[]={']
    for i,p in enumerate(m['parameters']):
        v=p['default'];label=d['labels'][i];unit,lo,hi=DISPLAY[key][i]
        controls.append(f'{{{p["id"]}u,"{p["key"]}","{label}","{unit}",{lo:.17g},{hi:.17g},{physical(key,i,v):.17g},{v:.17g},false}},')
    controls+=['};','inline constexpr std::size_t controlCount=4;','}']
    (ref/'GeneratedControls.h').write_text('\n'.join(controls),encoding='utf-8')
    ids=(m['processor_fuid'],m['controller_fuid']);fp=bytes.fromhex(m['host_state_fingerprint'])
    h='#pragma once\n#include <array>\n'+''.join(f'#define FORGE_{role}_UID_{i} 0x{uid[8*i:8*i+8]}\n' for role,uid in zip(('PROCESSOR','CONTROLLER'),ids) for i in range(4))
    h+='struct ForgeModule {const wchar_t* title; unsigned first,count;};\ninline constexpr ForgeModule forgeModules[]={{L"SIGNAL PROGRAM",0,4}};\n'
    h+=f'#define FORGE_PLUGIN_NAME "{generic} DEV"\n#define FORGE_HYBRID_LAYOUT 1\n#define FORGE_GENERIC_LAYOUT 1\n'
    h+='inline constexpr std::array<unsigned char,32> forgeFingerprint{'+','.join(map(str,fp))+'};\n'
    (ref/'GeneratedIdentity.h').write_text(h,encoding='utf-8')
    presets=ref/'presets';presets.mkdir()
    for name,values in (('factory-default',d['defaults']),('dry-vocal',[.2]*4),('wide-vocal',[.8]*4)):
        (presets/(name+'.forgepreset')).write_bytes(fp+struct.pack('<4d',*values))
    bank=dest/'presets';bank.mkdir()
    bank_manifest=[]
    for name,values in preset_bank(key).items():
        selected=session(key)
        for pid,v in zip(selected.values,values):selected.set(pid,v)
        slug=name.lower().replace(' ','-')
        (bank/(slug+'.forgepreset')).write_bytes(selected.preset())
        selected.export(bank/(slug+'.zip'))
        if SignalSession.open(bank/(slug+'.zip')).preset()!=selected.preset():raise ValueError('Preset reopen failed')
        if name!='Default':
            (presets/('catalog-'+slug+'.forgepreset')).write_bytes(selected.preset())
        bank_manifest.append({'name':name,'file':slug+'.zip','normalized':list(values),
                              'display':[{'label':d['labels'][i],'value':physical(key,i,v),'unit':DISPLAY[key][i][0]}
                                         for i,v in enumerate(values)]})
    (bank/'presets.json').write_text(json.dumps(bank_manifest,indent=2)+'\n',encoding='utf-8')
    s.export(dest/'project.zip');s.export_instant(dest/'instant.skellgraph')
    if SignalSession.open(dest/'project.zip').capsule()!=s.capsule():raise ValueError('Reopen failed')
    report={'schema':1,'name':d['name'],'registered_name':generic+' Signal DEV','description':d['description'],
            'uuid':d['uuid'],'controls':[{'id':p['id'],'slot':i,'label':d['labels'][i],'range':d['ranges'][i],
                'default':p['default'],'display_unit':DISPLAY[key][i][0],'display_min':DISPLAY[key][i][1],'display_max':DISPLAY[key][i][2]} for i,p in enumerate(m['parameters'])],
            'program_sha256':m['program_sha256'],'capsule_sha256':hashlib.sha256(s.capsule()).hexdigest(),
            'release_qualified':False,'physical_fl_studio':'NOT_RUN'}
    (dest/'product.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    return report

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination',type=Path)
    args=parser.parse_args();args.destination.mkdir(parents=True,exist_ok=False)
    for key in CATALOG:print(json.dumps(export(key,args.destination/key)),flush=True)
if __name__=='__main__':main()
