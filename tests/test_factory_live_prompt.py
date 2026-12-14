import ctypes as c
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from skellforge.factory_live_prompt import compile_prompt

PRODUCT='3a54ce13-c271-42ca-b50e-5b9a623309c3'
TEXT='Build a stereo vocal suite: tune = pitch correction (speed 15 ms); presence = bell eq (frequency 2.5 kHz, gain 2.5 dB); dynamics = compressor (threshold -24 dB, ratio 4x); color = saturation (drive 1.7x); ensemble = chorus (mix 15%); echo = delay (time 120 ms, mix 12%); space = reverb (decay 1.5 s, mix 18%).'
ORIGINAL='Build an effect chain: presence = bell eq (frequency 1 kHz); dynamics = compressor (ratio 1x); color = saturation (drive 1.7x)'.replace('Build an','Build a')
class Contracts(unittest.TestCase):
    def test_prompt(self):
        a,m,s=compile_prompt(TEXT,PRODUCT);self.assertEqual((a,m,s),compile_prompt(TEXT,PRODUCT))
        self.assertEqual(len(m['parameters']),21)
        self.assertEqual(len(m['editor_contract']['module_order']),7)
        self.assertEqual(s['chain'][1]['values']['frequency'],2500.)
        self.assertEqual(s['chain'][4]['values']['mix'],.15)
        self.assertFalse(m['vst3_export_verified'])
        for suffix in ('; missing = limiter','; presence = compressor','; bad = delay (time 500 Hz)'):
            with self.assertRaises(ValueError):compile_prompt(TEXT.rstrip('.')+suffix,PRODUCT)
        with self.assertRaises(ValueError):compile_prompt('Build an amazing plugin',PRODUCT)

class Event(c.Structure):
    _fields_=[('offset',c.c_uint32),('id',c.c_uint32),('value',c.c_double)]
@unittest.skipUnless(os.name=='posix' and os.environ.get('FORGE_LIVE_TEST'),'Dedicated compiled test')
class Compiled(unittest.TestCase):
    def test_original_live(self):
        files,m,_=compile_prompt(ORIGINAL,PRODUCT)
        self.assertEqual(len(m['parameters']),8)
        self.assertEqual(m['creation_settings'],[])
        compilers=[x for x in ('g++','clang++') if shutil.which(x)];self.assertTrue(compilers)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name,s in files.items():(root/name).write_text(s)
            for cc in compilers:
                so=root/(cc+'.so')
                subprocess.run([cc,'-std=c++17','-O2','-fno-fast-math','-ffp-contract=off','-shared','-fPIC',*[str(root/n) for n in files],'-o',str(so)],check=True)
                d=c.CDLL(str(so));d.forge_host_create.argtypes=[c.c_double,c.c_size_t];d.forge_host_create.restype=c.c_void_p
                d.forge_host_destroy.argtypes=[c.c_void_p];d.forge_host_destroy.restype=None
                d.forge_host_state_size.restype=c.c_size_t
                d.forge_host_state_save.argtypes=[c.c_void_p,c.c_void_p,c.c_size_t];d.forge_host_state_save.restype=c.c_int
                for bits,T in ((32,c.c_float),(64,c.c_double)):
                    ptr=c.POINTER(T);fn=getattr(d,'forge_host_process'+str(bits))
                    fn.argtypes=[c.c_void_p,c.POINTER(ptr),c.POINTER(ptr),c.c_size_t,c.POINTER(Event),c.c_uint];fn.restype=c.c_int
                    for rate in (44100,48000,96000,192000):
                        n=256;x=(T*n)(*[.2*math.sin(2*math.pi*1000*i/rate) for i in range(n)]);r=(T*n)()
                        def run(changed):
                            h=d.forge_host_create(rate,n);self.assertTrue(h)
                            try:
                                a=(T*n)();b=(T*n)();ip=(ptr*2)(x,r);op=(ptr*2)(a,b)
                                p=m['parameters'];events=(Event*len(p))(*[Event(117,v['id'],.9 if v['normalized_default']<.5 else .1) for v in p])
                                result=[]
                                for i in range(96):
                                    self.assertEqual(fn(h,ip,op,n,events if changed and i==2 else None,len(p) if changed and i==2 else 0),1)
                                    self.assertTrue(all(math.isfinite(v) for v in a));self.assertTrue(all(v==0 for v in b));result.extend(a)
                                state=c.create_string_buffer(d.forge_host_state_size());self.assertEqual(d.forge_host_state_save(h,state,len(state)),1)
                                return result,state.raw
                            finally:d.forge_host_destroy(h)
                        a,sa=run(False);b,sb=run(True)
                        self.assertEqual(a[:2*n+117],b[:2*n+117])
                        self.assertNotEqual(sa,sb);self.assertGreater(sum(abs(x-y) for x,y in zip(a[-n:],b[-n:])),.01)
                print(cc,'PASS original live chain eight rate/precision configurations',flush=True)
