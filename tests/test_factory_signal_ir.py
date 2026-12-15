import ctypes as c
import math
import os
from pathlib import Path
import random
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from skellforge.factory_signal_ir import compile_signal,reference,search_transfer,RUNTIME
TEXT='out = (x*x + x*x)*.25 + s0*.75; s0 = (x*x + x*x)*.25 + s0*.75'
class Contracts(unittest.TestCase):
    def test_bounded_language(self):
        self.assertLess(compile_signal(TEXT)[8],compile_signal(TEXT,optimize=False)[8])
        for invalid in ('import os','out = __import__("os")','out = x**2','out = x[0]','out = 33','s0 = x','out = x; out = x'):
            with self.assertRaises(ValueError):compile_signal(invalid)
        self.assertEqual(compile_signal(TEXT),compile_signal(TEXT))
@unittest.skipUnless(os.name=='posix' and os.environ.get('FORGE_SIGNAL_TEST'),'Dedicated compiled signal IR qualification')
class Compiled(unittest.TestCase):
    def test_native_program_and_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);src=root/'signal.cpp';src.write_text(RUNTIME)
            for cc in ('g++','clang++'):
                if not shutil.which(cc):self.fail('Required compiler unavailable: '+cc)
                lib=root/(cc+'.so')
                subprocess.run([cc,'-std=c++17','-O3','-fno-fast-math','-ffp-contract=off','-shared','-fPIC',str(src),'-o',str(lib)],check=True)
                d=c.CDLL(str(lib))
                d.forge_signal_create.argtypes=[c.c_void_p,c.c_size_t];d.forge_signal_create.restype=c.c_void_p
                d.forge_signal_destroy.argtypes=[c.c_void_p];d.forge_signal_destroy.restype=None
                d.forge_signal_set.argtypes=[c.c_void_p,c.c_uint,c.c_double];d.forge_signal_set.restype=c.c_int
                def render(program,x,bits=64,block=17):
                    T=c.c_double if bits==64 else c.c_float;P=c.POINTER(T)
                    fn=getattr(d,'forge_signal_process'+str(bits));fn.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t];fn.restype=c.c_int
                    h=d.forge_signal_create(program,len(program));self.assertTrue(h)
                    result=[];right=[]
                    try:
                        for i in range(4):self.assertEqual(d.forge_signal_set(h,i,.2+i*.1),1)
                        for i in range(0,len(x),block):
                            n=min(block,len(x)-i);A=T*n
                            a,b=A(*x[i:i+n]),A();u,v=A(),A()
                            self.assertEqual(fn(h,(P*2)(a,b),(P*2)(u,v),n),1)
                            result.extend(u);right.extend(v)
                    finally:d.forge_signal_destroy(h)
                    self.assertTrue(all(v==0 for v in right))
                    return result
                rng=random.Random(987);x=[rng.uniform(-1,1) for _ in range(2049)];x[0]=float('nan');x[17]=float('inf')
                for text in (TEXT,'out = x*p0 + s0*(1-p0); s0 = x*p0 + s0*(1-p0)','out = x / (1 + abs(x)) + (2*3-6)'):
                    a,b=compile_signal(text,optimize=False),compile_signal(text)
                    ref=reference(a,x,(.2,.3,.4,.5))
                    for bits in (32,64):
                        for block in (1,17,256):
                            expected=render(a,x,bits,block);actual=render(b,x,bits,block)
                            self.assertEqual(expected,actual)
                            if bits==64:self.assertLessEqual(max(abs(v-w) for v,w in zip(actual,ref)),1e-12)
                    self.assertLessEqual(b[8],a[8])
                p=compile_signal(TEXT)
                for offset,value in ((8,255),(9,255),(16,255),(17,255),(14,1)):
                    q=bytearray(p);q[offset]=value;q[-4:]=struct.pack('<I',zlib.crc32(q[:-4])&0xffffffff)
                    # The first instruction is input; its operand must be zero.
                    self.assertFalse(d.forge_signal_create(bytes(q),len(q)))
                train=[(x/40,math.tanh(2.3*x/40)/math.tanh(2.3)) for x in range(-40,41)]
                hold=[((x+.5)/40,math.tanh(2.3*(x+.5)/40)/math.tanh(2.3)) for x in range(-40,40)]
                report=search_transfer(lambda program,x:render(program,x,block=256),train,hold)
                self.assertTrue(report['selected']);self.assertEqual(report['candidate_count'],144)
                print(cc,'PASS stateful signal IR parity, bounded program validation, native synthesis search',report,flush=True)
