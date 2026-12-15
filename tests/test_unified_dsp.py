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
