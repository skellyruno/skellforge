"""Real compiled scalar/SIMD and serial/fused comparisons."""
import ctypes as c
import json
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
from skellforge.factory_fusion import generate as fused
from skellforge.factory_hybrid_host import generate as serial
from skellforge.factory_live_prompt import parse
from skellforge.factory_simd import generate as simd
from skellforge.factory_v2 import Node
from skellforge.factory_opt_gate import select

SPEC=parse('Build a plugin: EQ (gain 3 dB), compressor, saturation', '3a54ce13-c271-42ca-b50e-5b9a623309c3')
def graph(channels):
    return [Node(k,t,channels) for k,t in [('input','input'),('pre-gain','gain'),('parallel-gain','gain'),('blend','mix'),('output','output')]], [('input','pre-gain'),('input','parallel-gain'),('pre-gain','blend'),('parallel-gain','blend'),('blend','output')], {'pre-gain':6.,'parallel-gain':-3.}

class Contracts(unittest.TestCase):
    def test_contract(self):
        a,m=serial(SPEC);b,n=fused(SPEC)
        self.assertEqual(m['host_state_fingerprint'],n['host_state_fingerprint'])
        self.assertEqual(m['parameters'],n['parameters'])
        self.assertEqual(n['fusion']['groups'][0]['stages'],[0,1,2])
        self.assertEqual(len(b),len(a)-2)
        self.assertEqual(fused(SPEC),(b,n))
        self.assertEqual(simd(*graph(2)),simd(*graph(2)))
        row={'compiler':'g++','bits':64,'channels':2,'reference_ns':10.,'candidate_ns':12.,'exact':True}
        self.assertEqual(select([row],[('g++',64,2)])['selected'],'reference')
        with self.assertRaises(ValueError):select([row],[('g++',64,2),('clang++',64,2)])
        with self.assertRaises(ValueError):simd(*graph(2)[:2],{'pre-gain':float('nan'),'parallel-gain':0})

def compile_lib(cc,folder,files):
    folder.mkdir()
    for name,s in files.items():(folder/name).write_text(s)
    lib=folder/'graph.so'
    subprocess.run([cc,'-std=c++17','-O3','-fno-fast-math','-ffp-contract=off','-shared','-fPIC',*[str(folder/x) for x in files],'-o',str(lib)],check=True)
    return c.CDLL(str(lib))

class Event(c.Structure):
    _fields_=[('offset',c.c_uint32),('id',c.c_uint32),('value',c.c_double)]

def hybrid_run(d,m,sr,bits,block,x,y,inplace=False,timing=False):
    T=c.c_float if bits==32 else c.c_double;ptr=c.POINTER(T)
    d.forge_host_create.argtypes=[c.c_double,c.c_size_t];d.forge_host_create.restype=c.c_void_p
    d.forge_host_destroy.argtypes=[c.c_void_p];d.forge_host_destroy.restype=None
    fn=getattr(d,'forge_host_process'+str(bits));fn.argtypes=[c.c_void_p,c.POINTER(ptr),c.POINTER(ptr),c.c_size_t,c.POINTER(Event),c.c_uint];fn.restype=c.c_int
    h=d.forge_host_create(sr,block);assert h
    try:
        n=len(x);l=(T*n)(*x);r=(T*n)(*y);a=l if inplace else (T*n)();b=r if inplace else (T*n)()
        ev=(Event*len(m['parameters']))(*[Event(0,p['id'],.8 if p['normalized_default']<.5 else .2) for p in m['parameters']])
        for i in range(0,n,block):
            ip=(ptr*2)(c.cast(c.byref(l,i*c.sizeof(T)),ptr),c.cast(c.byref(r,i*c.sizeof(T)),ptr))
            op=(ptr*2)(c.cast(c.byref(a,i*c.sizeof(T)),ptr),c.cast(c.byref(b,i*c.sizeof(T)),ptr))
            k=len(ev) if i==0 else 0
            assert fn(h,ip,op,min(block,n-i),ev,k)==1
        result=(list(a),list(b));med=None
        if timing:
            ip=(ptr*2)(l,r);op=(ptr*2)(a,b);times=[]
            for j in range(7):
                start=time.perf_counter_ns()
                for _ in range(60):assert fn(h,ip,op,block,None,0)==1
                times.append((time.perf_counter_ns()-start)/(60*block))
            med=statistics.median(times)
        return result,med
    finally:d.forge_host_destroy(h)

def vector_run(d,bits,channels,x,inplace=False,timing=False):
    T=c.c_float if bits==32 else c.c_double;ptr=c.POINTER(T)
    fn=getattr(d,'forge_stateless'+str(bits));fn.argtypes=[c.POINTER(ptr),c.POINTER(ptr),c.c_uint,c.c_size_t];fn.restype=c.c_int
    n=len(x);l=(T*n)(*x);r=(T*n)(*x[::-1]);a=l if inplace else (T*n)();b=r if inplace else (T*n)()
    ip=(ptr*channels)(*([l,r][:channels]));op=(ptr*channels)(*([a,b][:channels]))
    assert fn(ip,op,channels,n)==1
    result=[list(p) for p in [a,b][:channels]];med=None
    if timing:
        times=[]
        for j in range(7):
            start=time.perf_counter_ns()
            for _ in range(300):assert fn(ip,op,channels,n)==1
            times.append((time.perf_counter_ns()-start)/(300*n))
        med=statistics.median(times)
    return result,med

@unittest.skipUnless(os.name=='posix' and os.environ.get('FORGE_FUSION_REPORT'),'Dedicated compiled optimization test')
class Compiled(unittest.TestCase):
    def test_real_candidates(self):
        compilers=[x for x in ('g++','clang++') if shutil.which(x)];self.assertTrue(compilers)
        report={'schema':1,'release_qualified':False,'results':[]}
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);base,m=serial(SPEC);opt,_=fused(SPEC)
            for cc in compilers:
                a=compile_lib(cc,root/(cc+'-serial'),base);b=compile_lib(cc,root/(cc+'-fused'),opt)
                rng=random.Random(7291)
                for sr in (44100,48000,96000,192000):
                    x=[.5*math.sin(2*math.pi*213*i/sr)+.03*rng.uniform(-1,1) for i in range(2049)]
                    x[1]=float('nan');x[9]=float('inf');x[17]=1e-40
                    for bits in (32,64):
                        for block in (17,256):
                            ref,_=hybrid_run(a,m,sr,bits,block,x,x[::-1])
                            got,_=hybrid_run(b,m,sr,bits,block,x,x[::-1],True)
                            self.assertEqual(ref,got);self.assertTrue(all(math.isfinite(v) for plane in got for v in plane))
                x=[.4*math.sin(.13*i) for i in range(1024)]
                _,old=hybrid_run(a,m,48000,64,256,x,x,timing=True)
                _,new=hybrid_run(b,m,48000,64,256,x,x,timing=True)
                report['results'].append({'compiler':cc,'kind':'fused-live','reference_ns':old,'candidate_ns':new,'speedup':old/new,'exact':True})
                for channels in (1,2):
                    a=compile_lib(cc,root/(cc+f'-scalar{channels}'),{'graph.cpp':simd(*graph(channels),simd=False)})
                    b=compile_lib(cc,root/(cc+f'-simd{channels}'),{'graph.cpp':simd(*graph(channels))})
                    prior=compile_lib(cc,root/(cc+f'-prior{channels}'),{'graph.cpp':simd(*graph(channels),fast_io=False)})
                    b.forge_vector_width.restype=c.c_uint
                    for bits in (32,64):
                        for n in (1,17,256,1025):
                            x=[.5*math.sin(.17*i) for i in range(n)]
                            x[0]=float('nan')
                            if n>16:x[4:8]=[float('inf'),1e-40,-1e-40,1e30]
                            ref,_=vector_run(a,bits,channels,x);got,_=vector_run(b,bits,channels,x,True)
                            self.assertEqual(ref,got)
                            old,_=vector_run(prior,bits,channels,x,True);self.assertEqual(ref,old)
                        # Exercise finite values that overflow a float output.
                        if bits==32:
                            x=[3.3e38,-3.3e38,.1,0.,float('nan')]
                            ref,_=vector_run(a,bits,channels,x);got,_=vector_run(b,bits,channels,x,True)
                            self.assertEqual(ref,got)
                        x=[.4*math.sin(.13*i) for i in range(4096)]
                        measurements={key:[] for key in ('reference','prior','fast')}
                        for order in (('reference','prior','fast'),('fast','prior','reference'),('prior','reference','fast')):
                            for name in order:
                                dll={'reference':a,'prior':prior,'fast':b}[name]
                                _,v=vector_run(dll,bits,channels,x,timing=True);measurements[name].append(v)
                        old,prev,new=(statistics.median(measurements[name]) for name in ('reference','prior','fast'))
                        report['results'].append({'compiler':cc,'kind':'stateless-simd','bits':bits,'channels':channels,'vector_width':b.forge_vector_width(),'reference_ns':old,'prior_simd_ns':prev,'candidate_ns':new,'speedup':old/new,'exact':True})
        report['simd_selection']=select([r for r in report['results'] if r['kind']=='stateless-simd'],
                                       [(cc,bits,channels) for cc in compilers for bits in (32,64) for channels in (1,2)])
        report['fusion_selection']='candidate' if all(r['speedup']>=1.05 for r in report['results'] if r['kind']=='fused-live') else 'reference'
        Path(os.environ['FORGE_FUSION_REPORT']).write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
        for row in report['results']:print(row,flush=True)
