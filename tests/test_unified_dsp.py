import ctypes as c
import math
import os
from pathlib import Path
import random
import subprocess
import tempfile
import sys
import unittest
import zlib
import struct
from skellforge.factory_unified_dsp import Stage,compile_graph,design_graph,battle_graph,emit

class Contracts(unittest.TestCase):
    def test_graph_contract(self):
        a=Stage('a','signal','out=x*p0',(.5,0.,0.,0.))
        b=Stage('b','spectral','out=1',size=1024)
        g=compile_graph([a,b]);q=compile_graph([b,a])
        self.assertEqual(g['latency_samples'],1024)
        self.assertEqual({x['key']:x['id'] for x in g['controls']},{x['key']:x['id'] for x in q['controls']})
        self.assertNotEqual(g['sha256'],q['sha256'])
        self.assertEqual(len(design_graph('spectral: remove rumble; signal: soft clip with drive 2')['stages']),2)
        for stages in ([],[a,a],[Stage('a','signal','out=x',wet=2.)],[Stage('a','unknown','out=x')]):
            with self.assertRaises(ValueError):compile_graph(stages)

@unittest.skipUnless(os.environ.get('FORGE_UNIFIED_TEST'),'Native unified graph qualification')
class Native(unittest.TestCase):
    def test_native(self):
        if not os.environ.get('FORGE_UNIFIED_WORKER'):
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-p','test_unified_dsp.py','-v'],env=dict(os.environ,FORGE_UNIFIED_WORKER=tmp),check=True,timeout=180)
            return
        if os.environ.get('FORGE_UNIFIED_WORKER'):
            root=Path(os.environ['FORGE_UNIFIED_WORKER']);emit(root/'src')
            subprocess.run(['cmake','-S',str(root/'src'),'-B',str(root/'build')]+
                           (['-A','x64'] if os.name=='nt' else ['-DCMAKE_BUILD_TYPE=Release']),check=True)
            subprocess.run(['cmake','--build',str(root/'build'),'--config','Release'],check=True)
            d=c.CDLL(str(next((root/'build').rglob('forge-unified.dll' if os.name=='nt' else 'libforge-unified.so'))))
            d.forge_graph_create.argtypes=[c.c_double,c.c_uint,c.c_void_p,c.c_size_t];d.forge_graph_create.restype=c.c_void_p
            d.forge_graph_destroy.argtypes=[c.c_void_p];d.forge_graph_destroy.restype=None
            d.forge_graph_latency.argtypes=[c.c_void_p];d.forge_graph_latency.restype=c.c_uint
            d.forge_graph_set.argtypes=[c.c_void_p,c.c_uint,c.c_uint,c.c_double];d.forge_graph_set.restype=c.c_int
            def render(blob,rate,x,bits=64,block=256,events=(),inplace=False):
                T=c.c_double if bits==64 else c.c_float;P=c.POINTER(T)
                fn=getattr(d,'forge_graph_process'+str(bits));fn.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t];fn.restype=c.c_int
                h=d.forge_graph_create(rate,block,blob,len(blob));self.assertTrue(h)
                y=[];pos=0;ev=dict(events)
                try:
                    self.assertEqual(fn(h,None,None,block+1),0)
                    self.assertEqual(fn(h,None,None,0),1)
                    while pos<len(x):
                        if pos in ev:
                            for stage,slot,value in ev[pos]:self.assertEqual(d.forge_graph_set(h,stage,slot,value),1)
                        n=min(block,len(x)-pos,min((p-pos for p in ev if p>pos),default=block))
                        A=T*n;l,r=A(*x[pos:pos+n]),A();u,v=(l,r) if inplace else (A(),A())
                        self.assertEqual(fn(h,(P*2)(l,r),(P*2)(u,v),n),1)
                        self.assertTrue(all(a==0 for a in v));y.extend(u);pos+=n
                finally:d.forge_graph_destroy(h)
                return y
            rng=random.Random(17);x=[rng.uniform(-.5,.5) for _ in range(4000)]
            g=compile_graph([Stage('gain','signal','out=x*.5'),Stage('fft','spectral','out=1',size=512,wet=.3),
                             Stage('echo','signal','out=x*.8+delay(x,.01)*.2')])
            cases=0;worst=0.
            for rate in (44100,48000,96000,192000):
                for bits in (32,64):
                    y=render(g['capsule'],rate,x+[0.]*512,bits,17)
                    self.assertEqual(y,render(g['capsule'],rate,x+[0.]*512,bits,256,inplace=True))
                    lag=round(rate*.01)
                    expected=[.4*v+(.1*x[i-lag] if i>=lag else 0.) for i,v in enumerate(x)]
                    error=max(abs(a-b) for a,b in zip(y[512:],expected));worst=max(worst,error)
                    self.assertLess(error,1e-7 if bits==32 else 1e-11);cases+=1
            # Wet automation must preserve the latency-aligned dry history.
            g=compile_graph([Stage('fft','spectral','out=1',size=512)])
            events=[(1000,[(0,4,0.)]),(2000,[(0,4,.4)])]
            a=render(g['capsule'],48000,x+[0.]*512,events=events,block=17)
            b=render(g['capsule'],48000,x+[0.]*512,events=events,block=256)
            self.assertEqual(a,b);self.assertLess(max(abs(u-v) for u,v in zip(a[512:],x)),1e-12)
            for blob in (g['capsule'][:-1],g['capsule']+b'x'):
                self.assertFalse(d.forge_graph_create(48000,256,blob,len(blob)))
            bad=bytearray(g['capsule']);bad[12:16]=struct.pack('<I',99);bad[-4:]=struct.pack('<I',zlib.crc32(bad[:-4])&0xffffffff)
            self.assertFalse(d.forge_graph_create(48000,256,bytes(bad),len(bad)))
            print('PASS unified native graph',cases,'rate/precision cases; max error',worst,'automation and malformed capsule checks',flush=True)
            # Independent target: remove a high-frequency tone before
            # nonlinear processing. Reversing order produces intermodulation.
            def fixture(rate,phase):
                x=[];y=[]
                for i in range(12000):
                    env=min(1.,i/1024,(11999-i)/1024)
                    lo=.35*math.sin(2*math.pi*500*i/rate+phase)*env
                    hi=.45*math.sin(2*math.pi*9000*i/rate+.2)*env
                    x.append(lo+hi);y.append(math.tanh(3*lo)/math.tanh(3))
                return rate,x,y
            stages=[Stage('warm','signal','out=tanh(3*x)/tanh(3)'),
                    Stage('clean','spectral','out=1-min(1,max(0,(f-.02)/.01))',size=512)]
            q=battle_graph(lambda b,r,x:render(b,r,x),stages,[fixture(48000,.1)],
                           [fixture(44100,.7),fixture(48000,1.2)],max_latency_ms=25)
            self.assertTrue(q['promoted'],q['candidate_holdout_errors'])
            self.assertEqual(q['accepted']['stages'][0].key,'clean')
            self.assertLess(max(q['accepted_holdout_errors']),.95*max(q['baseline_holdout_errors']))
            print('PASS whole-chain native architecture battle',q['candidate_count'],
                  q['baseline_holdout_errors'],q['accepted_holdout_errors'],
                  [s.key for s in q['accepted']['stages']],flush=True)
            # Obtain source evidence from the actual native spectral engine,
            # rather than constructing a synthetic "qualified" record.
            from skellforge.factory_spectral_discovery import discover
            from skellforge.factory_discovery_memory import DiscoveryMemory
            from skellforge.factory_transfer_intelligence import transfer,import_structure
            from skellforge.factory_signal_ir import compile_signal
            def wrap(kind,blob,params):
                data=struct.pack('<8sI',b'SKFUG001',1)+struct.pack('<II5d',kind,len(blob),*params,1.)+blob
                return data+struct.pack('<I',zlib.crc32(data)&0xffffffff)
            def spectral(blob,rate,x):
                return render(wrap(2,blob,struct.unpack_from('<4d',blob,20)),rate,x)
            def signal(blob,rate,x):
                return render(wrap(1,blob,(0.,)*4),rate,x)
            def narrow(rate,offset,phase):
                tones=((300+offset,.22,10**(-12/20)),(455+offset,.17,1.),
                       (4000+offset,.18,10**(-12/20)),(5500+offset,.16,1.),(1000,.15,1.))
                a=[];b=[]
                for i in range(10000):
                    env=min(1.,i/1024,(9999-i)/1024)
                    parts=[amp*math.sin(2*math.pi*f*i/rate+phase*(j+1))*env for j,(f,amp,gain) in enumerate(tones)]
                    a.append(sum(parts));b.append(sum(v*t[2] for v,t in zip(parts,tones)))
                return rate,a,b
            archive=DiscoveryMemory(root/'transfer-memory')
            source=discover(spectral,'reduce muddiness and tame harsh highs',
                            [narrow(48000,0,.11)],[narrow(44100,5,.37),narrow(48000,-5,.83)],
                            max_latency_ms=25,structural_budget=120,memory=archive)
            self.assertTrue(source['promoted'])
            evidence=archive.records()[0]
            self.assertIn('smoothstep',import_structure(evidence)['shapes'])
            corrupt={**evidence,'winner':{**evidence['winner'],'sha256':'0'*64}}
            with self.assertRaises(ValueError):import_structure(corrupt)
            # Independent mathematical targets use nested smoothstep in an
            # envelope domain, not a spectral mask. Two different DSP tasks.
            def temporal(domain,rate,phase,period,amp):
                x=[];y=[];state=0.;a=math.exp(-1/(rate*.015))
                for i in range(8000):
                    level=amp if (i//period)%2 else .08
                    v=level*math.sin(2*math.pi*193*i/rate+phase)
                    state=abs(v)*(1-a)+state*a
                    t=min(1.,2*state);t=t*t*(3-2*t);t=t*t*(3-2*t)
                    if domain=='dynamics':target=v*(1-.5*t)
                    else:
                        drive=1+2*t;target=math.tanh(v*drive)/math.tanh(drive)
                    x.append(v);y.append(target)
                return rate,x,y
            for index,domain in enumerate(('dynamics','saturation')):
                training=[temporal(domain,48000,.2+index,800,.8)]
                held=[temporal(domain,44100,.7+index,1000,.65),
                      temporal(domain,96000,1.1+index,1400,.9)]
                result=transfer(signal,evidence,domain,training,held)
                self.assertTrue(result['promoted'],result['selected'])
                self.assertEqual(result['accepted']['shape'],'smoothstep')
                self.assertEqual(result['accepted']['depth'],2)
                self.assertLess(max(result['accepted_holdout_errors']),1e-10)
                blob=wrap(1,compile_signal(result['accepted']['source']),(0.,)*4)
                for bits in (32,64):
                    for rate,x,y in held:
                        self.assertEqual(render(blob,rate,x,bits,17),render(blob,rate,x,bits,256))
                with self.assertRaisesRegex(ValueError,'Reused'):
                    transfer(signal,evidence,domain,training,training)
                print('PASS cross-domain native transfer',domain,
                      {k:result[k] for k in ('baseline_candidates','transfer_candidates','baseline_holdout_errors',
                                              'accepted_holdout_errors','promoted')},result['accepted']['sha256'],flush=True)
