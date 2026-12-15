import ctypes as c
import copy
import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from skellforge.factory_project import project,export
from skellforge.factory_interactive import generate
from skellforge.factory_identity import parameter_id

SPEC=Path(__file__).resolve().parents[1]/'examples'/'forge-parallel-color.json'


def fixture():
    return json.loads(SPEC.read_text(encoding='utf-8'))


class ProjectTests(unittest.TestCase):
    def test_deterministic_and_variant(self):
        s=fixture();source,m,header,presets=project(s)
        s['nodes'].reverse();s['edges'].reverse()
        self.assertEqual((source,m,header,presets),project(s))
        s['variant']='juce-dev'
        other,b,_,p=project(s)
        self.assertEqual(source,other);self.assertEqual(p,presets)
        self.assertNotEqual(m['processor_fuid'],b['processor_fuid'])
        self.assertEqual(len(m['parameters']),8)
        self.assertEqual(m['ui_layout']['rows'],2)
        self.assertEqual(len(presets),3)
        self.assertIn('Warm Filter',header)
        self.assertNotIn('p_warm-filter',source)
        self.assertEqual(next(p['id'] for p in m['parameters'] if p['key']=='warm-filter'),parameter_id(s['product_uuid'],'warm-filter'))
        self.assertFalse(m['vst3_export_verified'])

    def test_revisions_and_rejection(self):
        s=fixture();_,m,_,_=project(s)
        s['nodes']=[n for n in s['nodes'] if n['id']!='bright-level']
        s['edges']=[e for e in s['edges'] if 'bright-level' not in e]
        s['edges'].append(['bright-drive','sum'])
        del s['values']['bright-level'];s['presets']={}
        _,b,_,_=project(s,m)
        self.assertIn(('bright-level',parameter_id(s['product_uuid'],'bright-level')),b['retired'])
        self.assertNotEqual(m['state_fingerprint'],b['state_fingerprint'])
        with self.assertRaises(ValueError):project(fixture(),b)
        for bad in (True,float('nan'),float('inf'),99):
            s=fixture();s['values']['warm-drive']=bad
            with self.assertRaises(ValueError):project(s)
        s=fixture();s['presets']={'../escape':{}}
        with self.assertRaises(ValueError):project(s)

    def test_exclusive_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp)/'new'
            m=export(fixture(),dest)
            self.assertEqual(len((dest/'presets'/'factory-default.forgepreset').read_bytes()),m['state_bytes'])
            with self.assertRaises(FileExistsError):export(fixture(),dest)

    @unittest.skipUnless(shutil.which('g++') or shutil.which('clang++'),'No portable C++ compiler')
    def test_compiled_parallel_audio_and_presets(self):
        # Linux CI exercises this actual compiled DSP. Windows still runs all
        # project schema/identity tests; the .so ABI fixture is POSIX-only.
        import os
        if os.name!='posix':self.skipTest('POSIX shared library fixture')
        source,m,_,presets=project(fixture())
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/'graph.cpp';src.write_text(source,encoding='utf-8')
            for compiler in (x for x in ('g++','clang++') if shutil.which(x)):
                lib=Path(tmp)/(compiler+'.so')
                subprocess.run([compiler,'-std=c++17','-O2','-Wall','-Wextra','-Werror','-shared','-fPIC',str(src),'-o',str(lib)],check=True)
                d=c.CDLL(str(lib))
                d.forge_create.argtypes=[c.c_double];d.forge_create.restype=c.c_void_p
                d.forge_destroy.argtypes=[c.c_void_p];d.forge_destroy.restype=None
                d.forge_state_restore.argtypes=[c.c_void_p,c.c_void_p,c.c_size_t];d.forge_state_restore.restype=c.c_int
                d.forge_state_save.argtypes=[c.c_void_p,c.c_void_p,c.c_size_t];d.forge_state_save.restype=c.c_int
                ptr=c.POINTER(c.c_double)
                fn=d.forge_automate64
                fn.argtypes=[c.c_void_p,c.POINTER(ptr),c.POINTER(ptr),c.c_uint,c.c_size_t,c.c_void_p,c.c_uint];fn.restype=c.c_int
                for rate in (44100.,48000.,96000.,192000.):
                    for name,blob in presets.items():
                        with self.subTest(compiler=compiler,rate=rate,preset=name):
                            h=d.forge_create(rate);self.assertTrue(h)
                            try:
                                self.assertEqual(d.forge_state_restore(h,blob,len(blob)),1)
                                buf=c.create_string_buffer(len(blob))
                                self.assertEqual(d.forge_state_save(h,buf,len(buf)),1);self.assertEqual(buf.raw,blob)
                                spec=fixture();v=spec['values'];v.update(spec['presets'].get(name,{}))
                                db=lambda k:10**(v[k]/20)
                                sat=lambda x,k:math.tanh(x*v[k])/math.tanh(v[k])
                                n=257
                                inputs=[(c.c_double*n)(*[.4*math.sin(.11*i+ch) for i in range(n)]) for ch in range(2)]
                                outputs=[(c.c_double*n)() for _ in range(2)]
                                ip=(ptr*2)(*[c.cast(a,ptr) for a in inputs]);op=(ptr*2)(*[c.cast(a,ptr) for a in outputs])
                                self.assertEqual(fn(h,ip,op,2,n,None,0),1)
                                coef=-math.expm1(-2*math.pi*min(v['warm-filter'],rate*.49)/rate)
                                for ch in range(2):
                                    z=0.
                                    for i,x in enumerate(inputs[ch]):
                                        x*=db('input-trim');z+=coef*(x-z)
                                        expected=(x*db('dry-lane')+sat(z,'warm-drive')*db('warm-level')+sat(x,'bright-drive')*db('bright-level'))/3*db('output-trim')
                                        self.assertAlmostEqual(outputs[ch][i],expected,places=12)
                            finally:d.forge_destroy(h)

    def test_legacy_pilot_contract(self):
        source,m=generate('Create a stereo effect: gain -6 dB, lowpass 3.5 kHz, saturation 1.7.','fca5187c-4222-4a45-a9d4-0fb843713b87')
        self.assertEqual(m['state_fingerprint'],'afa5dbe54a79b9f111e2be92a3f9d47c0b6bfe3bab343ac5771a69a2026be0de')
        self.assertEqual(m['processor_fuid'],'FA5B45364FA151B1BC9FA1F3DB72BB40')
        self.assertIn('p_fx0',source)


if __name__=='__main__':unittest.main()
