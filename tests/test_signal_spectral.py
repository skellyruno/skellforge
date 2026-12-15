"""Native frequency response and cubic delay qualification."""
import ctypes as c
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from skellforge.factory_signal_design import design,control_hints
from skellforge.factory_signal_ir import compile_signal,reference
from skellforge.factory_signal_plugin import SignalSession,emit
class Contract(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(compile_signal('out=delay(x,.1)')[:8],b'SKSIG003')
        self.assertEqual(compile_signal('out=delay_cubic(x,.1)')[:8],b'SKSIG004')
        d=design('Design: bandpass at 1000 Hz with Q 1')
        self.assertEqual(d.session().program[:8],b'SKSIG004')
        self.assertEqual(control_hints(d.source)[0],('Frequency',100.,8000.,'Hz'))
        self.assertEqual(design('Design: cubic delay by 12 ms').session().program[:8],b'SKSIG004')
@unittest.skipUnless(os.environ.get('FORGE_SPECTRAL_TEST'),'Dedicated native spectral qualification')
class Native(unittest.TestCase):
    def test_response(self):
        if not os.environ.get('FORGE_SPECTRAL_WORKER'):
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-p','test_signal_spectral.py','-v'],env=dict(os.environ,FORGE_SPECTRAL_WORKER=tmp),check=True,timeout=180)
            return
        root=Path(os.environ['FORGE_SPECTRAL_WORKER']);emit(root/'source')
        subprocess.run(['cmake','-S',str(root/'source'),'-B',str(root/'build')]+(['-A','x64'] if os.name=='nt' else ['-DCMAKE_BUILD_TYPE=Release']),check=True)
        subprocess.run(['cmake','--build',str(root/'build'),'--config','Release'],check=True)
        d=c.CDLL(str(next((root/'build').rglob('forge-signal.dll' if os.name=='nt' else 'libforge-signal.so'))))
        d.forge_signal_capsule_create.argtypes=[c.c_double,c.c_size_t,c.c_void_p,c.c_size_t];d.forge_signal_capsule_create.restype=c.c_void_p
        d.forge_signal_capsule_destroy.argtypes=[c.c_void_p];d.forge_signal_capsule_destroy.restype=None
        def render(s,rate,signal,bits,block=256):
            T=c.c_float if bits==32 else c.c_double;P=c.POINTER(T)
            fn=getattr(d,'forge_signal_capsule_process'+str(bits))
            fn.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t,c.c_void_p,c.c_uint];fn.restype=c.c_int
            blob=s.capsule();h=d.forge_signal_capsule_create(rate,block,blob,len(blob));self.assertTrue(h)
            result=[]
            try:
                for i in range(0,len(signal),block):
                    n=min(block,len(signal)-i);A=T*n;a,b=A(*signal[i:i+n]),A();u,v=A(),A()
                    self.assertEqual(fn(h,(P*2)(a,b),(P*2)(u,v),n,None,0),1)
                    self.assertTrue(all(x==0 for x in v));result.extend(u)
            finally:d.forge_signal_capsule_destroy(h)
            return result
        cases=0
        for rate in (44100,48000,96000,192000):
            for mode in ('lowpass','highpass','bandpass'):
                s=design(f'Design: {mode} at 1000 Hz with Q 0.707').session()
                for f in (250,1000,4000):
                    x=[.05*math.sin(2*math.pi*f*i/rate) for i in range(round(rate*.12))]
                    w=math.tan(math.pi*f/rate)/math.tan(math.pi*1000/rate)
                    gain=1/math.sqrt((1-w*w)**2+(w/.707)**2)
                    gain*=1 if mode=='lowpass' else w*w if mode=='highpass' else w
                    for bits in (32,64):
                        y=render(s,rate,x,bits)
                        n=round(rate*.04);actual=math.sqrt(sum(v*v for v in y[-n:])/sum(v*v for v in x[-n:]))
                        self.assertAlmostEqual(actual,gain,places=5);cases+=1
        # Half-sample delay at 48 kHz, test frequency-dependent attenuation.
        linear=SignalSession('out=delay(x,dt*10.5)')
        cubic=SignalSession('out=delay_cubic(x,dt*10.5)')
        x=[.1*math.sin(2*math.pi*12000*i/48000) for i in range(4800)]
        a,b=(render(s,48000,x,64) for s in (linear,cubic))
        rms=lambda y:math.sqrt(sum(v*v for v in y[-2400:])/sum(v*v for v in x[-2400:]))
        self.assertAlmostEqual(rms(a),math.sqrt(.5),places=8)
        self.assertGreater(rms(b),rms(a));self.assertAlmostEqual(rms(b),.88388347648,places=8)
        impulse=[1.]+[0.]*511
        self.assertEqual(render(cubic,48000,impulse,64,17),render(cubic,48000,impulse,64,256))
        expected=reference(cubic.program,impulse,(.5,)*4,rate=48000)
        self.assertLess(max(abs(a-b) for a,b in zip(render(cubic,48000,impulse,64),expected)),1e-12)
        print('PASS spectral filter',cases,'independent response cases; fractional delay gain linear/cubic',rms(a),rms(b),flush=True)
