import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
import wave
import zipfile
from skellforge.studio_workbench import Session,audition,VOCAL_PRODUCT

class Contracts(unittest.TestCase):
    def test_source_and_preset(self):
        s=Session('Build a vocal suite',VOCAL_PRODUCT)
        self.assertEqual(len(s.values),21)
        p=next(iter(s.values));s.set(p,.25)
        self.assertEqual(len(s.preset()),200)
        with self.assertRaises(ValueError):s.set(p,float('nan'))
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp)/'source.zip';s.export(dest)
            with zipfile.ZipFile(dest) as z:
                self.assertIsNone(z.testzip());self.assertEqual(z.read('studio.forgepreset'),s.preset())
                self.assertEqual(json.loads(z.read('project.json'))['product_uuid'],VOCAL_PRODUCT)
            restored=Session.open(dest)
            self.assertEqual(restored.spec,s.spec);self.assertEqual(restored.preset(),s.preset());self.assertIsNone(restored.report)
            with self.assertRaises(FileExistsError):s.export(dest)
            with self.assertRaises(ValueError):s.export_native(dest,Path(tmp)/'fake.zip')

@unittest.skipUnless(os.environ.get('FORGE_STUDIO_TEST') and (shutil.which('cmake') if sys.platform=='win32' else shutil.which('g++')),'Dedicated compiled Studio qualification')
class Compiled(unittest.TestCase):
    def test_actual_audition(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);s=Session('Build a plugin with EQ (gain 6 dB), compressor and saturation')
            report=s.build(root/'build');self.assertIn(report['selected'],('serial','fused'))
            r=audition(s,root/'ab');self.assertGreater(r['difference_rms'],.001)
            for name in ('dry','wet'):
                with wave.open(str(root/'ab'/f'{name}.wav'),'rb') as w:self.assertEqual(w.getnframes(),96000)
            self.assertFalse(r['listening_verified'])
            changed=dict(s.values);changed[next(iter(changed))]=.95
            r2=audition(s,root/'ab2',root/'ab'/'dry.wav',values=changed)
            self.assertEqual(r2['source'],'local WAV');self.assertNotEqual((root/'ab'/'wet.wav').read_bytes(),(root/'ab2'/'wet.wav').read_bytes())
            s.export(root/'dev.zip')
            with zipfile.ZipFile(root/'dev.zip') as z:
                self.assertIn('qualified/'+report['binary_name'],z.namelist());self.assertNotIn('wet.wav',z.namelist())
            (root/'build'/report['binary_name']).write_bytes(b'changed')
            with self.assertRaises(ValueError):audition(s,root/'invalid')
            print('PASS actual Studio compiled DSP A/B, safe export and binary tamper rejection',flush=True)
