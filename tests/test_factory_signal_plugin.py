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
