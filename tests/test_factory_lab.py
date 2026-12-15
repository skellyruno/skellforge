"""Compile the generated algorithms, evaluate common fixtures, retain every result."""
import ctypes as c
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import tempfile
import time
import unittest
from skellforge.factory_lab import generate,VARIANTS,CORE_REV

def power(y,f,sr):
    w=2*math.pi*f/sr
    re=math.fsum(x*math.cos(w*i) for i,x in enumerate(y))
    im=math.fsum(x*math.sin(w*i) for i,x in enumerate(y))
    return 2*(re*re+im*im)/len(y)**2

def alias(y,f,sr):
    fundamental=power(y,f,sr)
    wanted=sum(power(y,k*f,sr) for k in range(1,30,2) if k*f<sr/2)
    return 10*math.log10(max(1e-20,(math.fsum(x*x for x in y)/len(y)-wanted)/fundamental))

class Kernel:
    def __init__(self,src,compiler,path,include):
        path.mkdir()
        cpp=path/'graph.cpp';cpp.write_text(src)
        so=path/'graph.so'
        subprocess.run([compiler,'-std=c++17','-O3','-Wall','-Wextra','-Werror',
                        '-fno-fast-math','-ffp-contract=off','-shared','-fPIC',
                        '-I',str(include),str(cpp),'-o',str(so)],check=True)
        self.binary_sha=hashlib.sha256(so.read_bytes()).hexdigest()
        self.d=c.CDLL(str(so));self.d.lab_create.argtypes=[c.c_double];self.d.lab_create.restype=c.c_void_p
        self.d.lab_destroy.argtypes=[c.c_void_p];self.d.lab_destroy.restype=None
    def run(self,signal,right,sr,bits=64,block=256,timing=False):
        T=c.c_double if bits==64 else c.c_float
        ptr=c.POINTER(T);fn=getattr(self.d,'lab_process'+str(bits))
        fn.argtypes=[c.c_void_p,c.POINTER(ptr),c.POINTER(ptr),c.c_size_t];fn.restype=c.c_int
        n=len(signal);l=(T*n)(*signal);r=(T*n)(*right);a=(T*n)();b=(T*n)()
        h=self.d.lab_create(sr)
        if not h:raise RuntimeError('prepare failed')
        try:
            assert fn(h,None,None,0)==1
            bad=(ptr*2)(l,ptr());out=(ptr*2)(a,b)
            assert fn(h,bad,out,n)==0
            for i in range(0,n,block):
                ip=(ptr*2)(c.cast(c.byref(l,i*c.sizeof(T)),ptr),c.cast(c.byref(r,i*c.sizeof(T)),ptr))
                op=(ptr*2)(c.cast(c.byref(a,i*c.sizeof(T)),ptr),c.cast(c.byref(b,i*c.sizeof(T)),ptr))
                assert fn(h,ip,op,min(block,n-i))==1
            if not all(math.isfinite(x) for x in a) or not all(math.isfinite(x) for x in b):raise AssertionError('Nonfinite audio')
            result=list(a),list(b)
            med=None
            if timing:
                ip=(ptr*2)(l,r);op=(ptr*2)(a,b)
                times=[]
                for _ in range(7):
                    start=time.perf_counter_ns()
                    for j in range(30):assert fn(h,ip,op,n)==1
                    times.append((time.perf_counter_ns()-start)/(30*n))
                med=statistics.median(times)
            return *result,med
        finally:self.d.lab_destroy(h)

class Contracts(unittest.TestCase):
    def test_schema(self):
        for effect,candidates in VARIANTS.items():
            for candidate in candidates:
                self.assertEqual(generate(effect,candidate),generate(effect,candidate))
                self.assertFalse(generate(effect,candidate)[1]['release_qualified'])
        for bad in (True,float('nan'),float('inf'),99):
            with self.assertRaises(ValueError):generate('saturation','adaa',{'drive':bad})
        with self.assertRaises(ValueError):generate('compressor','fictional')
        with self.assertRaises(ValueError):generate('bell-eq','rbj',{'unrelated':1})

@unittest.skipUnless(os.environ.get('SKELLCORE_SOURCE'),'Requires pinned Core comparator')
class Battle(unittest.TestCase):
    def test_compiled_battle(self):
        core=Path(os.environ['SKELLCORE_SOURCE'])
        self.assertEqual(subprocess.check_output(['git','-C',str(core),'rev-parse','HEAD'],text=True).strip(),CORE_REV)
        compilers=[x for x in ('g++','clang++') if shutil.which(x)]
        self.assertTrue(compilers)
        report={'schema':1,'cpu':platform.processor() or platform.machine(),'platform':platform.platform(),
                'reference_core':CORE_REV,'release_qualified':False,'results':[]}
        with tempfile.TemporaryDirectory() as tmp:
            for compiler in compilers:
                version=subprocess.check_output([compiler,'--version'],text=True).splitlines()[0]
                kernels={}
                for family,variants in VARIANTS.items():
                    for candidate in variants:
                        src,m=generate(family,candidate)
                        kernels[family,candidate]=Kernel(src,compiler,Path(tmp)/(compiler+family+candidate),core/'SkellCore'/'include')
                        row={**m,'compiler':version,'binary_sha256':kernels[family,candidate].binary_sha,'measurements':[]}
                        report['results'].append(row)
                        k=kernels[family,candidate]
                        # Sample-rate, precision, block partition, channel isolation and finite gates.
                        for sr in (44100,48000,96000,192000):
                            for bits in (32,64):
                                x=[.3*math.sin(2*math.pi*330*i/sr) for i in range(1024)]
                                x[3]=float('nan');x[8]=float('inf')
                                a,b,_=k.run(x,[0.]*len(x),sr,bits,17)
                                aa,bb,_=k.run(x,[0.]*len(x),sr,bits,256)
                                self.assertEqual(a,aa);self.assertEqual(b,bb);self.assertTrue(all(v==0 for v in b))
                        # Same input, rate, duration, precision and block size across candidates.
                        sr=48000;n=4800
                        x=[.6*math.sin(2*math.pi*997*i/sr) for i in range(n)]
                        _,_,speed=k.run(x,x,sr,timing=True)
                        row['median_ns_per_stereo_frame']=speed
                        if family=='saturation':
                            # First sample warm-up removed; coherent frequencies with no
                            # wanted odd harmonic colliding with Nyquist.
                            for f in (5000,7000,9000,11000):
                                x=[.8*math.sin(2*math.pi*f*i/sr) for i in range(n+480)]
                                a,_,_=k.run(x,x,sr);y=a[480:]
                                metric=alias(y,f,sr)
                                fundamental=10*math.log10(power(y,f,sr))
                                row['measurements'].append({'fixture':'tone','hz':f,'alias_dbc':metric,'fundamental_db':fundamental})
                            # Constant input curve must match; alias reduction cannot
                            # come from lowering the static transfer curve.
                            for level in (-.8,-.1,0.,.1,.8):
                                a,_,_=k.run([level]*128,[level]*128,sr)
                                self.assertAlmostEqual(a[-1],math.tanh(4*level)/math.tanh(4),places=10)
                        elif family=='compressor':
                            x=[.02]*4800+[.5]*24000+[.02]*48000
                            a,b,_=k.run(x,[v*.4 for v in x],sr)
                            target=.5*10**(-(.75*(20*math.log10(.5)+24))/20)
                            error=abs(a[28799]-target)
                            self.assertLess(error,.003)
                            self.assertLess(max(abs(v*.4-w) for v,w in zip(a,b)),1e-12)
                            self.assertLess(abs(a[-1]-.02),.001)
                            steady=target/.5
                            settle=next(i for i in range(4800,28800) if a[i]/.5<=steady+.05)-4800
                            row['measurements'].append({'fixture':'step','steady_error':error,'attack_to_5pct_ms':1000*settle/sr,'final_release_error':abs(a[-1]-.02)})
                        else:
                            for f in (100,1000,10000):
                                x=[.1*math.sin(2*math.pi*f*i/sr) for i in range(n*2)]
                                a,_,_=k.run(x,x,sr)
                                gain=10*math.log10(power(a[n:],f,sr)/power(x[n:],f,sr))
                                self.assertAlmostEqual(gain,6. if f==1000 else 0.,delta=.15)
                                row['measurements'].append({'fixture':'bell-response','hz':f,'gain_db':gain})
                rows=[r for r in report['results'] if r['compiler']==version and r['effect']=='saturation']
                base=next(r for r in rows if r['candidate']=='direct')
                for row in rows:
                    if row is base:continue
                    improvements=[a['alias_dbc']-b['alias_dbc'] for a,b in zip(base['measurements'],row['measurements'])]
                    row['alias_improvement_db']=improvements
                    row['fundamental_change_db']=[b['fundamental_db']-a['fundamental_db'] for a,b in zip(base['measurements'],row['measurements'])]
                    # Research gate, not a listening or production superiority verdict.
                    row['alias_gate_pass']=min(improvements)>3.
                analytic=next(r for r in rows if r['candidate']=='adaa')
                self.assertTrue(analytic['alias_gate_pass'])
                cached=next(r for r in rows if r['candidate']=='adaa-cached')
                self.assertTrue(cached['alias_gate_pass'])
                # Held-out amplitude-modulated dual-tone and deterministic
                # pseudorandom step bursts, not the spectral/step tuning fixtures.
                import random
                rng=random.Random(918273)
                for sr in (44100,96000,192000):
                    n=8192
                    x=[(.05+.65*(.5+.5*math.sin(2*math.pi*7*i/sr)))*
                       (.6*math.sin(2*math.pi*1733*i/sr)+.4*math.sin(2*math.pi*6329*i/sr))
                       +.02*rng.uniform(-1.,1.) for i in range(n)]
                    for i in range(0,n,233):x[i]=rng.choice([-.9,.9,0.])
                    right=[v*.73 for v in reversed(x)]
                    for family,old,new,limit in (
                        ('saturation','adaa','adaa-cached',0.),
                        ('compressor','peak','peak-lut',.00015),
                        ('compressor','rms','rms-lut',.00015)):
                        a,b,_=kernels[family,old].run(x,right,sr)
                        aa,bb,_=kernels[family,new].run(x,right,sr)
                        error=max(abs(v-w) for v,w in zip(a+b,aa+bb))
                        self.assertLessEqual(error,limit)
                        row=next(r for r in report['results'] if r['compiler']==version and r['effect']==family and r['candidate']==new)
                        row.setdefault('heldout_max_abs_error',[]).append({'rate':sr,'max_abs_error':error,'reference':old})
        dest=Path(os.environ.get('FORGE_LAB_REPORT','forge-lab-report.json'))
        dest.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
        for row in report['results']:
            print(row['compiler'],row['effect'],row['candidate'],round(row['median_ns_per_stereo_frame'],2),
                  'alias_gain',row.get('alias_improvement_db'), 'metrics',row['measurements'],'heldout',row.get('heldout_max_abs_error'),flush=True)
