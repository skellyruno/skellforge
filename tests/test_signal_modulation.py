"""Test original feedback and modulated delay designs through the native runtime."""
import ctypes as c
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from skellforge.factory_signal_design import design,control_hints
from skellforge.factory_signal_plugin import emit
ECHO='Design: feedback echo after 25 ms with 50% feedback and 100% wet'
CHORUS='Design: chorus at 0.8 Hz with depth 3 ms and 100% wet'
class Contract(unittest.TestCase):
    def test_designs(self):
        self.assertEqual(design(ECHO).session().program[:8],b'SKSIG004')
        self.assertEqual(design(CHORUS).session().program[:8],b'SKSIG004')
        self.assertEqual(control_hints(design(CHORUS).source)[0],('Rate',.1,5.,'Hz'))
        for prompt in ('Design: feedback echo after 100 ms with 101% feedback and 30% wet',
                       'Design: chorus at 9 Hz with depth 3 ms and 50% wet'):
            with self.assertRaises(ValueError):design(prompt)
@unittest.skipUnless(os.environ.get('FORGE_MODULATION_TEST'),'Dedicated native modulation qualification')
class Native(unittest.TestCase):
    def test_feedback_and_modulation(self):
        if not os.environ.get('FORGE_MODULATION_WORKER'):
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-p','test_signal_modulation.py','-v'],env=dict(os.environ,FORGE_MODULATION_WORKER=tmp),check=True,timeout=180)
            return
        root=Path(os.environ['FORGE_MODULATION_WORKER']);emit(root/'source')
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
        cases=0;max_mod_error=0.
        for rate in (44100,48000,96000,192000):
            # Exact 20ms integer delay at every rate. Check first six echoes,
            # decay and the absence of a dry impulse at full wet.
            s=design(ECHO.replace('25 ms','20 ms')).session()
            n=round(rate*.15);x=[1.]+[0.]*(n-1)
            for bits in (32,64):
                y=render(s,rate,x,bits);lag=round(rate*.02)
                for j in range(1,7):self.assertAlmostEqual(y[lag*j],.5**(j-1),places=6)
                self.assertEqual(y[0],0.)
                self.assertLess(max(abs(v) for i,v in enumerate(y) if i%lag),1e-6)
                cases+=1
            # Independent analytic LFO phase and cubic taps on source history.
            # 1.3s traverses a full LFO cycle, including many ring wraps.
            s=design(CHORUS).session();n=round(rate*1.3)
            signal=[.1*math.sin(2*math.pi*1373*i/rate) for i in range(n)]
            for bits in (32,64):
                y=render(s,rate,signal,bits)
                def read(i):return signal[i] if i>=0 else 0.
                error=0.
                for i in range(n):
                    delay=(.015+.003*math.sin(2*math.pi*.8*i/rate))*rate
                    whole=int(delay);t=delay-whole;j=i-whole
                    a,b,c0,d0=read(j+1),read(j),read(j-1),read(j-2)
                    expected=b+.5*t*(c0-a+t*(2*a-5*b+4*c0-d0+t*(3*(b-c0)+d0-a)))
                    error=max(error,abs(y[i]-expected))
                self.assertLess(error,2e-6)
                max_mod_error=max(max_mod_error,error)
                cases+=1
        print('PASS feedback and modulated delay',cases,'independent impulse/LFO cases; max modulation error',max_mod_error,flush=True)
