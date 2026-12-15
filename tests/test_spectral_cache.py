"""Independent spectral mask cache comparisons and dynamic magnitude response."""
import ctypes as c
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
from skellforge.factory_spectral_program import capsule,design_spectral,emit,choose_resolution

class Selection(unittest.TestCase):
    def test_failed_holdout_retains_baseline(self):
        # Deterministic mock checks the selection policy only, not DSP.
        x=[1.]*8;target=[1.]*8
        def render(blob,rate,x):
            n=int.from_bytes(blob[8:12],'little')
            return [0.]*n+[1.+(0 if rate==48000 and n==2048 else .1 if n==512 else .2)]*8
        q=choose_resolution(render,'out=1',[0.]*4,[(48000,x,target)],[(44100,x,target)])
        self.assertEqual(q['selected_size'],2048);self.assertEqual(q['accepted_size'],512)
        self.assertFalse(q['promoted']);self.assertEqual(q['latency_samples'],512)
        with self.assertRaises(ValueError):choose_resolution(render,'out=1',[0.]*4,[(48000,x,target)],[(44100,x,target)],max_latency=1)

@unittest.skipUnless(os.environ.get('FORGE_FFT_CACHE_TEST'),'Dedicated native cache qualification')
class Cache(unittest.TestCase):
    def test_cache_and_dynamic_masks(self):
        if not os.environ.get('FORGE_FFT_CACHE_WORKER'):
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-p','test_spectral_cache.py','-v'],
                    env=dict(os.environ,FORGE_FFT_CACHE_WORKER=tmp),check=True,timeout=180)
            return
        root=Path(os.environ['FORGE_FFT_CACHE_WORKER']);emit(root/'src')
        libs=[]
        for name in ('baseline','cached'):
            b=root/name
            cmd=['cmake','-S',str(root/'src'),'-B',str(b)]+(['-A','x64'] if os.name=='nt' else ['-DCMAKE_BUILD_TYPE=Release'])
            if name=='baseline':cmd+=['-DCMAKE_CXX_FLAGS='+('/DFORGE_SPECTRAL_NO_CACHE' if os.name=='nt' else '-DFORGE_SPECTRAL_NO_CACHE')]
            subprocess.run(cmd,check=True);subprocess.run(['cmake','--build',str(b),'--config','Release'],check=True)
            d=c.CDLL(str(next(b.rglob('forge-spectral.dll' if os.name=='nt' else 'libforge-spectral.so'))))
            d.forge_spectral_create.argtypes=[c.c_double,c.c_void_p,c.c_size_t];d.forge_spectral_create.restype=c.c_void_p
            d.forge_spectral_destroy.argtypes=[c.c_void_p];d.forge_spectral_destroy.restype=None
            d.forge_spectral_set.argtypes=[c.c_void_p,c.c_uint,c.c_double];d.forge_spectral_set.restype=c.c_int
            libs.append(d)
        design=design_spectral('reduce frequencies above 3000 Hz by 24 dB with 500 Hz transition')
        dynamic=design_spectral('reduce quiet spectral bins below 0.02 amplitude by 24 dB')
        def render(d,blob,rate,signal,bits=64,automate=False,timing=False):
            T=c.c_double if bits==64 else c.c_float;P=c.POINTER(T)
            fn=getattr(d,'forge_spectral_process'+str(bits));fn.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t];fn.restype=c.c_int
            h=d.forge_spectral_create(rate,blob,len(blob));self.assertTrue(h)
            try:
                result=[]
                for i in range(0,len(signal),256):
                    n=min(256,len(signal)-i);A=T*n;l,r=A(*signal[i:i+n]),A();u,v=A(),A()
                    if automate and i in (1024,4096,8192):
                        self.assertEqual(d.forge_spectral_set(h,0,.12 if i==4096 else .65),1)
                        self.assertEqual(d.forge_spectral_set(h,2,.8 if i==8192 else .1),1)
                    self.assertEqual(fn(h,(P*2)(l,r),(P*2)(u,v),n),1)
                    self.assertTrue(all(x==0 for x in v));result.extend(u)
                if not timing:return result
                A=T*4096;l,r=A(*signal[:4096]),A(*signal[:4096]);u,v=A(),A();ip=(P*2)(l,r);op=(P*2)(u,v)
                t=time.perf_counter_ns()
                for _ in range(48):self.assertEqual(fn(h,ip,op,4096),1)
                return (time.perf_counter_ns()-t)/(48*4096)
            finally:d.forge_spectral_destroy(h)
        cases=0
        for rate in (44100,48000,96000,192000):
            signal=[.1*math.sin(.2*i)+.05*math.cos(.43*i) for i in range(12288)]
            signal[0]=float('nan');signal[100]=float('inf')
            for size in (512,1024,2048):
                for spec in (design,dynamic):
                    blob=capsule(spec['source'],spec['defaults'],size)
                    for bits in (32,64):
                        a,b=(render(d,blob,rate,signal,bits,True) for d in libs)
                        self.assertEqual(a,b);self.assertTrue(all(math.isfinite(v) for v in b));cases+=1
        # Loud and very quiet bin-centred tones exercise magnitude masks.
        rate=48000;size=1024;f=rate*64/size
        blob=capsule(dynamic['source'],dynamic['defaults'],size)
        def gain(amp):
            x=[amp*math.sin(2*math.pi*f*i/rate) for i in range(24576)]
            y=render(libs[1],blob,rate,x+[0.]*size)[size:]
            return math.sqrt(sum(v*v for v in y[4096:-4096])/sum(v*v for v in x[4096:-4096]))
        loud,quiet=gain(.3),gain(.001)
        self.assertGreater(loud,.9);self.assertLess(quiet,.2)
        blob=capsule(design['source'],design['defaults'],1024)
        signal=[.15*math.sin(.13*i)+.1*math.cos(.41*i) for i in range(8192)]
        times=[[],[]]
        for order in ((0,1),(1,0),(0,1),(1,0),(0,1)):
            for j in order:times[j].append(render(libs[j],blob,48000,signal,timing=True))
        a,b=map(statistics.median,times)
        self.assertLess(b,a)
        print('PASS spectral mask cache',cases,'exact automation cases; loud/quiet gain',loud,quiet,'ns/stereo frame',a,b,'speedup',a/b,flush=True)
