import ctypes as c
import json,math,os,subprocess,sys,tempfile,time,unittest
from pathlib import Path
from skellforge.factory_streaming_quality import CPP as ORIGINAL,N
from skellforge.factory_computational_sufficiency import native_source,plan_pairs,discover,qualify,POOL

class Contracts(unittest.TestCase):
    def test_bound(self):
        coeff=[.5,.2,.01,.00001,.000001]
        p=plan_pairs(coeff,'sparse',1e-4)
        self.assertEqual(p['removed'],[3,4])
        self.assertAlmostEqual(p['analytic_error_bound'],.000022)
        self.assertEqual(p['retained_multiplications'],3)
        self.assertEqual(len(POOL),9)
    def test_source(self):
        self.assertIn('suff_configure',native_source())

@unittest.skipUnless(os.environ.get('FORGE_SUFF_TEST'),'Dedicated native sufficiency experiment')
class Native(unittest.TestCase):
    def test_native(self):
        if not os.environ.get('FORGE_SUFF_WORKER'):
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-p','test_factory_computational_sufficiency.py','-v'],
                    env=dict(os.environ,FORGE_SUFF_WORKER=tmp),check=True,timeout=160)
            return
        root=Path(os.environ['FORGE_SUFF_WORKER'])
        (root/'original.cpp').write_text(ORIGINAL,encoding='utf-8')
        (root/'candidate.cpp').write_text(native_source(),encoding='utf-8')
        (root/'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.20)\nproject(Suff LANGUAGES CXX)\nforeach(t original candidate)\nadd_library(${t} SHARED ${t}.cpp)\ntarget_compile_features(${t} PRIVATE cxx_std_17)\nif(MSVC)\ntarget_compile_options(${t} PRIVATE /O2 /fp:strict)\nelse()\ntarget_compile_options(${t} PRIVATE -O3 -fno-fast-math -ffp-contract=off)\nendif()\nendforeach()\n'.replace('\\${','${'),encoding='utf-8')
        subprocess.run(['cmake','-S',str(root),'-B',str(root/'build')]+(['-A','x64'] if os.name=='nt' else ['-DCMAKE_BUILD_TYPE=Release']),check=True)
        subprocess.run(['cmake','--build',str(root/'build'),'--config','Release'],check=True)
        libs=[c.CDLL(str(next((root/'build').rglob(name+'.dll' if os.name=='nt' else 'lib'+name+'.so')))) for name in ('original','candidate')]
        orig,lib=libs;P=c.POINTER(c.c_double)
        for d in libs:
            d.stream_create.argtypes=[c.c_uint]*4;d.stream_create.restype=c.c_void_p
            for name,typ in [('destroy',None),('reset',None),('latency',c.c_uint),('bytes',c.c_size_t)]:
                fn=getattr(d,'stream_'+name);fn.argtypes=[c.c_void_p];fn.restype=typ
            d.stream_run.argtypes=[c.c_void_p,P,P,c.c_size_t,c.c_double];d.stream_run.restype=c.c_int
        lib.suff_pairs.argtypes=[c.c_void_p];lib.suff_pairs.restype=c.c_uint
        lib.suff_coefficient.argtypes=[c.c_void_p,c.c_uint];lib.suff_coefficient.restype=c.c_double
        lib.suff_configure.argtypes=[c.c_void_p,c.POINTER(c.c_uint),c.c_uint,c.c_uint];lib.suff_configure.restype=c.c_int
        def create(d):
            h=d.stream_create(2,64,0,3);self.assertTrue(h);return h
        h=create(lib)
        try:coeffs=[lib.suff_coefficient(h,j) for j in range(lib.suff_pairs(h)+1)]
        finally:lib.stream_destroy(h)
        self.assertEqual(len(coeffs),385)
        def configured(plan):
            h=create(lib);ids=(c.c_uint*len(plan['kept']))(*plan['kept'])
            self.assertEqual(lib.suff_configure(h,ids,len(ids),('full','tail','sparse').index(plan['mode'])),1)
            return h
        def process(d,h,x,drive,block):
            n=len(x);a=(c.c_double*n)(*x);b=(c.c_double*n)()
            for i in range(0,n,block):
                ptr=lambda z:c.cast(c.byref(z,i*8),P)
                self.assertEqual(d.stream_run(h,ptr(a),ptr(b),min(block,n-i),drive),1)
            return list(b)
        # Compare full derived schedule against untouched R13 native source.
        from skellforge.factory_computational_sufficiency import fixture
        x=fixture(48000,101,'noise');a=create(orig);b=configured(plan_pairs(coeffs,'full',0.))
        try:self.assertEqual(process(orig,a,x,4.9,17),process(lib,b,x,4.9,256))
        finally:orig.stream_destroy(a);lib.stream_destroy(b)
        for mode,budget in POOL:
            p=plan_pairs(coeffs,mode,budget);h=configured(p)
            try:
                y=process(lib,h,x,4.9,17);lib.stream_reset(h)
                self.assertEqual(y,process(lib,h,x,4.9,256))
            finally:lib.stream_destroy(h)
        def render(plan,x,drive):
            a=create(orig);b=configured(plan)
            try:
                u=process(orig,a,x,drive,31);v=process(lib,b,x,drive,127)
                self.assertEqual(orig.stream_latency(a),lib.stream_latency(b))
                inp=(c.c_double*N)(*x[:N]);out=(c.c_double*N)()
                def measure(d,h):
                    for _ in range(4):self.assertEqual(d.stream_run(h,inp,out,N,drive),1)
                    start=time.perf_counter_ns()
                    for _ in range(64):self.assertEqual(d.stream_run(h,inp,out,N,drive),1)
                    return (time.perf_counter_ns()-start)/(64*N)
                bt=[];ct=[]
                for j in range(5):
                    if j%2:ct.append(measure(lib,b));bt.append(measure(orig,a))
                    else:bt.append(measure(orig,a));ct.append(measure(lib,b))
                return u,v,bt,ct,int(lib.stream_latency(b)),int(lib.stream_bytes(b))
            finally:orig.stream_destroy(a);lib.stream_destroy(b)
        def tone_render(plan,x,drive):
            h=configured(plan)
            try:
                y=process(lib,h,x*4,drive,127);delay=lib.stream_latency(h)
                return y[2*N+delay:3*N+delay]
            finally:lib.stream_destroy(h)
        train=[(48000,103,'tones',4.3),(44100,107,'burst',3.8),(48000,109,'noise',4.8)]
        frozen=discover(render,coeffs,train)
        result=qualify(render,coeffs,frozen,[(44100,113,'steps',4.1),(48000,127,'noise',4.7),(96000,131,'burst',3.9)],
                       tone_render,[(44100,37,.83,4.2),(48000,86,.76,3.8)])
        print('SUFFICIENCY R14 trials',[(r['plan']['mode'],r['plan']['budget'],r['plan']['retained_multiplications'],r['plan']['analytic_error_bound'],r['worst_ratio'],r['worst_error']) for r in result['audit']],flush=True)
        print('SUFFICIENCY R14 decisions',[(r['additional_error_limit'],r['accepted']['mode'] if r['accepted'] else None,r['accepted']['retained_multiplications'] if r['accepted'] else None,r['worst_ratio'],r['worst_error']) for r in result['results']],flush=True)
        print('SUFFICIENCY R14 absolute',[(r['plan']['mode'],r['plan']['budget'],r['worst_quality_db'],r['absolute_passes']) for r in result['absolute_quality']],flush=True)
        out=os.environ.get('FORGE_SUFF_EVIDENCE')
        if out:Path(out).write_text(json.dumps({'frozen':frozen,'qualification':result},indent=2),encoding='utf-8')
