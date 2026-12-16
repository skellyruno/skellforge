import unittest, tempfile, zipfile, random
from pathlib import Path
from skellforge.semantic_ir import lower_function,compare,evaluate,analyze
from skellforge.studio_zip_import import inspect_zip
class Semantic(unittest.TestCase):
    def test_ordered_tree_alpha_equivalence(self):
        a=lower_function('double x,double gain','const double y=x*gain; return y+0.0;')
        b=lower_function('double a,double b','const double z=a*b; return z+0.0;')
        self.assertTrue(compare(a,b)['same_ordered_ir'])
        self.assertFalse(compare(a,lower_function('double a,double b','const double z=b*a; return z+0.0;'))['same_ordered_ir'])
    def test_no_reassociation(self):
        a=lower_function('double a,double b,double c','return (a+b)+c;');b=lower_function('double a,double b,double c','return a+(b+c);')
        self.assertFalse(compare(a,b)['same_ordered_ir']);self.assertNotEqual(evaluate(a,[1e16,-1e16,1.]),evaluate(b,[1e16,-1e16,1.]))
    def test_independent_formula(self):
        a=lower_function('double x,double g','const double y=x*g;return (y-0.125)/2.0;');r=random.Random(71)
        for _ in range(1000):
            x,g=r.uniform(-1,1),r.uniform(-4,4);self.assertEqual(evaluate(a,[x,g]),(x*g-.125)/2.)
    def test_abstain(self):
        for expr in ['x*2','x**2.0','x//2.0','x+missing','x + 1_0.0','sin(x)','x++','x + 1e999','x<0.0']:
            with self.subTest(expr=expr):
                with self.assertRaises((ValueError,SyntaxError)):lower_function('double x','return '+expr+';')
        for body in ['x=0.0;return x;','return x;return x;','const double y=x;return y+state;']:
            with self.assertRaises(ValueError):lower_function('double x',body)
    def test_divide_by_zero(self):
        a=lower_function('double x','return 1.0/x;');self.assertRaises(ZeroDivisionError,evaluate,a,[0.])
    def test_source_index(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'x.zip'
            with zipfile.ZipFile(path,'w') as z:z.writestr('Source/DSP.cpp','// double fake(double x) { return x; }\ndouble real(double x) { return x * 2.0; }\ndouble unsupported(double x) { return sin(x); }')
            p=inspect_zip(path);r=analyze(p);self.assertEqual([f['name'] for f in r['functions']],['real']);self.assertEqual([f['name'] for f in r['unsupported']],['unsupported']);self.assertEqual(r,analyze(p))
            with zipfile.ZipFile(path,'a') as z:z.writestr('extra.h','')
            self.assertRaises(ValueError,analyze,p)
