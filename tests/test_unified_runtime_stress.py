"""Generate and link the real Unified product engine with an allocation guard."""
import shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from skellforge.factory_unified_product import Product,emit
from skellforge.factory_qualify import run_hidden

class UnifiedRuntimeStress(unittest.TestCase):
    def test_independent_instances_and_callback_allocations(self):
        source=Path(__file__).with_name('unified_runtime_stress.cpp')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);emit(root/'native');p=Product.from_description('spectral: reduce muddiness; signal: soft clip with drive 2');(root/'product.bin').write_bytes(p.capsule())
            cpp=root/'native'/'unified.cpp';exe=root/('stress.exe' if sys.platform=='win32' else 'stress')
            if sys.platform=='win32':
                if not shutil.which('cl'):self.skipTest('MSVC developer environment unavailable')
                cmd=['cl','/nologo','/std:c++17','/EHsc','/O2','/fp:strict',str(cpp),str(source),'/Fe:'+str(exe)]
            else:
                if not shutil.which('g++'):self.skipTest('GCC unavailable')
                cmd=['g++','-std=c++17','-O2','-fno-fast-math','-ffp-contract=off','-pthread',str(cpp),str(source),'-o',str(exe)]
            result=run_hidden(cmd,cwd=root,capture_output=True,text=True,timeout=120)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            result=run_hidden([str(exe),str(root/'product.bin')],cwd=root,capture_output=True,text=True,timeout=120)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr);self.assertIn('32768 instrumented callbacks',result.stdout);print(result.stdout.strip(),flush=True)
