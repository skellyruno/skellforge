import math,tempfile,unittest
from pathlib import Path
from skellforge.factory_plugin_catalog import CATALOG,session,export
from skellforge.factory_signal_ir import reference
class CatalogContracts(unittest.TestCase):
    def test_distinct_identity_and_controls(self):
        seen=set()
        with tempfile.TemporaryDirectory() as root:
            for key,d in CATALOG.items():
                s=session(key);self.assertNotIn(s.manifest['processor_fuid'],seen)
                seen.add(s.manifest['processor_fuid'])
                self.assertEqual(len(set(s.values)),4)
                export(key,Path(root)/key)
                for rate in (44100,48000,96000,192000):
                    x=[.3*math.sin(2*math.pi*317*i/rate) if i<rate*.025 else 0. for i in range(int(rate*.24))]
                    baseline=reference(s.program,x,d['defaults'],rate=rate)
                    self.assertTrue(all(math.isfinite(v) and abs(v)<=2 for v in baseline))
                    self.assertGreater(max(map(abs,baseline)),.001)
                    for j in range(4):
                        values=list(d['defaults']);values[j]=.9
                        out=reference(s.program,x,values,rate=rate)
                        self.assertGreater(max(abs(a-b) for a,b in zip(out,baseline)),1e-6,(key,rate,j))
