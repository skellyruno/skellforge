import unittest,random,ctypes,subprocess,tempfile,math
from pathlib import Path
from fractions import Fraction as F
from skellforge import polynomial_discovery as p
class Polynomial(unittest.TestCase):
    def test_factoring(self):
        c=p.contract([0,.75,0,-.25,0,.0625,0,-.015625]);d=p.discover(c);self.assertEqual(d['selected']['plan']['name'],'odd-factor');self.assertLess(d['selected']['certificate']['multiplications'],d['candidates'][0]['certificate']['multiplications'])
    def test_even(self):self.assertEqual(p.discover(p.contract([.25,0,.125,0,.5,0,.0625]))['selected']['plan']['name'],'even-factor')
    def test_mismatch(self):
        c=p.contract([0,.5,0,.25]);r=p.discover(c)['selected'];next(n for n in r['plan']['nodes'] if n['op']=='const')['value']=.125
        with self.assertRaises(ValueError):p.certify(c,r['plan'])
    def test_native_fraction(self):
        c=p.contract([0,.75,0,-.25,0,.0625,0,-.015625]);d=p.discover(c);rng=random.Random(2027);xs=[-1.,1.,0.,-0.,math.nextafter(0.,1.)]+[rng.uniform(-1,1) for _ in range(1024)];ptr=ctypes.POINTER(ctypes.c_double);n=len(xs);x=(ctypes.c_double*n)(*xs);y=(ctypes.c_double*n)()
        with tempfile.TemporaryDirectory() as t:
            src=Path(t)/'wave.cpp';so=Path(t)/'wave.so';src.write_text(''.join(p.native(c,r['plan'],r['certificate'],f'wave{i}') for i,r in enumerate(d['candidates'])));subprocess.run(['g++','-O3','-fno-fast-math','-ffp-contract=off','-shared','-fPIC',str(src),'-o',str(so)],check=True);lib=ctypes.CDLL(str(so))
            for i,r in enumerate(d['candidates']):
                fn=getattr(lib,f'wave{i}');fn.argtypes=[ptr,ptr,ctypes.c_size_t];fn.restype=None;fn(x,y,n);bound=F.from_float(r['certificate']['absolute_error_bound']);self.assertTrue(all(abs(F.from_float(v)-sum(F.from_float(co)*F.from_float(z)**j for j,co in enumerate(c['coefficients'])))<=bound for z,v in zip(xs,y)))
    def test_abstain(self):
        with self.assertRaises(ValueError):p.discover(p.contract([0,.25,0,.125],budget=0.))
