import unittest
from skellforge.studio_workbench import Session,VOCAL_PRODUCT
from skellforge.studio_native import compatible,pe64
from pathlib import Path
import tempfile
class NativeContracts(unittest.TestCase):
    def test_bounds(self):
        self.assertTrue(compatible(Session('Build a plugin with EQ, compressor and saturation')))
        self.assertFalse(compatible(Session('Build a vocal suite',VOCAL_PRODUCT)))
        self.assertFalse(compatible(Session('Build a plugin: '+ '; '.join(['EQ']*7))))
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'bad.vst3';p.write_bytes(b'bad')
            self.assertFalse(pe64(p))
