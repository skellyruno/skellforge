import unittest,random,math,copy
from decimal import Decimal,localcontext
from skellforge import rational_discovery as r
class RationalTests(unittest.TestCase):
 def test_independent_decimal(self):
  rng=random.Random(128)
  with localcontext() as ctx:
   ctx.prec=70
   for f in ('tanh','exp-negative'):
    for d in (1,4,8):
     c=r.contract(f,d,1e-7);a=r.discover(c)['selected'];p=a['plan'];bound=Decimal(a['certificate']['absolute_error_bound'])
     for x in [0.,float(d),math.nextafter(0.,1.)]+[rng.uniform(0,d) for _ in range(80)]:
      t=x*(2. if f=='tanh' else 1.)/2**p['reductions'];v=p['coefficients'][-1]
      for q in p['coefficients'][-2::-1]:v=v*t+q
      y=(v-1)/(v+1) if f=='tanh' else 1/v
      for _ in range(p['reductions']):y=2*y/(1+y*y) if f=='tanh' else y*y
      u=Decimal(x);e=(2*u).exp();ref=(e-1)/(e+1) if f=='tanh' else (-u).exp()
      self.assertLessEqual(abs(Decimal(y)-ref),bound)
 def test_tamper(self):
  c=r.contract();s=r.discover(c)['selected'];p=copy.deepcopy(s['plan']);p['coefficients'][0]=.99
  with self.assertRaises(ValueError):r.certify(c,p)
  a=copy.deepcopy(s['certificate']);a['accepted']=False
  with self.assertRaises(ValueError):r.native(c,s['plan'],a)
 def test_abstain(self):
  with self.assertRaises(ValueError):r.discover(r.contract('tanh',8,1e-18))
 def test_contract(self):
  with self.assertRaises(ValueError):r.contract('unknown',4)
  with self.assertRaises(ValueError):r.contract('tanh',3)
