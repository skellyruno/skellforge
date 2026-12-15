"""Independent delay memory, fractional impulse response and feedback tests."""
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
from skellforge.factory_signal_ir import compile_signal,reference
from skellforge.factory_signal_plugin import SignalSession,emit,HEADER,PARAMS
from skellforge.factory_signal_design import design

class Contract(unittest.TestCase):
    def test_locals_and_versions(self):
        self.assertEqual(compile_signal('t0 = x*p0; out = t0+t0'),compile_signal('out = x*p0+x*p0'))
        self.assertEqual(compile_signal('out = delay(x,.0105)')[:8],b'SKSIG003')
        self.assertEqual(compile_signal('out = x')[:8],b'SKSIG001')
        self.assertEqual(compile_signal('out = exp(-dt)')[:8],b'SKSIG002')
        for bad in ('t0=x; t0=x; out=t0','out=t1; t1=x','out=delay(x)','out=delay(x,.01,.02)',
                    'out=delay(x,.01)+delay(x,.02)+delay(x,.03)+delay(x,.04)+delay(x,.05)'):
            with self.assertRaises(ValueError,msg=bad):compile_signal(bad)
        self.assertEqual(design('Design: echo after 100 ms at 30% wet').session().program[:8],b'SKSIG003')
@unittest.skipUnless(os.environ.get('FORGE_DELAY_TEST'),'Dedicated compiled delay qualification')
class Native(unittest.TestCase):
    def test_native_delay_memory(self):
        if not os.environ.get('FORGE_DELAY_WORKER'):
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-p','test_signal_delay.py','-v'],
                    env=dict(os.environ,FORGE_DELAY_WORKER=tmp),check=True,timeout=180)
            return
        root=Path(os.environ['FORGE_DELAY_WORKER']);emit(root/'source')
        subprocess.run(['cmake','-S',str(root/'source'),'-B',str(root/'build')]+(['-A','x64'] if os.name=='nt' else ['-DCMAKE_BUILD_TYPE=Release']),check=True)
        subprocess.run(['cmake','--build',str(root/'build'),'--config','Release'],check=True)
        d=c.CDLL(str(next((root/'build').rglob('forge-signal.dll' if os.name=='nt' else 'libforge-signal.so'))))
        d.forge_signal_capsule_create.argtypes=[c.c_double,c.c_size_t,c.c_void_p,c.c_size_t];d.forge_signal_capsule_create.restype=c.c_void_p
        d.forge_signal_capsule_destroy.argtypes=[c.c_void_p];d.forge_signal_capsule_destroy.restype=None
        cases=0
        for source in ('out = delay(x,.0105)','t0=delay(s0,.01); out=x+.5*t0; s0=x+.5*t0','out=delay(x,.25)'):
            s=SignalSession(source);blob=s.capsule()
            for rate in (44100,48000,96000,192000):
                # More than a complete ring revolution at every rate.
                n=round(rate*.55)
                for bits,T in ((32,c.c_float),(64,c.c_double)):
                    P=c.POINTER(T);fn=getattr(d,'forge_signal_capsule_process'+str(bits))
                    fn.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t,c.c_void_p,c.c_uint];fn.restype=c.c_int
                    def render(block):
                        h=d.forge_signal_capsule_create(rate,block,blob,len(blob));self.assertTrue(h)
                        result=[]
                        try:
                            for start in range(0,n,block):
                                count=min(block,n-start);A=T*count
                                a,b=A(),A();u,v=A(),A()
                                if start==0:a[0]=1.
                                if start<=n//2<start+count:a[n//2-start]=.5
                                self.assertEqual(fn(h,(P*2)(a,b),(P*2)(u,v),count,None,0),1)
                                self.assertTrue(all(x==0 for x in v));result.extend(u)
                        finally:d.forge_signal_capsule_destroy(h)
                        return result
                    a,b=render(17),render(256);self.assertEqual(a,b)
                    inp=[0.]*n;inp[0]=1.;inp[n//2]=.5
                    expected=reference(s.program,inp,(.5,)*4,rate=rate)
                    self.assertLess(max(abs(x-y) for x,y in zip(a,expected)),1e-6 if bits==32 else 1e-10)
                    if 's0' in source:
                        lag=round(rate*.01)+1
                        self.assertAlmostEqual(a[lag],.5,places=5);self.assertAlmostEqual(a[2*lag],.25,places=5)
                    else:
                        lag=(.25 if '.25' in source else .0105)*rate;whole=int(lag)
                        self.assertAlmostEqual(a[whole],1-(lag-whole),places=5)
                        self.assertAlmostEqual(a[whole+1],lag-whole,places=5)
                    cases+=1
            # Recompute both checksums after downgrading bytecode version;
            # runtime must reject op 16 under old SKSIG002 semantics.
            tampered=bytearray(blob);off=HEADER.size+PARAMS.size
            tampered[off:off+8]=b'SKSIG002'
            tampered[-8:-4]=struct.pack('<I',zlib.crc32(tampered[off:-8])&0xffffffff)
            tampered[-4:]=struct.pack('<I',zlib.crc32(tampered[:-4])&0xffffffff)
            self.assertFalse(d.forge_signal_capsule_create(48000,256,bytes(tampered),len(tampered)))
        print('PASS original delay language:',cases,'native fractional impulse, feedback, wrap and block-invariance cases',flush=True)
