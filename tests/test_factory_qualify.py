import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
from skellforge.factory_qualify import qualify,build_one

PRODUCT='3a54ce13-c271-42ca-b50e-5b9a623309c3'
PROMPT='Build a plugin with EQ (gain 2 dB), compressor and saturation'
@unittest.skipUnless(os.environ.get('FORGE_LOCAL_BUILD_TEST') and (shutil.which('cmake') if sys.platform=='win32' else shutil.which('g++')),'Dedicated Linux qualification')
class Compiled(unittest.TestCase):
    def test_real_build_and_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'plugin'
            report=qualify(PROMPT,PRODUCT,out)
            self.assertIn(report['selected'],('serial','fused'))
            self.assertFalse(report['vst3_export_verified'])
            self.assertEqual(len(report['candidates']['serial']['fixture_sha256']),16)
            self.assertEqual(hashlib.sha256((out/report['binary_name']).read_bytes()).hexdigest(),report['candidates'][report['selected']]['binary_sha256'])
            self.assertEqual(json.loads((out/'project.json').read_text())['product_uuid'],PRODUCT)
            with self.assertRaises(FileExistsError):qualify(PROMPT,PRODUCT,out)
            with self.assertRaises(ValueError):qualify('Build a vocal suite',PRODUCT,Path(tmp)/'unsupported')
            def broken(root,files,manifest,compiler):
                if root.name=='fused':raise RuntimeError('Injected candidate compile failure')
                return build_one(root,files,manifest,compiler)
            with patch('skellforge.factory_qualify.build_one',side_effect=broken):
                fallback=qualify(PROMPT,PRODUCT,Path(tmp)/'fallback')
            self.assertEqual(fallback['selected'],'serial')
            self.assertEqual(fallback['candidates']['fused']['status'],'failed')
            print('PASS: actual compiled local build, 16 fixture hashes, existing project protection and compile-failure fallback',flush=True)
