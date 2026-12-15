import ctypes as c
import math,os,subprocess,tempfile,time,unittest,json,sys
from pathlib import Path
from skellforge.factory_streaming_quality import CPP,POOL,N,discover,qualify,LATENCY_LIMIT,MEMORY_LIMIT

class Contracts(unittest.TestCase):
    def test_pool(self):
        self.assertEqual(len(POOL),28)
        self.assertEqual(len(set(POOL)),28)
        with self.assertRaises(ValueError):discover(None,[(48000,3,.5,2.)]*2)

@unittest.skipUnless(os.environ.get('FORGE_STREAM_COST_TEST'),'Dedicated streaming native test')
class Native(unittest.TestCase):
    def test_native(self):
        if not os.environ.get('FORGE_STREAM_COST_WORKER'):
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-p','test_factory_streaming_quality.py','-v'],
                    env=dict(os.environ,FORGE_STREAM_COST_WORKER=tmp),check=True,timeout=220)
            return
        root=Path(os.environ['FORGE_STREAM_COST_WORKER'])
        (root/'stream.cpp').write_text(CPP,encoding='utf-8')
        (root/'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.20)\nproject(Stream LANGUAGES CXX)\nadd_library(stream SHARED stream.cpp)\ntarget_compile_features(stream PRIVATE cxx_std_17)\nif(MSVC)\n target_compile_options(stream PRIVATE /O2 /fp:strict)\nelse()\n target_compile_options(stream PRIVATE -O3 -fno-fast-math -ffp-contract=off)\nendif()\n',encoding='utf-8')
        subprocess.run(['cmake','-S',str(root),'-B',str(root/'build')]+(['-A','x64'] if os.name=='nt' else ['-DCMAKE_BUILD_TYPE=Release']),check=True)
        subprocess.run(['cmake','--build',str(root/'build'),'--config','Release'],check=True)
        lib=c.CDLL(str(next((root/'build').rglob('stream.dll' if os.name=='nt' else 'libstream.so'))))
        P=c.POINTER(c.c_double)
        lib.stream_create.argtypes=[c.c_uint]*4;lib.stream_create.restype=c.c_void_p
        for name,typ in [('destroy',None),('reset',None),('latency',c.c_uint),('bytes',c.c_size_t)]:
            fn=getattr(lib,'stream_'+name);fn.argtypes=[c.c_void_p];fn.restype=typ
        lib.stream_run.argtypes=[c.c_void_p,P,P,c.c_size_t,c.c_double];lib.stream_run.restype=c.c_int
        def create(candidate):
            kind,bits,factor,profile=candidate
            h=lib.stream_create(factor,bits,kind=='rational',('base','wide-direct','wide-folded','ultra-folded').index(profile))
            self.assertTrue(h);return h
        def process(h,x,drive,block):
            n=len(x);a=(c.c_double*n)(*x);b=(c.c_double*n)()
            for start in range(0,n,block):
                ptr=lambda z:c.cast(c.byref(z,start*8),P)
                self.assertEqual(lib.stream_run(h,ptr(a),ptr(b),min(block,n-start),drive),1)
            return list(b)
        # Check actual causal impulse center, arbitrary partitioning,
        # silence/reset, invalid input atomic rejection and folded equality.
        comparisons=0
        for candidate in POOL:
            h=create(candidate)
            try:
                latency=lib.stream_latency(h);memory=lib.stream_bytes(h)
                self.assertGreater(memory,0)
                impulse=[0.]*1024;impulse[300]=.001
                y=process(h,impulse,1.,17)
                self.assertEqual(max(range(len(y)),key=lambda i:abs(y[i])),300+latency)
                self.assertTrue(all(v==0. for v in y[:300]))
                lib.stream_reset(h)
                x=[.5*math.sin(.113*i)+.2*math.cos(.37*i) for i in range(2049)]
                a=process(h,x,4.,17);lib.stream_reset(h)
                b=process(h,x,4.,256);self.assertEqual(a,b);comparisons+=1
                lib.stream_reset(h)
                bad=(c.c_double*2)(.1,float('nan'));out=(c.c_double*2)()
                self.assertEqual(lib.stream_run(h,bad,out,2,4.),0)
                self.assertEqual(process(h,x,4.,31),a)
                lib.stream_reset(h)
                self.assertEqual(process(h,[0.]*1024,4.,64),[0.]*1024)
                if candidate[3]=='wide-folded':
                    direct=create(candidate[:3]+('wide-direct',))
                    try:
                        ref=process(direct,x,4.,17)
                        self.assertLess(max(abs(u-v) for u,v in zip(a,ref)),4e-6 if candidate[1]==32 else 2e-12)
                    finally:lib.stream_destroy(direct)
            finally:lib.stream_destroy(h)
        print('STREAM QUALITY R13 partition and impulse tests',comparisons,flush=True)
        def render(candidate,x,drive):
            h=create(candidate)
            try:
                latency=lib.stream_latency(h);memory=lib.stream_bytes(h)
                # Warm with a periodic fixture, then compensate measured
                # integer latency for scoring only (never hide it in budget).
                repeated=x*4
                y=process(h,repeated,drive,128)
                result=y[2*N+latency:3*N+latency]
                # Preallocated buffers; 32 calls per timing, no Python
                # allocations in native processing. Includes full FIR path.
                a=(c.c_double*N)(*x);b=(c.c_double*N)()
                times=[]
                for _ in range(5):
                    start=time.perf_counter_ns()
                    for j in range(32):self.assertEqual(lib.stream_run(h,a,b,N,drive),1)
                    times.append((time.perf_counter_ns()-start)/(32*N))
                return result,times,latency,memory
            finally:lib.stream_destroy(h)
        train=[(48000,45,.82,4.25),(44100,77,.76,3.85),(48000,84,.67,3.55)]
        frozen=discover(render,train)
        result=qualify(render,frozen,[(44100,41,.72,3.75),(48000,74,.85,4.35),(44100,85,.73,3.95)])
        for row in result['results']:
            if row['accepted']:
                self.assertLessEqual(row['quality_db'],row['floor_db'])
                self.assertLessEqual(row['latency_samples'],LATENCY_LIMIT)
                self.assertLessEqual(row['prepared_bytes'],MEMORY_LIMIT)
        print('STREAM QUALITY R13 development',[(v['candidate'],v['worst_quality_db'],v['worst_median_cost'],v['latency_samples'],v['prepared_bytes']) for v in frozen['plan']['trials']],flush=True)
        print('STREAM QUALITY R13 audit',[(v['candidate'],v['worst_quality_db'],v['worst_median_cost'],v['latency_samples'],v['prepared_bytes']) for v in result['audit']],flush=True)
        print('STREAM QUALITY R13 decisions',result['results'],flush=True)
        out=os.environ.get('FORGE_STREAM_COST_EVIDENCE')
        if out:Path(out).write_text(json.dumps({'frozen':frozen,'qualification':result},indent=2),encoding='utf-8')
