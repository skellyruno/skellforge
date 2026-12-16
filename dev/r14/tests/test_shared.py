import unittest,copy,tempfile,subprocess,shutil,ctypes,random,struct
from pathlib import Path
from skellforge import shared_contract as sc
P=Path('examples/asset_demo.zip')
class Shared(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.doc=sc.build(P)
    def test_determinism(self):
        self.assertEqual(self.doc,sc.build(P));self.assertIsNone(self.doc['execution']);self.assertEqual(len(self.doc['core']['parameters']),12)
    def test_preview_isolated(self):
        d=sc.edit_preview(self.doc,P,{'gain':60});self.assertEqual(d['core'],self.doc['core']);self.assertEqual(self.doc['preview_values'],{});_,r=sc.render(d,P);self.assertEqual(r['contract_sha256'],sc.sha(d));self.assertEqual(next(p['value'] for p in r['controls'] if p['id']=='gain'),60)
    def test_reject_edits(self):
        for v in ({'unknown':1},{'gain':61},{'power':.5},{'gain':float('nan')}):
            with self.assertRaises(ValueError):sc.edit_preview(self.doc,P,v)
    def test_tamper(self):
        d=copy.deepcopy(self.doc);d['core']['parameters'][0]['id']='bad';d['core_sha256']=sc.sha(d['core'])
        with self.assertRaises(ValueError):sc.validate(d,P)
    def test_explicit_binding(self):
        f=self.doc['core']['semantic']['functions'][0]['id']
        with self.assertRaises(ValueError):sc.bind(self.doc,P,f,[{'kind':'sample'},{'kind':'parameter','id':'missing'}])
        with self.assertRaises(ValueError):sc.native_source(self.doc,P)
        d=sc.bind(self.doc,P,f,[{'kind':'sample'},{'kind':'parameter','id':'gain'}]);self.assertEqual(sc.reference(d,P,.5),22.5)
        self.assertIn('not_skelllang_source',sc.description(d,P))
    def test_native_codegen(self):
        f=self.doc['core']['semantic']['functions'][0]['id'];d=sc.bind(self.doc,P,f,[{'kind':'sample'},{'kind':'parameter','id':'gain'}]);src,meta=sc.native_source(d,P);self.assertEqual(meta['parameter_order'],['gain']);rng=random.Random(622);samples=[(rng.uniform(-2,2),rng.uniform(40,60)) for _ in range(2000)]
        with tempfile.TemporaryDirectory() as tmp:
            cpp=Path(tmp)/'kernel.cpp';cpp.write_text(src)
            for compiler in ('g++','clang++'):
                if not shutil.which(compiler):self.fail('Missing required test compiler: '+compiler)
                lib=Path(tmp)/(compiler+'.so');subprocess.run([compiler,'-std=c++17','-O2','-fno-fast-math','-ffp-contract=off','-Wall','-Wextra','-Werror','-shared','-fPIC',str(cpp),'-o',str(lib)],check=True)
                kernel=ctypes.CDLL(str(lib)).skell_sample;kernel.argtypes=[ctypes.c_double,ctypes.POINTER(ctypes.c_double)];kernel.restype=ctypes.c_double
                for x,g in samples:self.assertEqual(struct.pack('d',kernel(x,(ctypes.c_double*1)(g))),struct.pack('d',x*g+0.0))
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'contract.json';sc.write(p,self.doc);self.assertEqual(sc.validate(sc.read(p),P),self.doc)
            with self.assertRaises(FileExistsError):sc.write(p,self.doc)
