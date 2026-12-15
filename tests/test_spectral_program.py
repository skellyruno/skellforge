import ctypes as c
import math
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
from skellforge.factory_spectral_program import capsule,design_spectral,emit,choose_resolution

class Contracts(unittest.TestCase):
    def test_design(self):
        a=design_spectral('Spectral: reduce frequencies above 3000 Hz by 24 dB with 500 Hz transition')
        self.assertEqual(capsule(a['source'],a['defaults'])[:8],b'SKFSP001')
        for s in ('out=delay(f,.1)','s0=f;out=s0','out=dt','out=x','out=__import__("os")'):
            with self.assertRaises(ValueError):capsule(s)
        with self.assertRaises(ValueError):capsule('out=1',size=4096)

@unittest.skipUnless(os.environ.get('FORGE_FFT_TEST'),'Dedicated native FFT qualification')
class Native(unittest.TestCase):
    def test_fft_and_selection(self):
        if not os.environ.get('FORGE_FFT_WORKER'):
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-p','test_spectral_program.py','-v'],env=dict(os.environ,FORGE_FFT_WORKER=tmp),check=True,timeout=180)
            return
        root=Path(os.environ['FORGE_FFT_WORKER']);emit(root/'src')
        subprocess.run(['cmake','-S',str(root/'src'),'-B',str(root/'build')]+(['-A','x64'] if os.name=='nt' else ['-DCMAKE_BUILD_TYPE=Release']),check=True)
        subprocess.run(['cmake','--build',str(root/'build'),'--config','Release'],check=True)
        d=c.CDLL(str(next((root/'build').rglob('forge-spectral.dll' if os.name=='nt' else 'libforge-spectral.so'))))
        d.forge_spectral_create.argtypes=[c.c_double,c.c_void_p,c.c_size_t];d.forge_spectral_create.restype=c.c_void_p
        d.forge_spectral_destroy.argtypes=[c.c_void_p];d.forge_spectral_destroy.restype=None
        d.forge_spectral_latency.argtypes=[c.c_void_p];d.forge_spectral_latency.restype=c.c_uint
        def render(blob,rate,x,bits=64,block=256):
            T=c.c_double if bits==64 else c.c_float;P=c.POINTER(T)
            fn=getattr(d,'forge_spectral_process'+str(bits));fn.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t];fn.restype=c.c_int
            h=d.forge_spectral_create(rate,blob,len(blob));self.assertTrue(h)
            self.assertEqual(d.forge_spectral_latency(h),int.from_bytes(blob[8:12],'little'))
            y=[]
            try:
                for start in range(0,len(x),block):
                    n=min(block,len(x)-start);A=T*n;l,r=A(*x[start:start+n]),A();u,v=A(),A()
                    self.assertEqual(fn(h,(P*2)(l,r),(P*2)(u,v),n),1)
                    self.assertTrue(all(a==0 for a in v));y.extend(u)
            finally:d.forge_spectral_destroy(h)
            return y
        rng=random.Random(37);x=[rng.uniform(-.5,.5) for _ in range(5000)]
        cases=0;worst=0.
        for rate in (44100,48000,96000,192000):
            for size in (512,1024,2048):
                blob=capsule('out=1',size=size)
                for bits in (32,64):
                    a=render(blob,rate,x+[0.]*size,bits,17);b=render(blob,rate,x+[0.]*size,bits,256)
                    self.assertEqual(a,b)
                    error=max(abs(v-w) for v,w in zip(a[size:],x));worst=max(worst,error)
                    self.assertLess(error,4e-8 if bits==32 else 1e-12)
                    self.assertLess(max(abs(v) for v in a[:size]),1e-12)
                    cases+=1
        a=design_spectral('reduce frequencies above 3000 Hz by 24 dB with 500 Hz transition')
        blob=capsule(a['source'],a['defaults'],1024)
        def gain(f):
            x=[.2*math.sin(2*math.pi*f*i/48000) for i in range(24000)]
            y=render(blob,48000,x+[0.]*1024)[1024:]
            return math.sqrt(sum(v*v for v in y[4096:-4096])/sum(v*v for v in x[4096:-4096]))
        low,high=gain(750),gain(9000)
        self.assertAlmostEqual(low,1.,places=4);self.assertAlmostEqual(high,10**(-24/20),places=4)
        # A separate target is an ideal two-tone split, not an output of the
        # candidate. Close frequencies make the resolution trade-off measurable.
        def fixture(rate,lo,hi,phase):
            x=[];target=[]
            for i in range(16000):
                env=min(1.,i/2048,(15999-i)/2048)
                l=.2*math.sin(2*math.pi*lo*i/rate+phase)*env
                h=.2*math.sin(2*math.pi*hi*i/rate+.3)*env
                x.append(l+h);target.append(l+h*10**(-24/20))
            return rate,x,target
        q=design_spectral('reduce frequencies above 3000 Hz by 24 dB with 100 Hz transition')
        report=choose_resolution(render,q['source'],q['defaults'],[fixture(48000,2880,3180,.1)],[fixture(44100,2850,3220,.7)])
        self.assertTrue(report['promoted'])
        print('PASS FFT reconstruction',cases,'cases; max error',worst,'low/high gain',low,high,'resolution selection',report,flush=True)
