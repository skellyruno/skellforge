import ctypes as c
import math
import struct
import zlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from skellforge.factory_instant import descriptor,emit,BIND
from skellforge.factory_instant_pack import encode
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
        d.forge_instant_create_blob.argtypes=[c.c_double,c.c_size_t,c.c_void_p,c.c_size_t];d.forge_instant_create_blob.restype=c.c_void_p
        total=0;pack_total=0
        for i,prompt in enumerate(('Build a plugin with EQ (gain 4 dB), compressor and saturation',
                                  'Build a plugin: saturation (drive 2x); EQ (frequency 2 kHz); EQ (gain -4 dB)')):
            files,m,_=compile_prompt(prompt,'5bfbf199-4ee3-48cc-abdd-b028cc8aa9e4')
            ref=c.CDLL(str(build_one(root/('ref'+str(i)),files,m,compiler_for())))
            ds=descriptor(m)
            targets={p['id']:(.2 if p['normalized_default']>.5 else .8) for p in m['parameters']}
            pack=encode(m,targets)
            def load(data,rate=48000,n=256):return d.forge_instant_create_blob(rate,n,data,len(data))
            def recalc(data):return bytes(data[:-4])+struct.pack('<I',zlib.crc32(data[:-4])&0xffffffff)
            for bad in (pack[:-1],b'BAD'+pack[3:],pack[:-4]+b'\0'*4):self.assertFalse(load(bad))
            for offset,fmt,value in ((12,'<I',7),(96,'<I',99),(104,'<I',0),(120,'<d',float('nan')),(184,'<d',1.01)):
                bad=bytearray(pack);struct.pack_into(fmt,bad,offset,value);self.assertFalse(load(recalc(bad)))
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
                            # Pack targets restored before sample zero; compare
                            # with a freshly prepared graph and zero-frame events.
                            k1=load(pack,rate,n);k2=prepare(d,rate,n,ds);self.assertTrue(k1 and k2)
                            try:
                                ev=(Event*len(targets))(*[Event(0,id,v) for id,v in targets.items()])
                                self.assertEqual(b(k2,None,None,0,ev,len(ev)),1)
                                self.assertEqual(b(k1,ip,(ptr*2)(l,r),n,None,0),1)
                                self.assertEqual(b(k2,ip,(ptr*2)(u,v),n,None,0),1)
                                self.assertEqual(bytes(l)+bytes(r),bytes(u)+bytes(v));pack_total+=1
                            finally:
                                d.forge_instant_destroy.argtypes=[c.c_void_p];d.forge_instant_destroy(k1);d.forge_instant_destroy(k2)
                        finally:
                            ref.forge_host_destroy.argtypes=[c.c_void_p];ref.forge_host_destroy(h)
                            d.forge_instant_destroy.argtypes=[c.c_void_p];d.forge_instant_destroy(j)
        print('PASS instant compiled reference parity:',total,'configurations; portable graph recall:',pack_total,'configurations',flush=True)
