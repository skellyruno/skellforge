import ctypes as c
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from skellforge.factory_signal_plugin import SignalSession,emit
from skellforge.factory_signal_ir import reference

class Event(c.Structure):
    _fields_=[('offset',c.c_uint32),('id',c.c_uint32),('value',c.c_double)]
class Contracts(unittest.TestCase):
    def test_adaptive_contract(self):
        from skellforge.factory_adaptive_dynamics import MODES,session,source
        from skellforge.factory_professional_dynamics import session as original
        for mode in MODES:
            self.assertEqual(session(mode).program[:8],b'SKSIG005')
        self.assertEqual(session('peak-fixed').program,original().program)
        self.assertEqual(len({session(m).manifest['processor_fuid'] for m in MODES}),4)
        with self.assertRaises(ValueError):source('rms-fixed',7.)

    def test_soft_knee_continuity(self):
        from skellforge.factory_professional_dynamics import gain_db,source,session
        for threshold in (-30.,-18.,-6.):
            for ratio in (1.,2.,8.):
                for boundary in (threshold-3,threshold+3):
                    e=1e-5;g=lambda x:gain_db(x,threshold,ratio)
                    self.assertAlmostEqual((g(boundary)-g(boundary-e))/e,(g(boundary+e)-g(boundary))/e,delta=1e-5)
                self.assertEqual(gain_db(threshold-3,threshold,ratio),0.)
                self.assertAlmostEqual(gain_db(threshold+6,threshold,ratio),-6*(1-1/ratio))
        self.assertEqual(session().program[:8],b'SKSIG005')
        with self.assertRaises(ValueError):source(0,3)

    def test_stereo_reference(self):
        from skellforge.factory_stereo_dynamics import session,oracle,DEFAULTS
        s=session();self.assertEqual(s.program[:8],b'SKSIG005')
        a,b=[.7]*1200,[.07]*1200
        expected=oracle(a,b,DEFAULTS,48000)
        self.assertEqual(reference(s.program,iter(a),DEFAULTS),reference(s.program,a,DEFAULTS))
        with self.assertRaises(ValueError):reference(s.program,a,DEFAULTS,peer_samples=b[:-1])
        for x,peer,want in ((a,b,expected[0]),(b,a,expected[1])):
            actual=reference(s.program,x,DEFAULTS,peer_samples=peer)
            self.assertLess(max(abs(u-v) for u,v in zip(actual,want)),1e-10)

    def test_identity_and_capsule(self):
        s=SignalSession('out = x*p0 + s0*(1-p0); s0 = x*p0 + s0*(1-p0)')
        id=next(iter(s.values));s.set(id,.25)
        self.assertEqual(s.snapshot().capsule(),s.capsule())
        self.assertEqual(s.snapshot().preset(),s.preset())
        changed=SignalSession('out = x*p0',s.spec['product_uuid'])
        self.assertNotEqual(changed.manifest['host_state_fingerprint'],s.manifest['host_state_fingerprint'])
        self.assertEqual(len(s.preset()),64)
        self.assertEqual(s.capsule()[:8],b'SKFGSG01')
        with self.assertRaises(ValueError):s.set(id,float('inf'))
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp)/'signal.zip';s.export(dest)
            self.assertEqual(SignalSession.open(dest).capsule(),s.capsule())
            with self.assertRaises(FileExistsError):s.export(dest)
        from skellforge.studio_instant_vst3 import graph_contract
        self.assertEqual(graph_contract(s)[2],s.capsule())
@unittest.skipUnless(os.environ.get('FORGE_SIGNAL_CAPSULE_TEST'),'Dedicated native capsule qualification')
class Compiled(unittest.TestCase):
    def test_native_automation_and_state(self):
        # Child owns all library handles; parent cleans on Windows after exit.
        if not os.environ.get('FORGE_CAPSULE_WORKER'):
            with tempfile.TemporaryDirectory() as tmp:
                env=dict(os.environ,FORGE_CAPSULE_WORKER=tmp)
                subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-p','test_factory_signal_plugin.py','-v'],env=env,check=True,timeout=180)
            return
        root=Path(os.environ['FORGE_CAPSULE_WORKER']);emit(root/'source')
        subprocess.run(['cmake','-S',str(root/'source'),'-B',str(root/'build')]+(['-A','x64'] if os.name=='nt' else ['-DCMAKE_BUILD_TYPE=Release']),check=True)
        subprocess.run(['cmake','--build',str(root/'build'),'--config','Release'],check=True)
        d=c.CDLL(str(next((root/'build').rglob('forge-signal.dll' if os.name=='nt' else 'libforge-signal.so'))))
        d.forge_signal_capsule_create.argtypes=[c.c_double,c.c_size_t,c.c_void_p,c.c_size_t];d.forge_signal_capsule_create.restype=c.c_void_p
        d.forge_signal_capsule_destroy.argtypes=[c.c_void_p];d.forge_signal_capsule_destroy.restype=None
        cases=0
        for source in ('out = x*p0 + s0*(1-p0); s0 = x*p0 + s0*(1-p0)','out = tanh(x*(1+4*p0))*(1-p1)+x*p1'):
            s=SignalSession(source);id=next(iter(s.values));s.set(id,.25);blob=s.capsule()
            def load(b,rate=48000,n=256):return d.forge_signal_capsule_create(rate,n,b,len(b))
            for offset,fmt,value in ((8,'<I',0),(96,'<I',0),(112,'<d',float('nan')),(144,'<d',1.1),(176,'<B',0)):
                bad=bytearray(blob);struct.pack_into(fmt,bad,offset,value);bad[-4:]=struct.pack('<I',zlib.crc32(bad[:-4])&0xffffffff)
                self.assertFalse(load(bytes(bad)))
            self.assertFalse(load(blob[:-1]));self.assertFalse(load(blob,rate=1000))
            for bits,T in ((32,c.c_float),(64,c.c_double)):
                P=c.POINTER(T);fn=getattr(d,'forge_signal_capsule_process'+str(bits))
                fn.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t,c.POINTER(Event),c.c_uint];fn.restype=c.c_int
                for rate in (44100,48000,96000,192000):
                    for n in (17,256):
                        a=load(blob,rate,n);b=load(blob,rate,n);self.assertTrue(a and b)
                        try:
                            x=(T*n)(*[.3*math.sin(i*.13) for i in range(n)]);y=(T*n)();u,v,w,z=(T*n)(),(T*n)(),(T*n)(),(T*n)()
                            ip=(P*2)(x,y);ev=Event(n//2,id,.8)
                            bad=Event(0,id,float('nan'))
                            self.assertEqual(fn(a,ip,(P*2)(u,v),n,c.byref(bad),1),0)
                            self.assertEqual(fn(a,ip,(P*2)(u,v),n,c.byref(ev),1),1)
                            # Identical split-block processing, with parameter change
                            # applied at the boundary via zero-frame automation.
                            for start,end in ((0,n//2),(n//2,n)):
                                if start:
                                    e=Event(0,id,.8);self.assertEqual(fn(b,None,None,0,c.byref(e),1),1)
                                ptr=lambda a:c.cast(c.byref(a,start*c.sizeof(T)),P)
                                self.assertEqual(fn(b,(P*2)(ptr(x),ptr(y)),(P*2)(ptr(w),ptr(z)),end-start,None,0),1)
                            self.assertEqual(bytes(u)+bytes(v),bytes(w)+bytes(z))
                            expected=reference(s.program,list(x)[:n//2],(.25,.5,.5,.5))
                            self.assertLess(max(abs(a-b) for a,b in zip(expected,u)),1e-6)
                            self.assertTrue(all(a==0 for a in v))
                            cases+=1
                        finally:d.forge_signal_capsule_destroy(a);d.forge_signal_capsule_destroy(b)
        print('PASS original equation plugin capsule:',cases,'native automation and split-block cases',flush=True)
        # Versioned stereo opcode: native stereo-linked compressor with
        # independent analytical oracle, distinct channels and automation.
        from skellforge.factory_stereo_dynamics import session,oracle,DEFAULTS
        stereo=session();blob=stereo.capsule()
        self.assertEqual(stereo.program[:8],b'SKSIG005')
        ids=list(stereo.values)
        def load_stereo(rate,n):
            return d.forge_signal_capsule_create(rate,n,blob,len(blob))
        # Reject a new opcode disguised as old bytecode, even with valid CRCs.
        corrupt=bytearray(blob);corrupt[176:184]=b'SKSIG004'
        plen=len(stereo.program)
        struct.pack_into('<I',corrupt,176+plen-4,zlib.crc32(corrupt[176:176+plen-4])&0xffffffff)
        struct.pack_into('<I',corrupt,len(corrupt)-4,zlib.crc32(corrupt[:-4])&0xffffffff)
        self.assertFalse(d.forge_signal_capsule_create(48000,256,bytes(corrupt),len(corrupt)))
        maximum=0.;stereo_cases=0
        for rate in (44100,48000,96000,192000):
            n=int(.14*rate)
            x=[.7*math.sin(i*.071) if i<n//2 else .05*math.sin(i*.12) for i in range(n)]
            y=[.06*math.cos(i*.13) if i<n//2 else .6*math.cos(i*.11) for i in range(n)]
            x[3]=float('nan');y[17]=float('inf')
            changes={n//3:((0,.1),(1,.9)),2*n//3:((0,.8),(1,.2))}
            for bits,T in ((32,c.c_float),(64,c.c_double)):
                P=c.POINTER(T);fn=getattr(d,'forge_signal_capsule_process'+str(bits))
                fn.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t,c.POINTER(Event),c.c_uint];fn.restype=c.c_int
                a=(T*n)(*x);b=(T*n)(*y)
                expected=oracle(list(a),list(b),DEFAULTS,rate,changes)
                rendered=[]
                for block in (17,256):
                    h=load_stereo(rate,block);self.assertTrue(h)
                    u,v=(T*n)(),(T*n)()
                    try:
                        for start in range(0,n,block):
                            end=min(start+block,n)
                            events=[Event(k-start,ids[j],value) for k,items in sorted(changes.items()) if start<=k<end for j,value in items]
                            buf=(Event*len(events))(*events)
                            ptr=lambda z:c.cast(c.byref(z,start*c.sizeof(T)),P)
                            self.assertEqual(fn(h,(P*2)(ptr(a),ptr(b)),(P*2)(ptr(u),ptr(v)),end-start,buf,len(events)),1)
                        error=max(abs(w-z) for actual,ref in zip((u,v),expected) for w,z in zip(actual,ref))
                        maximum=max(maximum,error)
                        self.assertLess(error,2e-6 if bits==32 else 1e-10)
                        for i in range(n):
                            if math.isfinite(a[i]) and math.isfinite(b[i]) and abs(a[i])>.01 and abs(b[i])>.01:
                                self.assertAlmostEqual(u[i]/a[i],v[i]/b[i],delta=2e-6)
                        rendered.append(bytes(u)+bytes(v));stereo_cases+=1
                    finally:d.forge_signal_capsule_destroy(h)
                self.assertEqual(*rendered)
        print('PASS stereo linked dynamics',stereo_cases,'native cases; max reference discrepancy',maximum,flush=True)
        from skellforge.factory_professional_dynamics import session as soft_session,oracle as soft_oracle,DEFAULTS as SOFT_DEFAULTS,optimize,qualify_preset
        soft=soft_session();soft_ids=list(soft.values)
        meter=d.forge_signal_capsule_read_state
        meter.argtypes=[c.c_void_p,c.c_uint,c.c_uint,c.POINTER(c.c_double)];meter.restype=c.c_int
        def render_soft(rate,l,r,p,events=None,block=256,bits=64,verify=False,make_session=soft_session,make_oracle=soft_oracle):
            T=c.c_double if bits==64 else c.c_float;P=c.POINTER(T);fn=getattr(d,'forge_signal_capsule_process'+str(bits))
            fn.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t,c.POINTER(Event),c.c_uint];fn.restype=c.c_int
            s=make_session();ids=list(s.values)
            for j,value in enumerate(p):s.set(ids[j],value)
            blob=s.capsule();h=d.forge_signal_capsule_create(rate,block,blob,len(blob));self.assertTrue(h)
            n=len(l);a,b,u,v=(T*n)(*l),(T*n)(*r),(T*n)(),(T*n)()
            ref=make_oracle(list(a),list(b),p,rate,events) if verify else None
            try:
                for start in range(0,n,block):
                    end=min(start+block,n)
                    ev=[Event(k-start,ids[j],value) for k,items in sorted((events or {}).items()) if start<=k<end for j,value in items]
                    buf=(Event*len(ev))(*ev);ptr=lambda z:c.cast(c.byref(z,start*c.sizeof(T)),P)
                    self.assertEqual(fn(h,(P*2)(ptr(a),ptr(b)),(P*2)(ptr(u),ptr(v)),end-start,buf,len(ev)),1)
                    if verify:
                        for channel in (0,1):
                            m=c.c_double(-1)
                            self.assertEqual(meter(h,channel,1,c.byref(m)),1)
                            self.assertAlmostEqual(m.value,ref[2][end-1],delta=1e-10)
                        self.assertEqual(meter(h,2,1,c.byref(m)),0)
                        self.assertEqual(meter(h,0,4,c.byref(m)),0)
                if verify:
                    self.assertLess(max(abs(x-y) for actual,want in zip((u,v),ref[:2]) for x,y in zip(actual,want)),2e-6 if bits==32 else 1e-10)
                return list(u),list(v)
            finally:d.forge_signal_capsule_destroy(h)
        soft_cases=0
        for rate in (44100,48000,96000,192000):
            n=int(.08*rate);l=[.6*math.sin(.17*i) for i in range(n)];r=[.05*math.cos(.22*i) for i in range(n)]
            l[7]=float('nan');r[17]=float('inf')
            events={n//3:((0,.05),(1,.95)),2*n//3:((0,.95),(1,.02))}
            for bits in (32,64):
                a=render_soft(rate,l,r,SOFT_DEFAULTS,events,17,bits,True)
                b=render_soft(rate,l,r,SOFT_DEFAULTS,events,256,bits,True)
                self.assertEqual(a,b);soft_cases+=2
        def fixture(rate,seed):
            # Distinct deterministic stereo burst patterns, no private audio.
            n=int(.16*rate)
            l=[];r=[]
            for i in range(n):
                t=i/rate;phase=(t*(9+seed%3)+seed*.137)%1.
                level=.82 if phase<.55 else .065
                l.append(level*math.sin(2*math.pi*(137+seed*13)*t+.17*seed))
                r.append(.73*level*math.cos(2*math.pi*(191+seed*7)*t+.11*seed))
            return rate,l,r
        train=[fixture(48000,3),fixture(48000,7)]
        frozen=optimize(render_soft,train)
        result=qualify_preset(render_soft,frozen,[fixture(44100,11),fixture(96000,17)])
        self.assertEqual(result['accepted'],frozen['plan']['candidate'] if result['promoted'] else frozen['plan']['baseline'])
        with self.assertRaises(ValueError):qualify_preset(render_soft,frozen,[train[0],fixture(96000,17)])
        print('PASS soft-knee dynamics and actual state metering',soft_cases,'native cases; objective preset search',
              len(frozen['plan']['trials']),'candidates', 'selected',frozen['plan']['candidate'],'result',result,flush=True)
        from skellforge.factory_adaptive_dynamics import MODES,session as adaptive_session,oracle as adaptive_oracle,discover as adaptive_discover,qualify as adaptive_qualify
        def render_adaptive(mode,makeup,rate,l,r,p,events=None,block=256,bits=64,verify=False):
            return render_soft(rate,l,r,p,events,block,bits,verify,
                make_session=lambda:adaptive_session(mode,makeup),
                make_oracle=lambda a,b,p,r,e:adaptive_oracle(mode,a,b,p,r,e,makeup))
        cases=0
        for mode in MODES:
            for rate in (44100,48000,96000,192000):
                n=int(.06*rate);l=[.72*math.sin(.14*i) for i in range(n)];r=[.08*math.cos(.21*i) for i in range(n)]
                l[3]=float('nan');r[7]=float('inf')
                events={n//2:((0,.2),(1,.8),(2,.1),(3,.9))}
                for bits in (32,64):
                    a=render_adaptive(mode,0.,rate,l,r,SOFT_DEFAULTS,events,17,bits,True)
                    b=render_adaptive(mode,0.,rate,l,r,SOFT_DEFAULTS,events,256,bits,True)
                    self.assertEqual(a,b);cases+=2
        frozen_adaptive=adaptive_discover(render_adaptive,[fixture(48000,23),fixture(48000,29)],(.75,.2,.3,.1))
        adaptive_result=adaptive_qualify(render_adaptive,frozen_adaptive,[fixture(44100,31),fixture(96000,37)])
        self.assertEqual(adaptive_result['accepted_mode'],frozen_adaptive['plan']['selected'] if adaptive_result['detector_promoted'] else 'peak-fixed')
        with self.assertRaises(ValueError):adaptive_qualify(render_adaptive,frozen_adaptive,[fixture(48000,23),fixture(96000,37)])
        print('PASS adaptive dynamics',cases,'native cases; modes',[(v['mode'],v['worst']) for v in frozen_adaptive['plan']['trials']],
              'selected',frozen_adaptive['plan']['selected'],'makeup proposal',frozen_adaptive['plan']['makeup_db'],'result',adaptive_result,flush=True)
        # Audio values can exceed full scale internally. A sum-before-scale
        # hybrid detector clips its intermediate at the IR's +/-32 bound.
        # Exercise the actual full sanitized input domain separately from
        # the discovery objective; never use the latter holdouts for tuning.
        headroom_cases=0
        for mode in MODES:
            for rate in (48000,96000):
                n=4096
                l=[31.5 if i<2048 else .02 for i in range(n)]
                r=[-28. if i<1536 else 29. if i<3072 else -.02 for i in range(n)]
                for bits in (32,64):
                    a=render_adaptive(mode,0.,rate,l,r,SOFT_DEFAULTS,block=17,bits=bits,verify=True)
                    b=render_adaptive(mode,0.,rate,l,r,SOFT_DEFAULTS,block=256,bits=bits,verify=True)
                    self.assertEqual(a,b);headroom_cases+=2
        print('PASS adaptive dynamics full sanitized-domain headroom',headroom_cases,'native cases',flush=True)
        # Keep the optimization opt-in until actual native A/B qualifies it.
        # Same compiler flags and source except a single schedule macro.
        import time,statistics
        opt_src=root/'shared-source';emit(opt_src)
        with (opt_src/'CMakeLists.txt').open('a',encoding='utf-8') as cm:
            cm.write('\ntarget_compile_definitions(forge-signal PRIVATE FORGE_SIGNAL_STEREO_SHARE=1)\n')
        subprocess.run(['cmake','-S',str(opt_src),'-B',str(root/'shared-build')]+(['-A','x64'] if os.name=='nt' else ['-DCMAKE_BUILD_TYPE=Release']),check=True)
        subprocess.run(['cmake','--build',str(root/'shared-build'),'--config','Release'],check=True)
        opt=c.CDLL(str(next((root/'shared-build').rglob('forge-signal.dll' if os.name=='nt' else 'libforge-signal.so'))))
        for lib in (d,opt):
            lib.forge_signal_capsule_create.argtypes=[c.c_double,c.c_size_t,c.c_void_p,c.c_size_t];lib.forge_signal_capsule_create.restype=c.c_void_p
            lib.forge_signal_capsule_destroy.argtypes=[c.c_void_p];lib.forge_signal_capsule_destroy.restype=None
            lib.forge_signal_capsule_read_state.argtypes=[c.c_void_p,c.c_uint,c.c_uint,c.POINTER(c.c_double)];lib.forge_signal_capsule_read_state.restype=c.c_int
        def native(lib,s,rate,block,bits,signal,events):
            T=c.c_float if bits==32 else c.c_double;P=c.POINTER(T)
            fn=getattr(lib,'forge_signal_capsule_process'+str(bits));fn.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t,c.POINTER(Event),c.c_uint];fn.restype=c.c_int
            blob=s.capsule();h=lib.forge_signal_capsule_create(rate,block,blob,len(blob));self.assertTrue(h)
            n=len(signal[0]);l,r,u,v=(T*n)(*signal[0]),(T*n)(*signal[1]),(T*n)(),(T*n)()
            ids=list(s.values);states=[]
            try:
                for start in range(0,n,block):
                    end=min(n,start+block)
                    items=[Event(k-start,ids[j],value) for k,rows in sorted(events.items()) if start<=k<end for j,value in rows]
                    buf=(Event*len(items))(*items);ptr=lambda z:c.cast(c.byref(z,start*c.sizeof(T)),P)
                    self.assertEqual(fn(h,(P*2)(ptr(l),ptr(r)),(P*2)(ptr(u),ptr(v)),end-start,buf,len(items)),1)
                    for ch in (0,1):
                        for slot in range(4):
                            val=c.c_double();self.assertEqual(lib.forge_signal_capsule_read_state(h,ch,slot,c.byref(val)),1);states.append(val.value)
                return bytes(u)+bytes(v),states
            finally:lib.forge_signal_capsule_destroy(h)
        # Include transitive and cyclic state dependence, local delay
        # ownership, non-shared input, unused state and actual Pro program.
        programs=[soft_session(),SignalSession('t0=stereo_peak*.25+s0*.75; out=x*t0; s0=t0'),
            SignalSession('t0=stereo_peak*.2+s0*.5+s1*.2; out=t0+x; s0=t0; s1=x*.1+s1*.7'),
            SignalSession('t0=stereo_peak*.2+s0*.5; out=t0+s1+x; s0=s1*.5+t0; s1=s0*.5+x*.1'),
            SignalSession('t0=delay(stereo_peak,.002); out=x+t0+s0; s0=t0*.1+s0*.5'),
            SignalSession('out=x*p0+s0*.7; s0=x*p0+s0*.7')]
        n=2049
        l=[.71*math.sin(.17*i) for i in range(n)];r=[.13*math.cos(.07*i) for i in range(n)]
        l[7]=float('nan');r[19]=float('inf')
        events={0:((0,.2),),501:((1,.9),(2,.4)),1701:((0,.8),)}
        equivalent=0
        for s in programs:
            for rate in (48000,96000):
                for block in (17,256):
                    for bits in (32,64):
                        self.assertEqual(native(d,s,rate,block,bits,(l,r),events),native(opt,s,rate,block,bits,(l,r),events))
                        equivalent+=1
        # Five alternating, prepared 32-bit timing pairs per rate. Render
        # identical repeated stereo workloads, reuse state and buffers.
        def prepared(lib,rate):
            T=c.c_float;P=c.POINTER(T);fn=lib.forge_signal_capsule_process32
            fn.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t,c.POINTER(Event),c.c_uint];fn.restype=c.c_int
            frames=4096;blob=soft_session().capsule()
            h=lib.forge_signal_capsule_create(rate,frames,blob,len(blob));self.assertTrue(h)
            l=(T*frames)(*[.72*math.sin(.13*i) for i in range(frames)]);r=(T*frames)(*[.09*math.cos(.07*i) for i in range(frames)])
            a,b=(T*frames)(),(T*frames)();ip=(P*2)(l,r);op=(P*2)(a,b)
            def measure():
                for _ in range(4):self.assertEqual(fn(h,ip,op,frames,None,0),1)
                start=time.perf_counter_ns()
                for _ in range(32):self.assertEqual(fn(h,ip,op,frames,None,0),1)
                return (time.perf_counter_ns()-start)/(frames*32)
            return h,measure
        timings=[]
        for rate in (48000,96000):
            bh,bm=prepared(d,rate);oh,om=prepared(opt,rate)
            try:
                aa=[];bb=[]
                for rep in range(5):
                    if rep%2:bb.append(om());aa.append(bm())
                    else:aa.append(bm());bb.append(om())
                timings.append({'rate':rate,'baseline_ns_frame':aa,'shared_ns_frame':bb,
                                'ratio':statistics.median(bb)/statistics.median(aa)})
            finally:d.forge_signal_capsule_destroy(bh);opt.forge_signal_capsule_destroy(oh)
        print('PASS shared stereo schedule',equivalent,'bit-identical output/state cases; timings',timings,
              'performance_gate',all(v['ratio']<=.95 for v in timings),flush=True)
        # Native audio quality research: new seeds and rates, separate from
        # the earlier rejected R9 makeup proposal. No retuning on holdout.
        from skellforge.factory_audio_quality import propose_makeup,qualify_makeup,tone_metrics
        def short_fixture(rate,seed):
            rr,l,r=fixture(rate,seed)
            return rr,l[:2048],r[:2048]
        def makeup_render(db,rate,l,r,p):
            return render_adaptive('peak-fixed',db,rate,l,r,p)
        mp=propose_makeup(makeup_render,[short_fixture(48000,43),short_fixture(48000,47)],(.75,.2,.3,.1))
        mq=qualify_makeup(makeup_render,mp,[short_fixture(44100,53),short_fixture(96000,59)])
        print('PASS intersample-aware native makeup campaign',mp,'result',mq,flush=True)
        def nonlinear_render(rate,x,drive):
            s=lambda:SignalSession('out=tanh(x*(1+4*p0))')
            a,_=render_soft(rate,x,[0.]*len(x),((drive-1)/4,0.,0.,0.),make_session=s)
            return a
        development=[(48000,71,.9,4.5),(48000,63,.8,3.5)]
        trial={factor:[tone_metrics(nonlinear_render,*row,factor) for row in development] for factor in (1,2,4)}
        selected=min(trial,key=lambda factor:(max(v['reference_error_db'] for v in trial[factor]),factor))
        unseen=[(44100,89,.85,4.2),(48000,97,.73,4.8)]
        comparison=[{'baseline':tone_metrics(nonlinear_render,*row,1),'candidate':tone_metrics(nonlinear_render,*row,selected)} for row in unseen]
        passed=selected!=1 and all(v['candidate']['reference_error_db']<v['baseline']['reference_error_db']-5 and
            v['candidate']['out_of_harmonic_energy_db']<v['baseline']['out_of_harmonic_energy_db']-5 for v in comparison)
        print('PASS offline nonlinear alias investigation',trial,'selected factor',selected,'holdout',comparison,
              'quality_gate',passed,'release_qualified',False,flush=True)
