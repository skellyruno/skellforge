import unittest,copy,random,math,ctypes,tempfile,subprocess,shutil
from pathlib import Path
from fractions import Fraction
from skellforge import filter_discovery as f
class Discovery(unittest.TestCase):
    def test_symmetry(self):
        c=f.contract([.25,.5,.25]); r=f.discover(c)['selected']; self.assertEqual(r['certificate']['multiplications'],2); self.assertTrue(r['certificate']['exact_transfer']);f.verify(c,r['plan'],r['certificate'])
    def test_sparse_and_zero(self):
        for taps,expected in [([0.,.5,0.],1),([0.,0.],0)]:
            r=f.discover(f.contract(taps))['selected'];self.assertEqual(r['certificate']['multiplications'],expected)
    def test_approximation_budget(self):
        c=f.contract([.1,.10000001],1.,1e-6);r=f.discover(c)['selected'];self.assertEqual(r['certificate']['multiplications'],1);self.assertFalse(r['certificate']['exact_transfer']);self.assertTrue(r['certificate']['accepted']);self.assertEqual(f.discover(f.contract([.1,.10000001],1.,1e-10))['selected']['certificate']['multiplications'],2)
    def test_tamper(self):
        c=f.contract([.25,.5,.25]);r=f.discover(c)['selected'];p=copy.deepcopy(r['plan']);p['groups'][0]['lags'].append(1)
        with self.assertRaises(ValueError):f.verify(c,p,r['certificate'])
        p=copy.deepcopy(r['plan']);p['groups'][0]['coefficient']+=.01
        with self.assertRaises(ValueError):f.verify(c,p,r['certificate'])
    def test_abstain(self):
        for args in [([1.],1.,0.),([float('nan')],1.,1.),([1.],-1.,1.)]:
            with self.assertRaises(ValueError):f.discover(f.contract(*args))
    def test_fraction_oracle(self):
        rng=random.Random(819); c=f.contract([.10000001,.1,0.,-.125,.10000001],1.,1e-6)
        for row in f.discover(c)['candidates']:
            p,cert=row['plan'],row['certificate'];
            if not cert['accepted']:continue
            for i in range(256):
                x=[rng.uniform(-1,1) for _ in c['taps']];x[0]=[1.,-1.,0.,math.nextafter(0.,1.)][i%4]; ref=sum(Fraction(v)*Fraction(w) for v,w in zip(x,c['taps'])); terms=[]
                for g in p['groups']:
                    vals=[x[k] for k in g['lags']];s=vals[0]
                    for v in vals[1:]:s+=v
                    terms.append(s*g['coefficient'])
                y=terms[0] if terms else 0.
                for v in terms[1:]:y+=v
                self.assertLessEqual(abs(Fraction(y)-ref),Fraction(cert['exact_bound_rational']))
    def test_contraction(self):
        r=f.linear_contraction([[.5,.25],[.125,.5]],[.1,.1],[1,1]);self.assertTrue(r['strict_contraction']);self.assertTrue(r['invariant']);self.assertEqual(r['weighted_contraction'],'3/4');self.assertFalse(f.linear_contraction([[1.1]],[0],[1])['strict_contraction'])
    @unittest.skipUnless(shutil.which('g++'),'GCC required')
    def test_native_partition(self):
        c=f.contract([.25,.5,.25]);r=f.discover(c)['selected'];src=f.native(c,r['plan'],r['certificate']);
        with tempfile.TemporaryDirectory() as t:
            a=Path(t)/'a.cpp';a.write_text(src);b=Path(t)/'a.so';subprocess.run(['g++','-O3','-ffp-contract=off','-fno-fast-math','-shared','-fPIC',str(a),'-o',str(b)],check=True);lib=ctypes.CDLL(str(b)); fn=lib.fir;ptr=ctypes.POINTER(ctypes.c_double);fn.argtypes=[ptr,ptr,ctypes.c_size_t];fn.restype=None;x=(ctypes.c_double*7)(1,-1,0,.5,-.5,1,0);y=(ctypes.c_double*5)();z=(ctypes.c_double*5)();fn(x,y,5)
            for k,size in [(0,2),(2,3)]:fn(ctypes.cast(ctypes.byref(x,8*k),ptr),ctypes.cast(ctypes.byref(z,8*k),ptr),size)
            self.assertEqual(list(y),list(z));self.assertEqual(list(y),[-.25,-.125,.125,.125,.375])
    def test_shift_state_and_rune(self):
        c=f.contract([.25,.5,.25]);r=f.discover(c)['selected'];s=f.shift_state(c,r['plan'],r['certificate']);self.assertEqual(s['output_direct'],.25);self.assertEqual(s['output_state_coefficients'],[.5,.25]);self.assertEqual(s['state_size'],2);self.assertIn('skell recipe fir with x0 as number',f.rune_source(c,r['plan'],r['certificate']))
    @unittest.skipUnless(shutil.which('g++'),'GCC required')
    def test_native_state_wrapper(self):
        c=f.contract([.25,.5,.25]);r=f.discover(c)['selected'];src=f.native(c,r['plan'],r['certificate'])+f.native_state_wrapper(c,r['plan'],r['certificate'],max_block=3)
        with tempfile.TemporaryDirectory() as t:
            a=Path(t)/'a.cpp';a.write_text(src);b=Path(t)/'a.so';subprocess.run(['g++','-O3','-Wall','-Wextra','-Werror','-ffp-contract=off','-fno-fast-math','-shared','-fPIC',str(a),'-o',str(b)],check=True);lib=ctypes.CDLL(str(b));fn=lib.fir_process;ptr=ctypes.POINTER(ctypes.c_double);fn.argtypes=[ptr,ptr,ptr,ptr,ctypes.c_size_t];fn.restype=ctypes.c_bool
            h=(ctypes.c_double*2)(0,0);scratch=(ctypes.c_double*5)();x=(ctypes.c_double*3)(1,.5,-1);self.assertTrue(fn(h,scratch,x,x,3));self.assertEqual(list(x),[.25,.625,.25]);self.assertEqual(list(h),[.5,-1]);self.assertFalse(fn(h,scratch,x,x,4));self.assertEqual(list(h),[.5,-1]);self.assertTrue(fn(h,scratch,None,None,0));x=(ctypes.c_double*1)(.25);self.assertTrue(fn(h,scratch,x,x,1));self.assertEqual(x[0],-.3125);self.assertEqual(list(h),[-1,.25])
