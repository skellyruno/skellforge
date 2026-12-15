"""Portable real SkellCore integration tests. No fake backend."""
import ctypes as c
import copy
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from skellforge.factory_core_chain import generate,CORE_REV,FLANG_REV

BASE=Path(__file__).resolve().parents[1]
def spec():return json.loads((BASE/'examples'/'forge-core-channel.json').read_text())
def single(kind,values):
    s=spec();s['chain']=[{'id':'fx','kind':kind,'values':values}];return s

class Schema(unittest.TestCase):
    def test_contract(self):
        s=spec();a,m=generate(s);self.assertEqual((a,m),generate(s))
        self.assertEqual(m['skellcore_revision'],CORE_REV)
        self.assertIn('skellcore::FDNReverb',a)
        self.assertIn('skellcore::master::detail::Compressor',a)
        self.assertEqual(len(m['creation_settings']),2)
        self.assertFalse(m['host_automation_verified'])
        self.assertFalse(m['vst3_export_verified'])
    def test_invalid(self):
        for val in (True,float('nan'),float('inf'),1000):
            with self.assertRaises(ValueError):generate(single('gain',{'db':val}))
        with self.assertRaises(ValueError):generate(single('delay',{'time':0}))
        with self.assertRaises(ValueError):generate(single('pitch',{'formant':1}))
        s=spec();s['chain'].append(s['chain'][0])
        with self.assertRaises(ValueError):generate(s)

@unittest.skipUnless(os.environ.get('SKELLCORE_SOURCE') and os.environ.get('SKELLFLANG_SOURCE'),'Requires exact local SkellCore and SkellFlang checkouts')
class Compiled(unittest.TestCase):
    def test_actual_backends(self):
        root=Path(os.environ['SKELLCORE_SOURCE'])
        rev=subprocess.check_output(['git','-C',str(root),'rev-parse','HEAD'],text=True).strip()
        self.assertEqual(rev,CORE_REV)
        include=root/'SkellCore'/'include'
        flang=Path(os.environ['SKELLFLANG_SOURCE'])
        self.assertEqual(subprocess.check_output(['git','-C',str(flang),'rev-parse','HEAD'],text=True).strip(),FLANG_REV)
        compilers=[x for x in ('g++','clang++') if shutil.which(x)]
        self.assertTrue(compilers)
        fixtures=[('chain',spec()),('gain',single('gain',{'db':0})),
                  ('comp',single('compressor',{'amount':1,'threshold':-24,'ratio':4,'attack':3,'release':80})),
                  ('shelf',single('low-shelf',{'db':6,'frequency':200})),
                  ('reverb',single('reverb',{'mix':1,'decay':1})),
                  ('pitch',single('pitch',{'speed':25,'mix':0})),
                  ('delay',single('delay',{'time':100,'feedback':.5,'mix':1})),
                  ('chorus',single('chorus',{'mix':1,'speed':.4,'depth':.65,'spread':.8}))]
        with tempfile.TemporaryDirectory() as tmp:
            for name,s in fixtures:
                source,m=generate(s);src=Path(tmp)/'graph.cpp';src.write_text(source)
                for compiler in compilers:
                    with self.subTest(fixture=name,compiler=compiler):
                        lib=Path(tmp)/(name+compiler+'.so')
                        subprocess.run([compiler,'-std=c++17','-O2','-fno-fast-math','-ffp-contract=off','-shared','-fPIC','-I',str(include),'-I',str(flang/'Source'),str(src),'-o',str(lib)],check=True)
                        d=c.CDLL(str(lib))
                        d.forge_core_create.argtypes=[c.c_double];d.forge_core_create.restype=c.c_void_p
                        d.forge_core_destroy.argtypes=[c.c_void_p];d.forge_core_destroy.restype=None
                        d.forge_core_set.argtypes=[c.c_void_p,c.c_uint32,c.c_double];d.forge_core_set.restype=c.c_int
                        d.forge_core_latency.argtypes=[c.c_void_p];d.forge_core_latency.restype=c.c_uint
                        self.assertFalse(d.forge_core_create(1000))
                        for T,bits in ((c.c_float,32),(c.c_double,64)):
                            ptr=c.POINTER(T);fn=getattr(d,f'forge_core_process{bits}')
                            fn.argtypes=[c.c_void_p,c.POINTER(ptr),c.POINTER(ptr),c.c_size_t];fn.restype=c.c_int
                            for rate in (44100,48000,96000,192000):
                                h=d.forge_core_create(rate);self.assertTrue(h)
                                try:
                                    latency=d.forge_core_latency(h)
                                    self.assertTrue(latency>0 if name=='pitch' else latency==0)
                                    frames=rate//2
                                    signal=[0.]*frames
                                    if name in ('reverb','delay'):signal[0]=.5
                                    elif name=='pitch':signal[100]=.5
                                    elif name=='comp':signal=[.5]*frames
                                    else:
                                        signal=[.1*math.sin(2*math.pi*40*i/rate) for i in range(frames)]
                                    left=(T*frames)(*signal);right=(T*frames)()
                                    a=(T*frames)();b=(T*frames)()
                                    inp=(ptr*2)(left,right);out=(ptr*2)(a,b)
                                    self.assertEqual(fn(h,inp,out,frames),1)
                                    self.assertTrue(all(math.isfinite(x) for x in a))
                                    self.assertTrue(all(math.isfinite(x) for x in b))
                                    if name=='comp':
                                        expected=.5*10**(-(.75*(20*math.log10(.5)+24))/20)
                                        self.assertAlmostEqual(a[-1],expected,delta=.003)
                                        self.assertTrue(all(x==0 for x in b))
                                    if name=='shelf':
                                        ratio=math.sqrt(sum(x*x for x in a[frames//2:])/sum(x*x for x in signal[frames//2:]))
                                        self.assertGreater(ratio,1.8);self.assertLess(ratio,2.1)
                                    if name=='reverb':
                                        self.assertGreater(sum(x*x for x in a[rate//50:]),1e-5)
                                        self.assertGreater(sum(x*x for x in b),1e-5)
                                        self.assertEqual(a[0],0.)
                                    if name=='delay':
                                        tap=rate//10
                                        self.assertAlmostEqual(a[tap],.5,delta=1e-6)
                                        self.assertAlmostEqual(a[2*tap],.25,delta=1e-6)
                                        self.assertAlmostEqual(a[3*tap],.125,delta=1e-6)
                                        self.assertTrue(all(x==0 for x in b))
                                        self.assertTrue(all(x==0 for x in a[:tap-2]))
                                    if name=='chorus':
                                        self.assertGreater(sum(x*x for x in a[rate//20:]),.001)
                                        self.assertGreater(sum(abs(x-y) for x,y in zip(a,signal)),.1)
                                        self.assertTrue(all(x==0 for x in b))
                                    if name=='pitch':
                                        self.assertLess(100+latency,frames)
                                        self.assertAlmostEqual(a[100+latency],.5,delta=1e-6)
                                    if name=='gain':
                                        number=m['parameters'][0]['id']
                                        self.assertEqual(d.forge_core_set(h,number,-60),1)
                                        self.assertEqual(d.forge_core_set(h,number,float('nan')),0)
                                        self.assertEqual(d.forge_core_set(h,0,.5),0)
                                        left=(T*frames)(*([.5]*frames));inp=(ptr*2)(left,right)
                                        self.assertEqual(fn(h,inp,out,frames),1)
                                        self.assertGreater(a[0],.45);self.assertAlmostEqual(a[-1],.0005,delta=1e-6)
                                    bad=(ptr*2)(left,ptr());self.assertEqual(fn(h,bad,out,frames),0)
                                finally:d.forge_core_destroy(h)
