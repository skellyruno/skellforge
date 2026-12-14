import ctypes as c
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from skellforge.factory_hybrid_host import generate
from skellforge.factory_core_chain import CORE_REV,FLANG_REV

SPEC=Path(__file__).resolve().parents[1]/'examples'/'forge-hybrid-vocal.json'
def fixture():return json.loads(SPEC.read_text())
class Event(c.Structure):
    _fields_=[('offset',c.c_uint32),('id',c.c_uint32),('value',c.c_double)]

class Contracts(unittest.TestCase):
    def test_identity(self):
        s=fixture();a,m=generate(s);self.assertEqual((a,m),generate(s))
        self.assertEqual(m['host_state_bytes'],32+8*len(m['parameters']))
        s['variant']='other-dev';b,n=generate(s)
        self.assertEqual(m['host_state_fingerprint'],n['host_state_fingerprint'])
        self.assertNotEqual(m['processor_fuid'],n['processor_fuid'])
        self.assertFalse(m['state_automation_verified'])
        self.assertIn('host.cpp',a)

@unittest.skipUnless(os.environ.get('SKELLCORE_SOURCE') and os.environ.get('SKELLFLANG_SOURCE'),'Requires pinned DSP checkouts')
class Compiled(unittest.TestCase):
    def test_host_automation_state(self):
        core=Path(os.environ['SKELLCORE_SOURCE']);flang=Path(os.environ['SKELLFLANG_SOURCE'])
        for p,rev in ((core,CORE_REV),(flang,FLANG_REV)):
            self.assertEqual(subprocess.check_output(['git','-C',str(p),'rev-parse','HEAD'],text=True).strip(),rev)
        files,m=generate(fixture())
        param=next(p for p in m['parameters'] if p['key']=='echo--mix')
        compilers=[x for x in ('g++','clang++') if shutil.which(x)];self.assertTrue(compilers)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name,s in files.items():(root/name).write_text(s)
            for compiler in compilers:
                lib=root/(compiler+'.so')
                subprocess.run([compiler,'-std=c++17','-O2','-fno-fast-math','-ffp-contract=off','-shared','-fPIC',
                    '-I',str(core/'SkellCore'/'include'),'-I',str(flang/'Source'),*[str(root/name) for name in files],'-o',str(lib)],check=True)
                d=c.CDLL(str(lib))
                d.forge_host_create.argtypes=[c.c_double,c.c_size_t];d.forge_host_create.restype=c.c_void_p
                d.forge_host_destroy.argtypes=[c.c_void_p];d.forge_host_destroy.restype=None
                d.forge_host_latency.argtypes=[c.c_void_p];d.forge_host_latency.restype=c.c_uint
                d.forge_host_state_size.restype=c.c_size_t
                d.forge_host_parameter_get.argtypes=[c.c_void_p,c.c_uint32,c.POINTER(c.c_double)];d.forge_host_parameter_get.restype=c.c_int
                for name in ('forge_host_state_save','forge_host_state_restore'):
                    fn=getattr(d,name);fn.argtypes=[c.c_void_p,c.c_void_p,c.c_size_t];fn.restype=c.c_int
                for bits,T in ((32,c.c_float),(64,c.c_double)):
                    ptr=c.POINTER(T);fn=getattr(d,'forge_host_process'+str(bits))
                    fn.argtypes=[c.c_void_p,c.POINTER(ptr),c.POINTER(ptr),c.c_size_t,c.POINTER(Event),c.c_uint];fn.restype=c.c_int
                    for sr in (44100,48000,96000,192000):
                        a=d.forge_host_create(sr,256);b=d.forge_host_create(sr,256)
                        self.assertTrue(a and b)
                        try:
                            self.assertGreater(d.forge_host_latency(a),0)
                            def state(h):
                                buf=c.create_string_buffer(d.forge_host_state_size())
                                self.assertEqual(d.forge_host_state_save(h,buf,len(buf)),1)
                                return buf.raw
                            initial=state(a)
                            ev=(Event*3)(Event(0,param['id'],.2),Event(117,param['id'],.8),Event(256,param['id'],.35))
                            invalid=(Event*2)(ev[0],Event(17,param['id'],float('nan')))
                            signal=[.2*math.sin(i*.17) for i in range(256)]
                            l=(T*256)(*signal);r=(T*256)(*signal);ol=(T*256)();orr=(T*256)();rl=(T*256)();rr=(T*256)()
                            ip=(ptr*2)(l,r);op=(ptr*2)(ol,orr)
                            self.assertEqual(fn(a,ip,op,256,invalid,2),0);self.assertEqual(state(a),initial)
                            for block in range(64):
                                self.assertEqual(fn(a,ip,op,256,ev,3),1)
                                for start,end,value in ((0,117,.2),(117,256,.8)):
                                    e=Event(0,param['id'],value)
                                    i=(ptr*2)(c.cast(c.byref(l,start*c.sizeof(T)),ptr),c.cast(c.byref(r,start*c.sizeof(T)),ptr))
                                    o=(ptr*2)(c.cast(c.byref(rl,start*c.sizeof(T)),ptr),c.cast(c.byref(rr,start*c.sizeof(T)),ptr))
                                    self.assertEqual(fn(b,i,o,end-start,c.byref(e),1),1)
                                e=Event(0,param['id'],.35)
                                self.assertEqual(fn(b,None,None,0,c.byref(e),1),1)
                                self.assertEqual(list(ol),list(rl));self.assertEqual(list(orr),list(rr))
                            self.assertEqual(state(a),state(b))
                            v=c.c_double();self.assertEqual(d.forge_host_parameter_get(a,param['id'],c.byref(v)),1);self.assertEqual(v.value,.35)
                            current=state(a)
                            self.assertEqual(d.forge_host_state_restore(a,initial,len(initial)),1);self.assertEqual(state(a),initial)
                            self.assertEqual(d.forge_host_state_restore(a,current,len(current)),1);self.assertEqual(state(a),current)
                            corrupt=current[:32]+struct.pack('<d',float('nan'))+current[40:]
                            self.assertEqual(d.forge_host_state_restore(a,corrupt,len(corrupt)),0);self.assertEqual(state(a),current)
                            self.assertEqual(d.forge_host_state_restore(a,b'X'+current[1:],len(current)),0)
                            self.assertTrue(all(math.isfinite(x) for x in ol))
                        finally:d.forge_host_destroy(a);d.forge_host_destroy(b)
                print(compiler,'PASS hybrid host: 8 configurations, sample-offset spans, exact state, rejection',flush=True)
