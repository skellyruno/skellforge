import ctypes as c
import copy
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from skellforge.factory_hybrid import generate,export
from skellforge.factory_core_chain import CORE_REV,FLANG_REV

SPEC=Path(__file__).resolve().parents[1]/'examples'/'forge-hybrid-vocal.json'
def fixture():return json.loads(SPEC.read_text())

class Schema(unittest.TestCase):
    def test_determinism_and_contract(self):
        s=fixture();a,m=generate(s);self.assertEqual((a,m),generate(s))
        self.assertEqual(len(m['chain']),7);self.assertEqual(len(m['stages']),5)
        self.assertEqual(len(a),6)
        self.assertEqual([x['source'] for x in m['stages']],['reuse','original','original','original','reuse'])
        self.assertFalse(m['vst3_export_verified'])
        self.assertTrue(any(x['key']=='tune--speed' for x in m['parameters']))
        self.assertFalse(any(x['key']=='dynamics--ratio' for x in m['parameters']))
        self.assertTrue(any(x['key']=='dynamics--ratio' for x in m['creation_settings']))
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp)/'project';export(s,dest)
            with self.assertRaises(FileExistsError):export(s,dest)
    def test_reject(self):
        s=fixture();s['chain'].append(s['chain'][0])
        with self.assertRaises(ValueError):generate(s)
        s=fixture();s['chain'][2]['candidate']='skellcore'
        with self.assertRaises(ValueError):generate(s)
        s=fixture();s['chain'][1]['values']['gain']=float('nan')
        with self.assertRaises(ValueError):generate(s)

@unittest.skipUnless(os.environ.get('SKELLCORE_SOURCE') and os.environ.get('SKELLFLANG_SOURCE'),'Requires exact local core/Flang sources')
class Compiled(unittest.TestCase):
    def test_hybrid_vocal(self):
        core=Path(os.environ['SKELLCORE_SOURCE']);flang=Path(os.environ['SKELLFLANG_SOURCE'])
        for p,rev in ((core,CORE_REV),(flang,FLANG_REV)):
            self.assertEqual(subprocess.check_output(['git','-C',str(p),'rev-parse','HEAD'],text=True).strip(),rev)
        s=fixture()
        files,m=generate(s)
        compilers=[x for x in ('g++','clang++') if shutil.which(x)]
        self.assertTrue(compilers)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name,text in files.items():(root/name).write_text(text)
            for compiler in compilers:
                so=root/(compiler+'.so')
                subprocess.run([compiler,'-std=c++17','-O2','-fno-fast-math','-ffp-contract=off','-shared','-fPIC',
                                '-I',str(core/'SkellCore'/'include'),'-I',str(flang/'Source'),
                                *[str(root/name) for name in files],'-o',str(so)],check=True)
                d=c.CDLL(str(so))
                d.forge_hybrid_create.argtypes=[c.c_double,c.c_size_t];d.forge_hybrid_create.restype=c.c_void_p
                d.forge_hybrid_destroy.argtypes=[c.c_void_p];d.forge_hybrid_destroy.restype=None
                d.forge_hybrid_latency.argtypes=[c.c_void_p];d.forge_hybrid_latency.restype=c.c_uint
                d.forge_hybrid_set.argtypes=[c.c_void_p,c.c_uint32,c.c_double];d.forge_hybrid_set.restype=c.c_int
                self.assertFalse(d.forge_hybrid_create(1000,256))
                self.assertFalse(d.forge_hybrid_create(48000,0))
                for bits,T in ((32,c.c_float),(64,c.c_double)):
                    ptr=c.POINTER(T)
                    fn=getattr(d,f'forge_hybrid_process{bits}')
                    args=[c.c_void_p,c.POINTER(ptr),c.POINTER(ptr),c.c_size_t]
                    fn.argtypes=args;fn.restype=c.c_int
                    for rate in (44100,48000,96000,192000):
                        # Compare generated orchestration to the separately
                        # exported stage functions, including the pitch backend.
                        n=rate//4
                        x=[(.16*math.sin(2*math.pi*205*i/rate)+.06*math.sin(2*math.pi*410*i/rate)) if i<rate//8 else 0. for i in range(n)]
                        x[10]=float('nan')
                        l=(T*n)(*x);r=(T*n)(*[v*.65 for v in x])
                        outL=(T*n)();outR=(T*n)();refL=(T*n)(*l);refR=(T*n)(*r)
                        h=d.forge_hybrid_create(rate,256);self.assertTrue(h)
                        states=[]
                        try:
                            latency=d.forge_hybrid_latency(h);self.assertGreater(latency,0)
                            for i,stage in enumerate(m['stages']):
                                prefix=f'forge_stage_{i:02d}'
                                create=getattr(d,prefix+'_create');create.argtypes=[c.c_double];create.restype=c.c_void_p
                                destroy=getattr(d,prefix+'_destroy');destroy.argtypes=[c.c_void_p];destroy.restype=None
                                st=create(rate);self.assertTrue(st);states.append((st,destroy))
                                proc=getattr(d,prefix+f'_process{bits}');proc.argtypes=args;proc.restype=c.c_int
                                buf=(ptr*2)(refL,refR)
                                self.assertEqual(proc(st,buf,buf,n),1)
                            for i in range(0,n,256):
                                a=(ptr*2)(c.cast(c.byref(l,i*c.sizeof(T)),ptr),c.cast(c.byref(r,i*c.sizeof(T)),ptr))
                                b=(ptr*2)(c.cast(c.byref(outL,i*c.sizeof(T)),ptr),c.cast(c.byref(outR,i*c.sizeof(T)),ptr))
                                self.assertEqual(fn(h,a,b,min(256,n-i)),1)
                            self.assertEqual(list(outL),list(refL));self.assertEqual(list(outR),list(refR))
                            self.assertTrue(all(math.isfinite(v) for v in outL))
                            self.assertGreater(sum(v*v for v in outL),.01)
                            self.assertGreater(sum(v*v for v in outL[rate//5:]),1e-8)
                            before=outL[0]
                            self.assertEqual(fn(h,(ptr*2)(l,r),(ptr*2)(outL,outR),257),0)
                            self.assertEqual(outL[0],before)
                            control=next(p for p in m['parameters'] if p['key']=='echo--mix')
                            self.assertEqual(d.forge_hybrid_set(h,control['id'],.5),1)
                            self.assertEqual(d.forge_hybrid_set(h,control['id'],float('nan')),0)
                            self.assertEqual(d.forge_hybrid_set(h,0,.5),0)
                        finally:
                            for st,destroy in states:destroy(st)
                            d.forge_hybrid_destroy(h)
                print(compiler,'PASS generated hybrid vocal chain: 8 rate/precision cases, stage parity, latency, tails and bounds',flush=True)
