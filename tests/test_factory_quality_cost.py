import ctypes as c
import math,os,subprocess,tempfile,time,unittest
from pathlib import Path
from skellforge.factory_quality_cost import CPP,CANDIDATES,WIDE_CANDIDATES,N,discover,qualify

class Contract(unittest.TestCase):
    def test_candidate_domain(self):
        self.assertEqual(len(set(CANDIDATES)),12)
        with self.assertRaises(ValueError):discover(None,[(48000,1,.5,2.)]*2)

@unittest.skipUnless(os.environ.get('FORGE_QUALITY_COST_TEST'),'Dedicated native quality cost qualification')
class Native(unittest.TestCase):
    def test_quality_constrained_search(self):
        # Child process owns library handles; avoids Windows DLL temp cleanup.
        import sys
        if not os.environ.get('FORGE_QUALITY_COST_WORKER'):
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-p','test_factory_quality_cost.py','-v'],
                    env=dict(os.environ,FORGE_QUALITY_COST_WORKER=tmp),check=True,timeout=150)
            return
        root=Path(os.environ['FORGE_QUALITY_COST_WORKER'])
        (root/'quality.cpp').write_text(CPP,encoding='utf-8')
        (root/'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.20)\nproject(Quality LANGUAGES CXX)\nadd_library(quality SHARED quality.cpp)\ntarget_compile_features(quality PRIVATE cxx_std_17)\nif(MSVC)\n target_compile_options(quality PRIVATE /O2 /fp:strict)\nelse()\n target_compile_options(quality PRIVATE -O3 -fno-fast-math -ffp-contract=off)\nendif()\n',encoding='utf-8')
        subprocess.run(['cmake','-S',str(root),'-B',str(root/'build')]+(['-A','x64'] if os.name=='nt' else ['-DCMAKE_BUILD_TYPE=Release']),check=True)
        subprocess.run(['cmake','--build',str(root/'build'),'--config','Release'],check=True)
        lib=c.CDLL(str(next((root/'build').rglob('quality.dll' if os.name=='nt' else 'libquality.so'))))
        P=c.POINTER(c.c_double)
        lib.quality_create.argtypes=[c.c_uint,c.c_uint,c.c_uint,c.c_uint];lib.quality_create.restype=c.c_void_p
        lib.quality_destroy.argtypes=[c.c_void_p];lib.quality_destroy.restype=None
        lib.quality_run.argtypes=[c.c_void_p,P,P,c.c_double,c.c_uint];lib.quality_run.restype=c.c_int
        def render(candidate,x,drive):
            kind,bits,factor=candidate[:3]
            h=lib.quality_create(factor,bits,kind=='rational',len(candidate)==4);self.assertTrue(h)
            a=(c.c_double*N)(*x);b=(c.c_double*N)()
            try:
                self.assertEqual(lib.quality_run(h,a,b,drive,4),1)
                initial=list(b);times=[]
                for _ in range(5):
                    start=time.perf_counter_ns()
                    self.assertEqual(lib.quality_run(h,a,b,drive,32),1)
                    times.append((time.perf_counter_ns()-start)/(32*N))
                    self.assertEqual(initial,list(b))
                return initial,times
            finally:lib.quality_destroy(h)
        # Independent base-rate and DC correctness controls, including
        # interpolation normalization. The search target stays true tanh.
        for candidate in CANDIDATES+WIDE_CANDIDATES:
            y,_=render(candidate,[.2]*N,3.)
            expected=math.tanh(.6) if candidate[0]=='tanh' else .6*(27+.36)/(27+9*.36)
            self.assertLess(max(abs(v-expected) for v in y),2e-6)
        train=[(48000,43,.84,4.4),(44100,67,.78,3.9),(48000,81,.69,3.5)]
        frozen=discover(render,train)
        result=qualify(render,frozen,[(44100,49,.79,4.1),(48000,73,.87,4.6),(44100,93,.71,3.7)])
        self.assertEqual(len(frozen['plan']['trials']),12)
        self.assertEqual(len(result['audit']),12)
        for v in result['results']:
            if v['accepted'] is not None:self.assertLessEqual(v['holdout_quality_db'],v['floor_db'])
        with self.assertRaises(ValueError):qualify(render,frozen,[train[0],(44100,93,.71,3.7)])
        print('QUALITY COST R12 development',[(v['candidate'],v['worst_quality_db'],v['worst_median_cost']) for v in frozen['plan']['trials']],flush=True)
        print('QUALITY COST R12 audit',[(v['candidate'],v['worst_quality_db'],v['worst_median_cost']) for v in result['audit']],flush=True)
        print('QUALITY COST R12 decisions',result['results'],flush=True)
        # Probe the diagnosed passband problem with small-signal tone near
        # Nyquist (no substantial harmonic distortion). New profile widens
        # the passband and lengthens the transition filter; keep old profile
        # as a measured cost competitor, not a replaced baseline.
        from skellforge.factory_audio_quality import measure_tone_output
        edge=[.001*math.sin(2*math.pi*243*i/N) for i in range(N)]
        narrow,_=render(('tanh',64,4),edge,1.)
        wide,_=render(('tanh',64,4,'wide'),edge,1.)
        a=measure_tone_output(narrow,48000,243,.001,1.,4)
        b=measure_tone_output(wide,48000,243,.001,1.,4)
        self.assertLess(b['reference_error_db'],a['reference_error_db']-10.)
        print('QUALITY COST R12B edge passband',a,b,flush=True)
        # Never reuse R12 development or holdout bins as fresh evidence.
        # Include third harmonics near the base Nyquist boundary.
        new_train=[(48000,47,.83,4.3),(44100,79,.77,3.8),(48000,82,.68,3.6)]
        new_holdout=[(44100,39,.72,3.7),(48000,75,.86,4.4),(44100,83,.74,3.9)]
        extended=discover(render,new_train,candidates=CANDIDATES+WIDE_CANDIDATES)
        checked=qualify(render,extended,new_holdout)
        self.assertEqual(len(extended['plan']['trials']),20)
        self.assertEqual(len(checked['audit']),20)
        for v in checked['results']:
            if v['accepted'] is not None:self.assertLessEqual(v['holdout_quality_db'],v['floor_db'])
        print('QUALITY COST R12B development',[(v['candidate'],v['worst_quality_db'],v['worst_median_cost']) for v in extended['plan']['trials']],flush=True)
        print('QUALITY COST R12B audit',[(v['candidate'],v['worst_quality_db'],v['worst_median_cost']) for v in checked['audit']],flush=True)
        print('QUALITY COST R12B decisions',checked['results'],flush=True)
        import json
        out=os.environ.get('FORGE_QUALITY_EVIDENCE')
        if out:Path(out).write_text(json.dumps({'frozen':frozen,'qualification':result,'edge_probe':{'narrow':a,'wide':b},'extended_frozen':extended,'extended_qualification':checked},indent=2),encoding='utf-8')
