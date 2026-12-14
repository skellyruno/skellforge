import ctypes as c
import math
import os
from pathlib import Path
import random
import shutil
import statistics
import subprocess
import tempfile
import time
import unittest
import json
from skellforge.factory_live import generate,CONTROLS
from skellforge.factory_live_prompt import compile_prompt,parse,VOCAL_RECIPE

PRODUCT='3a54ce13-c271-42ca-b50e-5b9a623309c3'

class Contracts(unittest.TestCase):
    def test_short_prompts(self):
        a,m,s=compile_prompt('Build a vocal suite',PRODUCT)
        self.assertEqual((a,m,s),compile_prompt(VOCAL_RECIPE,PRODUCT))
        self.assertEqual(len(m['parameters']),21)
        spec=parse('Build a plugin with EQ, compressor, saturation and reverb',PRODUCT)
        self.assertEqual([x['kind'] for x in spec['chain']],['bell-eq','compressor','saturation','reverb'])
        spec=parse('Build a plugin: EQ (frequency 2.5 kHz, gain 3 dB); EQ; delay (mix 15%)',PRODUCT)
        self.assertEqual([x['id'] for x in spec['chain']],['bell-eq','bell-eq-2','delay'])
        self.assertEqual(spec['chain'][0]['values']['frequency'],2500.)
        for text in ('Build a plugin with EQ and limiter','Build a plugin: EQ (gain 4 ms)','Build a plugin: EQ,'):
            with self.assertRaises(ValueError):compile_prompt(text,PRODUCT)

class Kernel:
    def __init__(self,source,compiler,path):
        path.mkdir();cpp=path/'graph.cpp';cpp.write_text(source);lib=path/'graph.so'
        subprocess.run([compiler,'-std=c++17','-O3','-Wall','-Wextra','-Werror','-fno-fast-math','-ffp-contract=off','-shared','-fPIC',str(cpp),'-o',str(lib)],check=True)
        self.d=c.CDLL(str(lib));self.d.forge_core_create.argtypes=[c.c_double];self.d.forge_core_create.restype=c.c_void_p
        self.d.forge_core_destroy.argtypes=[c.c_void_p];self.d.forge_core_destroy.restype=None
        self.d.forge_core_set.argtypes=[c.c_void_p,c.c_uint32,c.c_double];self.d.forge_core_set.restype=c.c_int
    def run(self,x,right,rate,params,automate,bits=64,timing=False):
        T=c.c_float if bits==32 else c.c_double;ptr=c.POINTER(T)
        fn=getattr(self.d,'forge_core_process'+str(bits));fn.argtypes=[c.c_void_p,c.POINTER(ptr),c.POINTER(ptr),c.c_size_t];fn.restype=c.c_int
        n=len(x);l=(T*n)(*x);r=(T*n)(*right);a=(T*n)();b=(T*n)()
        h=self.d.forge_core_create(rate)
        if not h:raise RuntimeError('prepare failed')
        try:
            for i in range(0,n,256):
                if automate and i in (256,1536,4096,8192):
                    for p in params:
                        v=p['minimum']+(p['maximum']-p['minimum'])*(.19 if i in (256,4096) else .72)
                        assert self.d.forge_core_set(h,p['id'],v)==1
                ip=(ptr*2)(c.cast(c.byref(l,i*c.sizeof(T)),ptr),c.cast(c.byref(r,i*c.sizeof(T)),ptr))
                op=(ptr*2)(c.cast(c.byref(a,i*c.sizeof(T)),ptr),c.cast(c.byref(b,i*c.sizeof(T)),ptr))
                assert fn(h,ip,op,min(256,n-i))==1
            result=list(a)+list(b)
            assert all(math.isfinite(v) for v in result)
            med=None
            if timing:
                ip=(ptr*2)(l,r);op=(ptr*2)(a,b);times=[]
                for j in range(7):
                    start=time.perf_counter_ns()
                    for _ in range(32):assert fn(h,ip,op,n)==1
                    times.append((time.perf_counter_ns()-start)/(32*n))
                med=statistics.median(times)
            return result,med
        finally:self.d.forge_core_destroy(h)

@unittest.skipUnless(os.name=='posix' and os.environ.get('FORGE_LIVE_TEST'),'Dedicated compiled comparison')
class Compiled(unittest.TestCase):
    def test_cached_parity_and_cost(self):
        compilers=[x for x in ('g++','clang++') if shutil.which(x)];self.assertTrue(compilers)
        report={'schema':1,'release_qualified':False,'results':[]}
        with tempfile.TemporaryDirectory() as tmp:
            for cc in compilers:
                for kind,candidate in CONTROLS:
                    node={'id':'fx','kind':kind,'candidate':candidate,'values':{'gain':6.} if kind=='bell-eq' else {}}
                    ref,m=generate(PRODUCT,node,optimized=False);opt,m2=generate(PRODUCT,node)
                    self.assertEqual(m['parameters'],m2['parameters'])
                    a=Kernel(ref,cc,Path(tmp)/(cc+kind+'-ref'));b=Kernel(opt,cc,Path(tmp)/(cc+kind+'-opt'))
                    rng=random.Random(192837);max_error=0.
                    for sr in (44100,48000,96000,192000):
                        x=[.6*math.sin(2*math.pi*217*i/sr)+.04*rng.uniform(-1,1) for i in range(12288)]
                        x[1]=float('nan');x[9]=float('inf');x[50:90]=[.3]*40
                        r=x[::-1]
                        for bits in (32,64):
                            for change in (False,True):
                                q,_=a.run(x,r,sr,m['parameters'],change,bits)
                                z,_=b.run(x,r,sr,m['parameters'],change,bits)
                                error=max(abs(v-u) for v,u in zip(q,z));max_error=max(error,max_error)
                                self.assertLessEqual(error,1e-12)
                    x=[.6*math.sin(2*math.pi*997*i/48000) for i in range(4096)]
                    _,before=a.run(x,x,48000,m['parameters'],False,timing=True)
                    _,after=b.run(x,x,48000,m['parameters'],False,timing=True)
                    row={'compiler':cc,'effect':kind,'max_absolute_error':max_error,'reference_ns_per_frame':before,
                         'optimized_ns_per_frame':after,'speedup':before/after}
                    report['results'].append(row);print(row,flush=True)
        Path(os.environ.get('FORGE_LIVE_REPORT','forge-live-report.json')).write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
