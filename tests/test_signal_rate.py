"""Measure rate-aware original programs against the same non-hoisted interpreter."""
import ctypes as c
import math
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import tempfile
import time
import unittest
from skellforge.factory_signal_ir import compile_signal,reference,RUNTIME

COEF='exp(-dt/(.005+.045*p0))'
FILTER=f'out = x*(1-{COEF}) + s0*{COEF}; s0 = x*(1-{COEF}) + s0*{COEF}'
class Contract(unittest.TestCase):
    def test_version(self):
        self.assertEqual(compile_signal('out = x')[:8],b'SKSIG001')
        self.assertEqual(compile_signal(FILTER)[:8],b'SKSIG002')
        self.assertLess(compile_signal(FILTER)[8],compile_signal(FILTER,optimize=False)[8])
@unittest.skipUnless(os.environ.get('FORGE_RATE_TEST') and os.name=='posix','Dedicated compiled benchmark')
class Native(unittest.TestCase):
    def test_rate_and_hoisting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);src=root/'signal.cpp';src.write_text(RUNTIME)
            for cc in ('g++','clang++'):
                self.assertTrue(shutil.which(cc))
                libs=[]
                for mode in ('baseline','hoisted'):
                    lib=root/(cc+mode+'.so')
                    subprocess.run([cc,'-std=c++17','-O3','-fno-fast-math','-ffp-contract=off','-shared','-fPIC',str(src),'-o',str(lib)]+(['-DFORGE_SIGNAL_NO_HOIST'] if mode=='baseline' else []),check=True)
                    d=c.CDLL(str(lib));d.forge_signal_create_at_rate.argtypes=[c.c_double,c.c_void_p,c.c_size_t];d.forge_signal_create_at_rate.restype=c.c_void_p
                    d.forge_signal_destroy.argtypes=[c.c_void_p];d.forge_signal_destroy.restype=None
                    d.forge_signal_set.argtypes=[c.c_void_p,c.c_uint,c.c_double];d.forge_signal_set.restype=c.c_int
                    libs.append(d)
                p=compile_signal(FILTER)
                def render(d,rate,bits,n,measure=False):
                    T=c.c_float if bits==32 else c.c_double;P=c.POINTER(T)
                    fn=getattr(d,'forge_signal_process'+str(bits));fn.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t];fn.restype=c.c_int
                    h=d.forge_signal_create_at_rate(rate,p,len(p));self.assertTrue(h)
                    try:
                        self.assertEqual(d.forge_signal_set(h,0,.5),1)
                        a=(T*n)(*[1.]*n);b=(T*n)();u=(T*n)();v=(T*n)()
                        ip=(P*2)(a,b);op=(P*2)(u,v)
                        self.assertEqual(fn(h,ip,op,n),1)
                        out=list(u);self.assertTrue(all(x==0 for x in v))
                        self.assertEqual(d.forge_signal_set(h,0,.1),1)
                        self.assertEqual(fn(h,ip,op,n),1)
                        out+=list(u)
                        if not measure:return out
                        times=[]
                        for _ in range(7):
                            t=time.perf_counter_ns()
                            for _ in range(40):self.assertEqual(fn(h,ip,op,n),1)
                            times.append((time.perf_counter_ns()-t)/(40*n))
                        return statistics.median(times)
                    finally:d.forge_signal_destroy(h)
                for rate in (44100,48000,96000,192000):
                    n=round(rate*.0275)
                    for bits in (32,64):
                        a,b=(render(d,rate,bits,n) for d in libs)
                        self.assertEqual(a,b)
                        self.assertAlmostEqual(a[n-1],1-math.exp(-n/(rate*.0275)),places=6)
                        self.assertAlmostEqual(a[-1],1-(1-a[n-1])*math.exp(-n/(rate*.0095)),places=6)
                # Alternate order to reduce systematic timing bias.
                times=[[],[]]
                for order in ((0,1),(1,0),(0,1)):
                    for i in order:times[i].append(render(libs[i],48000,64,4096,True))
                a,b=map(statistics.median,times)
                print(f'{cc} rate-aware filter exact; baseline {a:.3f} ns/frame, hoisted {b:.3f} ns/frame, speedup {a/b:.3f}x',flush=True)
                self.assertLess(b,a)
