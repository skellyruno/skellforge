import ctypes as c
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from skellforge.factory_instant import descriptor,emit,BIND
from skellforge.factory_live_prompt import compile_prompt
from skellforge.factory_qualify import build_one,compiler_for
ns={};exec(BIND,ns);prepare=ns['prepare_instant']
class Event(c.Structure):
    _fields_=[('offset',c.c_uint32),('id',c.c_uint32),('value',c.c_double)]
class Instant(unittest.TestCase):
    @unittest.skipUnless(os.environ.get('FORGE_INSTANT_TEST'),'Dedicated real native runtime test')
    def test_compiled_graph_parity(self):
        # Run DLL-loading parity in a separate process. Windows retains DLL
        # file locks for the lifetime of the loader; the parent owns cleanup.
        if os.environ.get('FORGE_INSTANT_WORKER')!='1':
            with tempfile.TemporaryDirectory() as tmp:
                env=dict(os.environ,FORGE_INSTANT_WORKER='1',FORGE_INSTANT_ROOT=tmp)
                subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-p','test_factory_instant.py','-v'],env=env,check=True,timeout=240)
            return
        tmp=os.environ['FORGE_INSTANT_ROOT']
        root=Path(tmp);emit(root/'instant')
        subprocess.run(['cmake','-S',str(root/'instant'),'-B',str(root/'build')]+(['-A','x64'] if sys.platform=='win32' else ['-DCMAKE_BUILD_TYPE=Release']),check=True)
        subprocess.run(['cmake','--build',str(root/'build'),'--config','Release','--parallel','2'],check=True)
        lib=next((root/'build').rglob('forge-instant.dll' if sys.platform=='win32' else 'libforge-instant.so'))
        d=c.CDLL(str(lib))
        total=0
        for i,prompt in enumerate(('Build a plugin with EQ (gain 4 dB), compressor and saturation',
                                  'Build a plugin: saturation (drive 2x); EQ (frequency 2 kHz); EQ (gain -4 dB)')):
            files,m,_=compile_prompt(prompt,'5bfbf199-4ee3-48cc-abdd-b028cc8aa9e4')
            ref=c.CDLL(str(build_one(root/('ref'+str(i)),files,m,compiler_for())))
            ds=descriptor(m)
            ref.forge_host_create.argtypes=[c.c_double,c.c_size_t];ref.forge_host_create.restype=c.c_void_p
            for bits,T in ((32,c.c_float),(64,c.c_double)):
                ptr=c.POINTER(T)
                a=getattr(ref,'forge_host_process'+str(bits));b=getattr(d,'forge_instant_process'+str(bits))
                for fn in (a,b):fn.argtypes=[c.c_void_p,c.POINTER(ptr),c.POINTER(ptr),c.c_size_t,c.POINTER(Event),c.c_uint];fn.restype=c.c_int
                for rate in (44100,48000,96000,192000):
                    for n in (17,256):
                        h=ref.forge_host_create(rate,n);j=prepare(d,rate,n,ds);self.assertTrue(h and j)
                        try:
                            for k in range(12):
                                x=(T*n)(*[.4*math.sin(.13*(k*n+z)) for z in range(n)])
                                y=(T*n)(*[.3*math.cos(.22*(k*n+z)) for z in range(n)])
                                if k==0:x[0]=float('nan');y[0]=float('inf')
                                ip=(ptr*2)(x,y);l,r,u,v=(T*n)(),(T*n)(),(T*n)(),(T*n)()
                                ev=(Event*len(m['parameters']))(*[Event(n//2,p['id'],.8 if p['normalized_default']<.5 else .2) for p in m['parameters']])
                                e=ev if k==4 else None;count=len(ev) if k==4 else 0
                                self.assertEqual(a(h,ip,(ptr*2)(l,r),n,e,count),1)
                                self.assertEqual(b(j,ip,(ptr*2)(u,v),n,e,count),1)
                                self.assertEqual(bytes(l)+bytes(r),bytes(u)+bytes(v))
                                if k==2:
                                    bad=Event(0,m['parameters'][0]['id'],float('nan'));before=bytes(u)+bytes(v)
                                    self.assertEqual(b(j,ip,(ptr*2)(u,v),n,c.byref(bad),1),0)
                                    self.assertEqual(bytes(u)+bytes(v),before)
                            total+=1
                        finally:
                            ref.forge_host_destroy.argtypes=[c.c_void_p];ref.forge_host_destroy(h)
                            d.forge_instant_destroy.argtypes=[c.c_void_p];d.forge_instant_destroy(j)
        print('PASS instant compiled reference parity:',total,'configurations',flush=True)
