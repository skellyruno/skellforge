"""All-original serial DSP integration; no pinned C++ backend dependencies."""
import ctypes as c
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from skellforge.factory_hybrid import generate

def spec():
    return {'schema':1,'product_uuid':'3bf1550e-1144-4ab2-8fe6-ad547134c034','variant':'original-dev',
        'chain':[{'id':name,'source':'original','kind':kind,'candidate':candidate,'values':values}
        for name,kind,candidate,values in (
            ('eq','bell-eq','tpt',{'frequency':1800.,'gain':2.}),
            ('comp','compressor','peak-lut',{'threshold':-24.,'ratio':4.}),
            ('sat','saturation','adaa-cached',{'drive':1.7}),
            ('mod','chorus','quadrature',{'mix':.18}),
            ('echo','delay','cubic',{'time':80.,'feedback':.3,'mix':.2}),
            ('room','reverb','hadamard',{'decay':1.2,'mix':.2}))]}

class Contract(unittest.TestCase):
    def test_original_chain(self):
        a,m=generate(spec())
        self.assertEqual((a,m),generate(spec()))
        self.assertEqual(len(m['stages']),6)
        self.assertFalse(m['parameters'])
        self.assertTrue(all(x['source']=='original' for x in m['stages']))
        self.assertTrue(all('SkellCore/' not in s and 'FlangDSP.h' not in s for s in a.values()))
        p=spec();p['chain'].insert(0,{'id':'pitch','source':'original','kind':'pitch','candidate':'yin-period-aligned','values':{}})
        with self.assertRaises(ValueError):generate(p)

@unittest.skipUnless(os.name=='posix' and os.environ.get('FORGE_SEARCH_REPORT'),'Dedicated compiled lab')
class Compiled(unittest.TestCase):
    def test_original_audio(self):
        files,m=generate(spec())
        compilers=[x for x in ('g++','clang++') if shutil.which(x)]
        self.assertTrue(compilers)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name,s in files.items():(root/name).write_text(s)
            for compiler in compilers:
                so=root/(compiler+'.so')
                subprocess.run([compiler,'-std=c++17','-O2','-fno-fast-math','-ffp-contract=off','-shared','-fPIC',
                    *[str(root/name) for name in files],'-o',str(so)],check=True)
                d=c.CDLL(str(so));d.forge_hybrid_create.argtypes=[c.c_double,c.c_size_t];d.forge_hybrid_create.restype=c.c_void_p
                d.forge_hybrid_destroy.argtypes=[c.c_void_p];d.forge_hybrid_destroy.restype=None
                d.forge_hybrid_latency.argtypes=[c.c_void_p];d.forge_hybrid_latency.restype=c.c_uint
                for bits,T in ((32,c.c_float),(64,c.c_double)):
                    ptr=c.POINTER(T);fn=getattr(d,'forge_hybrid_process'+str(bits))
                    fn.argtypes=[c.c_void_p,c.POINTER(ptr),c.POINTER(ptr),c.c_size_t];fn.restype=c.c_int
                    for sr in (44100,48000,96000,192000):
                        n=sr//2;x=[.2*math.sin(2*math.pi*330*i/sr) if i<sr//8 else 0. for i in range(n)]
                        def render(block,inplace):
                            h=d.forge_hybrid_create(sr,block);self.assertTrue(h)
                            try:
                                self.assertEqual(d.forge_hybrid_latency(h),0)
                                l=(T*n)(*x);r=(T*n)(*x);a=l if inplace else (T*n)();b=r if inplace else (T*n)()
                                for i in range(0,n,block):
                                    p=(ptr*2)(c.cast(c.byref(l,i*c.sizeof(T)),ptr),c.cast(c.byref(r,i*c.sizeof(T)),ptr))
                                    q=(ptr*2)(c.cast(c.byref(a,i*c.sizeof(T)),ptr),c.cast(c.byref(b,i*c.sizeof(T)),ptr))
                                    self.assertEqual(fn(h,p,q,min(block,n-i)),1)
                                return list(a),list(b)
                            finally:d.forge_hybrid_destroy(h)
                        a,b=render(17,False)
                        self.assertEqual((a,b),render(256,True))
                        self.assertTrue(all(math.isfinite(v) for v in a+b))
                        self.assertGreater(sum(v*v for v in a[sr//4:]),1e-8)
                        self.assertGreater(sum((u-v)**2 for u,v in zip(a,b)),1e-6)
                print(compiler,'PASS six-stage all-original chain, eight rate/precision cases, block/in-place parity and tails',flush=True)
