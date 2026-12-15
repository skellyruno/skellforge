import ctypes as c
import math
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
from skellforge.factory_spectral_program import capsule,design_spectral,emit,choose_resolution,design_spectral_intent,optimize_spectral_intent

from skellforge.factory_spectral_discovery import discover, equation, seed, _mutations
from skellforge.factory_discovery_memory import DiscoveryMemory

class Contracts(unittest.TestCase):
    def test_design(self):
        a=design_spectral('Spectral: reduce frequencies above 3000 Hz by 24 dB with 500 Hz transition')
        self.assertEqual(capsule(a['source'],a['defaults'])[:8],b'SKFSP001')
        for s in ('out=delay(f,.1)','s0=f;out=s0','out=dt','out=x','out=__import__("os")'):
            with self.assertRaises(ValueError):capsule(s)
        with self.assertRaises(ValueError):capsule('out=1',size=4096)


    def test_composed_intents(self):
        a=design_spectral('clean up muddy vocals and strongly tame harsh highs')
        b=design_spectral('strongly tame harsh highs and clean up muddy vocals')
        self.assertEqual(a['source'],b['source'])
        self.assertEqual(a['defaults'],(.5,.75,0.,1.))
        self.assertEqual(a['labels'],('Mud reduction dB','Harshness reduction dB','Reserved','Wet'))
        self.assertEqual(capsule(a['source'],a['defaults']),capsule(b['source'],b['defaults']))
        dynamic=design_spectral('gently remove rumble, reduce sibilance and suppress quiet bins')
        self.assertEqual(dynamic['goals'],('rumble','sibilance','quiet'))
        self.assertEqual(capsule(dynamic['source'],dynamic['defaults'])[:8],b'SKFSP001')
        for text in ('remove rumble and reduce rumble','remove rumble and add reverb',
                     'remove rumble and','remove rumble, reduce muddiness, tame harshness and reduce sibilance',
                     'make this sound amazing','remove rumble; import os'):
            with self.subTest(text=text),self.assertRaises(ValueError):
                design_spectral(text)

    def test_optimizer_policy(self):
        train=[(48000,[1.]*16,[.25]*16)]
        holdout=[(44100,[.5]*16,[.5]*16)]
        calls=[]
        def render(blob,rate,x):
            import struct
            size=struct.unpack_from('<I',blob,8)[0]
            strength=struct.unpack_from('<d',blob,20)[0]
            calls.append((rate,size,strength))
            return [0.]*size+[strength*v if rate==48000 else (1. if strength==.5 else .1)*v
                              for v in x[:-size]]
        report=optimize_spectral_intent(render,'reduce muddiness',train,holdout,max_latency_ms=25)
        self.assertEqual(report['candidate_count'],6)
        self.assertEqual(report['selected_defaults'][0],.25)
        self.assertEqual(report['accepted_defaults'][0],.5)
        self.assertEqual(report['accepted_size'],512)
        self.assertFalse(report['promoted'])
        self.assertEqual(sum(rate==44100 for rate,_,_ in calls),2)
        self.assertTrue(all(size<=1024 for _,size,_ in calls))
        for bad in (0,float('nan'),True,5):
            with self.assertRaises(ValueError):
                optimize_spectral_intent(render,'reduce muddiness',train,holdout,max_latency_ms=bad)
        with self.assertRaises(ValueError):
            optimize_spectral_intent(render,'reduce muddiness',train,train,max_latency_ms=25)


    def test_discovery_generation_and_holdout_gate(self):
        goals=('mud','harsh');g=seed(goals)
        expressions={equation(goals,m) for m in _mutations(g,goals)}
        self.assertGreater(len(expressions),12)
        for expression in expressions:
            self.assertEqual(capsule(expression)[:8],b'SKFSP001')
        calls=[]
        # Policy mock: reward any changed architecture on training but force
        # its failure on holdout. Do not report this as an audio benchmark.
        import hashlib
        original=design_spectral_intent('reduce muddiness')['source']
        baseline_programs={capsule(original,(p,0.,0.,1.),512)[52:-4]
                           for p in (.25,.5,.75,.125,.375,.625,.875)}
        def renderer(blob,rate,x):
            n=int.from_bytes(blob[8:12],'little')
            base=blob[52:-4] in baseline_programs
            calls.append((rate,n))
            factor=(.7 if base else .3) if rate==48000 else (1. if base else .1)
            return [0.]*n+[factor*v for v in x[:-n]]
        train=[(48000,[1.]*16,[.3]*16)]
        held=[(44100,[.5]*16,[.5]*16)]
        q=discover(renderer,'reduce muddiness',train,held,max_latency_ms=12,structural_budget=20)
        self.assertFalse(q['promoted'])
        self.assertEqual(q['accepted']['sha256'],q['baseline']['sha256'])
        self.assertGreater(q['structural_candidates'],0)
        self.assertEqual(sum(r==44100 for r,n in calls),2)
        self.assertEqual(calls[-2:],[(44100,512),(44100,512)])
        self.assertTrue(all(n==512 for _,n in calls))
        self.assertEqual(len({r['sha256'] for r in q['trials']}),q['candidate_count'])
        for r in q['trials']:
            self.assertEqual(hashlib.sha256(capsule(r['source'],r['params'],r['size'])).hexdigest(),r['sha256'])
        with self.assertRaises(ValueError):
            discover(renderer,'reduce muddiness',train,train,max_latency_ms=12)

@unittest.skipUnless(os.environ.get('FORGE_FFT_TEST'),'Dedicated native FFT qualification')
class Native(unittest.TestCase):
    def test_fft_and_selection(self):
        if not os.environ.get('FORGE_FFT_WORKER'):
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-p','test_spectral_program.py','-v'],env=dict(os.environ,FORGE_FFT_WORKER=tmp),check=True,timeout=180)
            return
        root=Path(os.environ['FORGE_FFT_WORKER']);emit(root/'src')
        subprocess.run(['cmake','-S',str(root/'src'),'-B',str(root/'build')]+(['-A','x64'] if os.name=='nt' else ['-DCMAKE_BUILD_TYPE=Release']),check=True)
        subprocess.run(['cmake','--build',str(root/'build'),'--config','Release'],check=True)
        d=c.CDLL(str(next((root/'build').rglob('forge-spectral.dll' if os.name=='nt' else 'libforge-spectral.so'))))
        d.forge_spectral_create.argtypes=[c.c_double,c.c_void_p,c.c_size_t];d.forge_spectral_create.restype=c.c_void_p
        d.forge_spectral_destroy.argtypes=[c.c_void_p];d.forge_spectral_destroy.restype=None
        d.forge_spectral_latency.argtypes=[c.c_void_p];d.forge_spectral_latency.restype=c.c_uint
        def render(blob,rate,x,bits=64,block=256):
            T=c.c_double if bits==64 else c.c_float;P=c.POINTER(T)
            fn=getattr(d,'forge_spectral_process'+str(bits));fn.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t];fn.restype=c.c_int
            h=d.forge_spectral_create(rate,blob,len(blob));self.assertTrue(h)
            self.assertEqual(d.forge_spectral_latency(h),int.from_bytes(blob[8:12],'little'))
            y=[]
            try:
                for start in range(0,len(x),block):
                    n=min(block,len(x)-start);A=T*n;l,r=A(*x[start:start+n]),A();u,v=A(),A()
                    self.assertEqual(fn(h,(P*2)(l,r),(P*2)(u,v),n),1)
                    self.assertTrue(all(a==0 for a in v));y.extend(u)
            finally:d.forge_spectral_destroy(h)
            return y
        rng=random.Random(37);x=[rng.uniform(-.5,.5) for _ in range(5000)]
        cases=0;worst=0.
        for rate in (44100,48000,96000,192000):
            for size in (512,1024,2048):
                blob=capsule('out=1',size=size)
                for bits in (32,64):
                    a=render(blob,rate,x+[0.]*size,bits,17);b=render(blob,rate,x+[0.]*size,bits,256)
                    self.assertEqual(a,b)
                    error=max(abs(v-w) for v,w in zip(a[size:],x));worst=max(worst,error)
                    self.assertLess(error,4e-8 if bits==32 else 1e-12)
                    self.assertLess(max(abs(v) for v in a[:size]),1e-12)
                    cases+=1
        a=design_spectral('reduce frequencies above 3000 Hz by 24 dB with 500 Hz transition')
        blob=capsule(a['source'],a['defaults'],1024)
        def gain(f):
            x=[.2*math.sin(2*math.pi*f*i/48000) for i in range(24000)]
            y=render(blob,48000,x+[0.]*1024)[1024:]
            return math.sqrt(sum(v*v for v in y[4096:-4096])/sum(v*v for v in x[4096:-4096]))
        low,high=gain(750),gain(9000)
        self.assertAlmostEqual(low,1.,places=4);self.assertAlmostEqual(high,10**(-24/20),places=4)
        # A separate target is an ideal two-tone split, not an output of the
        # candidate. Close frequencies make the resolution trade-off measurable.
        def fixture(rate,lo,hi,phase):
            x=[];target=[]
            for i in range(16000):
                env=min(1.,i/2048,(15999-i)/2048)
                l=.2*math.sin(2*math.pi*lo*i/rate+phase)*env
                h=.2*math.sin(2*math.pi*hi*i/rate+.3)*env
                x.append(l+h);target.append(l+h*10**(-24/20))
            return rate,x,target
        q=design_spectral('reduce frequencies above 3000 Hz by 24 dB with 100 Hz transition')
        report=choose_resolution(render,q['source'],q['defaults'],[fixture(48000,2880,3180,.1)],[fixture(44100,2850,3220,.7)])
        self.assertTrue(report['promoted'])
        print('PASS FFT reconstruction',cases,'cases; max error',worst,'low/high gain',low,high,'resolution selection',report,flush=True)

        # Native evaluation of a composed plain-language design. Independent
        # tone targets specify unequal attenuation, rather than render a candidate.
        def composed_fixture(rate,phase):
            x=[];target=[]
            for i in range(12000):
                env=min(1.,i/1024,(11999-i)/1024)
                mud=.2*math.sin(2*math.pi*300*i/rate+phase)*env
                harsh=.18*math.sin(2*math.pi*4000*i/rate+.3)*env
                mid=.15*math.sin(2*math.pi*1000*i/rate+.7)*env
                x.append(mud+harsh+mid)
                target.append(mud*10**(-6/20)+harsh*10**(-18/20)+mid)
            return rate,x,target
        intent='clean up muddy vocals and tame harsh highs'
        report=optimize_spectral_intent(render,intent,[composed_fixture(48000,.1)],
                                         [composed_fixture(44100,.9)],max_latency_ms=25)
        self.assertEqual(report['candidate_count'],18)
        self.assertTrue(report['promoted'])
        self.assertLess(report['accepted_holdout_error'],report['baseline_holdout_error']*.95)
        self.assertLessEqual(report['worst_case_latency_ms'],25)
        self.assertFalse(report['release_qualified'])
        print('PASS composed native spectral optimization',
              {k:v for k,v in report.items() if k not in ('design','training')},flush=True)
        # A magnitude-dependent composed program must also execute natively.
        mixed=design_spectral_intent('remove rumble and gently suppress quiet bins')
        for rate in (44100,96000):
            for bits in (32,64):
                z=[.1*math.sin(2*math.pi*1000*i/rate) for i in range(5000)]
                p=capsule(mixed['source'],mixed['defaults'],512)
                a=render(p,rate,z+[0.]*512,bits,17)
                b=render(p,rate,z+[0.]*512,bits,256)
                self.assertEqual(a,b)
                self.assertTrue(all(math.isfinite(v) for v in a))
                self.assertGreater(sum(v*v for v in a),0)
        print('PASS composed magnitude-dependent native block parity: 4 cases',flush=True)
        # Independent multitone target: reduce narrow trouble regions while
        # retaining nearby frequencies. Different phases/rates/frequencies
        # in the held-out fixture; not a candidate-produced target.
        def narrow_fixture(rate,offset,phase):
            tones=((300+offset, .22, 10**(-12/20)),
                   (455+offset,.17,1.),(4000+offset,.18,10**(-12/20)),
                   (5500+offset,.16,1.),(1000,.15,1.))
            x=[];y=[]
            for i in range(10000):
                env=min(1.,i/1024,(9999-i)/1024)
                parts=[amp*math.sin(2*math.pi*f*i/rate+phase*(j+1))*env
                       for j,(f,amp,gain) in enumerate(tones)]
                x.append(sum(parts))
                y.append(sum(v*t[2] for v,t in zip(parts,tones)))
            return rate,x,y
        q=discover(render,'reduce muddiness and tame harsh highs',
                   [narrow_fixture(48000,0,.11)],
                   [narrow_fixture(44100,5,.37),narrow_fixture(48000,-5,.83)],
                   max_latency_ms=25,structural_budget=120)
        self.assertTrue(q['discovered_architecture'],q['selected'])
        self.assertLess(max(q['accepted_holdout_errors']),.95*max(q['baseline_holdout_errors']))
        self.assertTrue(all(b<=a+1e-9 for a,b in zip(q['baseline_holdout_errors'],q['accepted_holdout_errors'])))
        self.assertLessEqual(q['worst_case_latency_ms'],25)
        self.assertFalse(q['release_qualified'])
        accepted=q['accepted']
        print('PASS native spectral architecture discovery',
              {k:q[k] for k in ('candidate_count','baseline_candidates','structural_candidates',
               'rejected_compile','baseline_holdout_errors','accepted_holdout_errors',
               'latency_samples','discovered_architecture')},
              'accepted',accepted,flush=True)
        # Recreate winning exact capsule, verify native partition parity
        # under both float precisions and stereo channel isolation.
        p=capsule(accepted['source'],accepted['params'],accepted['size'])
        for rate in (44100,48000,96000,192000):
            for bits in (32,64):
                x=narrow_fixture(rate,0,.53)[1]+[0.]*accepted['size']
                a=render(p,rate,x,bits,17);b=render(p,rate,x,bits,256)
                self.assertEqual(a,b)
        print('PASS discovered capsule block parity: 8 cases',flush=True)
        # Reopen on-disk evidence in a fresh object, use prior winner as a seed
        # on different training audio and refuse reused holdout data.
        with tempfile.TemporaryDirectory() as folder:
            mem=DiscoveryMemory(folder)
            first=discover(render,'reduce muddiness and tame harsh highs',
                [narrow_fixture(48000,0,.11)],
                [narrow_fixture(44100,5,.37),narrow_fixture(48000,-5,.83)],
                max_latency_ms=25,structural_budget=120,memory=mem)
            self.assertTrue(first['discovered_architecture'])
            saved=DiscoveryMemory(folder)
            second=discover(render,'reduce muddiness and tame harsh highs',
                [narrow_fixture(48000,2,.22)],[narrow_fixture(44100,-3,.63)],
                max_latency_ms=25,structural_budget=1,memory=saved)
            self.assertEqual(second['learned_candidates'],1)
            self.assertIn(first['accepted']['sha256'],[r['sha256'] for r in second['trials'] if r['stage']==-1])
            self.assertEqual(len(saved.records()),2)
            with self.assertRaisesRegex(ValueError,'previously used'):
                discover(render,'reduce muddiness and tame harsh highs',
                    [narrow_fixture(48000,2,.22)],[narrow_fixture(44100,5,.37)],
                    max_latency_ms=25,memory=saved)
            print('PASS persistent spectral reuse',second['learned_candidates'],
                  'historical seed; fresh holdout',second['baseline_holdout_errors'],
                  second['accepted_holdout_errors'],'promoted',second['promoted'],flush=True)
        # Meta optimization sees two separate task cohorts, each with its own
        # inner audio split. Never use qualification errors to choose strategy.
        from skellforge.factory_recursive_intelligence import learn_policy,save_policy,load_policy,discover_with_policy
        prompt='reduce muddiness and tame harsh highs'
        development=[(prompt,[narrow_fixture(48000,1,.17)],[narrow_fixture(44100,3,.29)])]
        qualification=[(prompt,[narrow_fixture(48000,-2,.47)],[narrow_fixture(44100,-4,.81)])]
        policy=learn_policy(render,development,qualification,structural_budget=6)
        self.assertEqual(len(policy['development_trials']),5)
        self.assertTrue(all(t['attempts']<=6 for trial in policy['development_trials'] for t in trial['tasks']))
        if policy['promoted']:
            self.assertLess(policy['qualification_challenger']['mean_ratio'],.95*policy['qualification_baseline']['mean_ratio'])
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'policy.json';save_policy(path,policy)
            saved=load_policy(path);self.assertEqual(saved['strategy'],policy['strategy'])
            with self.assertRaises(ValueError):
                discover_with_policy(render,prompt,*qualification[0][1:],saved)
            result=discover_with_policy(render,prompt,[narrow_fixture(48000,6,.91)],
                                        [narrow_fixture(44100,7,.33)],saved)
            self.assertEqual(result['strategy'],saved['strategy'])
            self.assertFalse(result['release_qualified'])
        print('PASS recursive native search policy',
              {k:policy[k] for k in ('strategy','selected_strategy','promoted','budget')},
              'development',[(x['strategy'],x['mean_ratio']) for x in policy['development_trials']],
              'qualification',policy['qualification_baseline']['mean_ratio'],policy['qualification_challenger']['mean_ratio'],
              'fresh',result['accepted_holdout_errors'],flush=True)
