import ctypes as C, math, random, shutil, subprocess, tempfile, unittest, copy
from pathlib import Path
from skellforge import domain_runtime as dr, behavioral_ir as bi, shared_contract as sc
from test_behavior import graph, P

class DomainRuntime(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
    cls.doc=sc.read('examples/shared/contract.json');cls.g=graph(cls.doc)
    cls.auto=dr.infer(cls.g,cls.doc,P,[-1.,1.]);cls.dom=cls.auto['certificate']['domain'];cls.out,cls.cert=bi.optimize(cls.g,cls.doc,P,cls.dom)
 def test_inference(self):
    self.assertTrue(bi.verify_bounds(self.g,self.doc,P,self.auto['certificate']));self.assertLessEqual(self.auto['attempts'],32)
    with self.assertRaises(ValueError):dr.infer(self.g,self.doc,P,[-1.,1.],steps=1)
 def test_unstable(self):
    g=copy.deepcopy(self.g);g['updates']['a']='sum';g['nodes'][-1]={'id':'dead','op':'add','args':['a','v1']};g['updates']['a']='dead'
    with self.assertRaises(ValueError):dr.infer(g,self.doc,P,[-1,1],steps=8)
 def test_checked_native(self):
    src,meta=dr.checked_source(self.g,self.out,self.cert,self.doc,P,max_frames=128)
    self.assertEqual(meta['parameter_order'],['attack','gain']);self.assertFalse(meta['production_native_abi'])
    src+='\nextern "C" void bad_round(){std::fesetround(FE_DOWNWARD);} extern "C" void reset_round(){std::fesetround(FE_TONEAREST);}\n'
    for compiler in ('g++','clang++'):
      with self.subTest(compiler=compiler), tempfile.TemporaryDirectory() as d:
        self.assertIsNotNone(shutil.which(compiler));p=Path(d);(p/'kernel.cpp').write_text(src);subprocess.run([compiler,'-std=c++17','-O3','-fPIC','-shared','-Wall','-Wextra','-Werror','-fno-fast-math','-ffp-contract=off',str(p/'kernel.cpp'),'-o',str(p/'k.so')],check=True,capture_output=True)
        lib=C.CDLL(str(p/'k.so'));D=C.POINTER(C.c_double);fn=lib.skell_checked_block;fn.argtypes=[D,D,D,D,C.c_size_t];fn.restype=C.c_bool
        rng=random.Random(1337);n=128;xx=[rng.uniform(-1,1) for _ in range(n)];a=(C.c_double*n)(*xx);y=(C.c_double*n)(*([99.]*n));params=(C.c_double*(2*n))(*(v for _ in xx for v in (2.,45.)));s=(C.c_double*2)(0,0)
        def refused():
          before=(bytes(s),bytes(y));self.assertFalse(fn(a,params,s,y,n));self.assertEqual(before,(bytes(s),bytes(y)))
        a[-1]=2.;refused();a[-1]=xx[-1];params[-1]=float('nan');refused();params[-1]=45.;s[0]=1e8;refused();s[0]=0
        lib.bad_round()
        try:refused()
        finally:lib.reset_round()
        self.assertFalse(fn(a,params,s,y,129));self.assertFalse(fn(a,params,s,C.cast(C.byref(a,8),D),n-1));self.assertTrue(fn(None,None,None,None,0))
        self.assertTrue(fn(a,params,s,y,n));z=0.;b=0.
        for x,actual in zip(xx,y):
          old=z;z=((x*45.)+(x*45.))*.5+old*.25;b=old*.5+b*.25;self.assertEqual(actual,z)
        self.assertEqual(list(s),[z,b]);s2=(C.c_double*2)(0,0);self.assertTrue(fn(a,params,s2,a,n));self.assertEqual(bytes(a),bytes(y));self.assertEqual(bytes(s),bytes(s2))
