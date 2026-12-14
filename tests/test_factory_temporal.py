"""Independent compiled temporal kernels; objective gates, no listening claims."""
import ctypes as c
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import unittest
from skellforge.factory_temporal import generate,FAMILIES

class Kernel:
    def __init__(self,source,compiler,path):
        path.mkdir();cpp=path/'graph.cpp';cpp.write_text(source)
        lib=path/'graph.so'
        subprocess.run([compiler,'-std=c++17','-O2','-Wall','-Wextra','-Werror',
                        '-fno-fast-math','-ffp-contract=off','-shared','-fPIC',str(cpp),'-o',str(lib)],check=True)
        self.d=c.CDLL(str(lib));self.d.lab_create.argtypes=[c.c_double];self.d.lab_create.restype=c.c_void_p
        self.d.lab_destroy.argtypes=[c.c_void_p];self.d.lab_destroy.restype=None
        self.digest=hashlib.sha256(lib.read_bytes()).hexdigest()
    def run(self,x,y,sr,bits=64,block=256,pitch=False):
        T=c.c_float if bits==32 else c.c_double;ptr=c.POINTER(T)
        fn=getattr(self.d,'lab_process'+str(bits));fn.argtypes=[c.c_void_p,c.POINTER(ptr),c.POINTER(ptr),c.c_size_t];fn.restype=c.c_int
        n=len(x);l=(T*n)(*x);r=(T*n)(*y);a=(T*n)();b=(T*n)()
        h=self.d.lab_create(sr)
        if not h:raise RuntimeError('prepare failed')
        try:
            assert fn(h,None,None,0)==1
            invalid=(ptr*2)(l,ptr());out=(ptr*2)(a,b)
            assert fn(h,invalid,out,n)==0
            for i in range(0,n,block):
                ip=(ptr*2)(c.cast(c.byref(l,i*c.sizeof(T)),ptr),c.cast(c.byref(r,i*c.sizeof(T)),ptr))
                op=(ptr*2)(c.cast(c.byref(a,i*c.sizeof(T)),ptr),c.cast(c.byref(b,i*c.sizeof(T)),ptr))
                assert fn(h,ip,op,min(block,n-i))==1
            result=list(a),list(b)
            assert all(math.isfinite(v) for plane in result for v in plane)
            metrics={}
            if pitch:
                for key in ('frequency','confidence','ratio'):
                    read=getattr(self.d,'lab_pitch_'+key);read.argtypes=[c.c_void_p];read.restype=c.c_double
                    metrics[key]=read(h)
                work=self.d.lab_pitch_peak_pair_work;work.argtypes=[c.c_void_p];work.restype=c.c_uint
                metrics['peak_pair_work']=work(h)
            return *result,metrics
        finally:self.d.lab_destroy(h)

class Contracts(unittest.TestCase):
    def test_schema(self):
        for effect,variants in FAMILIES.items():
            for v in variants:self.assertEqual(generate(effect,v),generate(effect,v))
        for bad in (True,float('nan'),float('inf'),0):
            with self.assertRaises(ValueError):generate('delay','linear',{'time':bad})
        with self.assertRaises(ValueError):generate('pitch','fictional')

@unittest.skipUnless(os.name=='posix' and os.environ.get('FORGE_TEMPORAL_REPORT'),'Dedicated POSIX compiled lab job')
class Compiled(unittest.TestCase):
    def test_temporal_and_pitch(self):
        compilers=[x for x in ('g++','clang++') if shutil.which(x)]
        self.assertTrue(compilers)
        report={'schema':1,'platform':platform.platform(),'release_qualified':False,'results':[]}
        with tempfile.TemporaryDirectory() as tmp:
            for compiler in compilers:
                version=subprocess.check_output([compiler,'--version'],text=True).splitlines()[0]
                pitch_reference=None
                for effect,variants in FAMILIES.items():
                    for v in variants:
                        settings={'mix':1.}
                        if effect=='reverb':settings.update(decay=1.2,damping=0.)
                        src,m=generate(effect,v,settings)
                        k=Kernel(src,compiler,Path(tmp)/(compiler+effect+v))
                        row={**m,'compiler':version,'binary_sha256':k.digest,'metrics':[]}
                        report['results'].append(row)
                        for sr in (44100,48000,96000,192000):
                            for bits in (32,64):
                                x=[.2*math.sin(2*math.pi*217*i/sr) for i in range(2048)]
                                x[1]=float('nan');x[2]=float('inf')
                                a,b,_=k.run(x,[0.]*len(x),sr,bits,17)
                                aa,bb,_=k.run(x,[0.]*len(x),sr,bits,256)
                                self.assertEqual(a,aa);self.assertEqual(b,bb)
                                if effect!='reverb':self.assertTrue(all(v==0 for v in b))
                        sr=48000
                        if effect=='delay':
                            x=[.5]+[0.]*(sr//2-1)
                            a,b,_=k.run(x,[0.]*len(x),sr)
                            for i,expected in ((4800,.5),(9600,.25),(14400,.125)):
                                self.assertAlmostEqual(a[i],expected,places=12)
                            self.assertEqual(sum(v*v for v in a[:4800]),0.)
                            row['metrics'].append({'echo_peaks':[a[i] for i in (4800,9600,14400)]})
                        elif effect=='chorus':
                            x=[.2*math.sin(2*math.pi*700*i/sr) for i in range(sr//2)]
                            a,b,_=k.run(x,x,sr)
                            difference=sum((l-r)**2 for l,r in zip(a,b))
                            if v=='sine':self.assertEqual(difference,0.)
                            else:self.assertGreater(difference,.1)
                            self.assertGreater(sum(v*v for v in a),1.)
                            row['metrics'].append({'stereo_difference_energy':difference})
                        elif effect=='reverb':
                            x=[.5]+[0.]*(sr*3-1)
                            a,b,_=k.run(x,[0.]*len(x),sr)
                            self.assertGreater(sum(v*v for v in b),1e-6)
                            energy=lambda s,e:sum(l*l+r*r for l,r in zip(a[s:e],b[s:e]))
                            early=energy(sr//5,2*sr//5);late=energy(sr,6*sr//5)
                            self.assertGreater(early,0.);self.assertLess(late,early*.02)
                            self.assertLess(max(map(abs,a+b)),1.)
                            row['metrics'].append({'late_to_early_db':10*math.log10(max(late,1e-30)/early),'stereo_energy':sum(v*v for v in b)})
                        else:
                            for sr in (44100,48000,96000,192000):
                                for f in (82.4,217.,437.,683.):
                                    n=sr//3
                                    x=[.25*math.sin(2*math.pi*f*i/sr)+.08*math.sin(4*math.pi*f*i/sr) for i in range(n)]
                                    a,b,m=k.run(x,x,sr,pitch=True)
                                    cents=1200*math.log2(m['frequency']/f)
                                    self.assertLess(abs(cents),12.)
                                    self.assertGreater(m['confidence'],.8)
                                    target=440*2**((round(69+12*math.log2(f/440))-69)/12)
                                    ratio=target/f
                                    self.assertLess(abs(m['ratio']-ratio),.01)
                                    self.assertGreater(sum(v*v for v in a),1.)
                                    row['metrics'].append({'rate':sr,'input_hz':f,'estimated_hz':m['frequency'],'cents_error':cents,'target_ratio':ratio,'actual_ratio':m['ratio']})
                            _,_,m=k.run([0.]*24000,[0.]*24000,48000,pitch=True)
                            self.assertEqual(m['frequency'],0.);self.assertEqual(m['confidence'],0.)
                            # Inspect output spectral peak on a detuned tone.
                            # Research only: dual-head sidebands can dominate.
                            sr=48000;f=230.;n=sr*2
                            x=[.2*math.sin(2*math.pi*f*i/sr) for i in range(n)]
                            a,_,_=k.run(x,x,sr,pitch=True)
                            y=a[-sr:]
                            def power(hz):
                                w=2*math.pi*hz/sr
                                return sum(z*math.cos(w*i) for i,z in enumerate(y))**2+sum(z*math.sin(w*i) for i,z in enumerate(y))**2
                            peak=max(range(215,251),key=power)
                            row['metrics'].append({'detuned_input_hz':f,'target_hz':233.0819,'dominant_output_hz':peak,'output_pitch_gate_pass':abs(peak-233.0819)<=2.})
                            if v in ('yin-period-aligned','yin-streaming'):
                                # New no-correction path must be exact delayed
                                # dry, rather than summing two misaligned taps.
                                src0,_=generate(effect,v,{'amount':0.,'mix':1.})
                                bypass=Kernel(src0,compiler,Path(tmp)/(compiler+v+'pitch-zero'))
                                sig=[.25*math.sin(2*math.pi*317*i/sr) for i in range(12000)]
                                a,_,_=bypass.run(sig,sig,sr,pitch=True)
                                lag=843  # 3 + 0.5 * round(48000*0.035)
                                self.assertEqual(a[:lag],[0.]*lag)
                                self.assertEqual(a[lag:],sig[:-lag])
                                row['metrics'].append({'zero_amount_delayed_dry_error':0.,'dry_delay_samples':lag})
                            if v=='yin-period-aligned':pitch_reference=k
                            if v=='yin-streaming':
                                self.assertIsNotNone(pitch_reference)
                                for sr in (44100,48000,96000,192000):
                                    n=sr*2
                                    phase=0.;x=[]
                                    for i in range(n):
                                        f=(137.,231.,447.,183.)[min(3,4*i//n)]
                                        phase+=2*math.pi*f/sr
                                        x.append(.2*math.sin(phase)+.05*math.sin(2*phase) if i<n-1000 else 0.)
                                    _,_,ref=pitch_reference.run(x,x,sr,pitch=True)
                                    _,_,stream=k.run(x,x,sr,pitch=True)
                                    self.assertAlmostEqual(stream['frequency'],ref['frequency'],places=7)
                                    self.assertAlmostEqual(stream['confidence'],ref['confidence'],places=9)
                                    self.assertAlmostEqual(stream['ratio'],ref['ratio'],places=9)
                                    self.assertGreater(ref['peak_pair_work'],0)
                                    self.assertLessEqual(stream['peak_pair_work']*128,ref['peak_pair_work'])
                                    row['metrics'].append({'rate':sr,'reference_peak_pair_work':ref['peak_pair_work'],'streaming_peak_pair_work':stream['peak_pair_work'],'frequency_difference_hz':abs(stream['frequency']-ref['frequency'])})
                        print(version,effect,v,row['metrics'],flush=True)
        Path(os.environ['FORGE_TEMPORAL_REPORT']).write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
