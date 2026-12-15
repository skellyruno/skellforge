import unittest,random,math,tempfile,json,copy
from fractions import Fraction as F
from pathlib import Path
from skellforge import biquad_discovery as b, nonlinear_approx as n, hardware_profiles as hp, adaptive_discovery as iir

class BiquadTests(unittest.TestCase):
    def test_complex_poles(self):
        c=b.contract([[.25,.125,.25,-.5,.5]])
        self.assertGreater(b.discover(c)['selected']['certificate']['sections'][0]['power_steps'],1)
    def test_cancellation_and_gain_fusion(self):
        c=b.contract([[.5,-.375,.125,-.75,.25],[2.,0.,0.,0.,0.]])
        d=b.discover(c);r=d['selected'];self.assertEqual(r['plan']['sections'],[]);self.assertEqual(r['certificate']['state_count'],0);self.assertTrue(r['certificate']['accepted'])
    def test_partial_factor(self):
        # (1-.5z)(.5+.25z) / ((1-.5z)(1-.25z))
        c=b.contract([[.5,0.,-.125,-.75,.125]])
        self.assertEqual(b.discover(c)['selected']['plan']['sections'],[[.5,.25,0.,-.25,0.]])
    def test_fraction_oracle(self):
        rng=random.Random(9812)
        for rows in ([[.25,.125,.25,-.5,.5]],[[.5,0.,-.125,-.75,.125],[.25,.25,0.,-.5,.125]],[[1.,-.75,.25,-.75,.25]]):
            c=b.contract(rows);d=b.discover(c);ref=[[F(0),F(0)] for _ in rows]
            for cand in d['candidates']:
                exact=[[F(0),F(0)] for _ in rows];actual=[[0.,0.] for _ in cand['plan']['sections']]
                for x in [1.,0.,0.,-1.]+[rng.uniform(-1,1) for _ in range(64)]:
                    u=F.from_float(x);v=x
                    for j,(b0,b1,b2,a,z) in enumerate(rows):
                        l,r=exact[j];w=u-F(a)*l-F(z)*r;u=F(b0)*w+F(b1)*l+F(b2)*r;exact[j]=[w,l]
                    for j,(b0,b1,b2,a,z) in enumerate(cand['plan']['sections']):
                        l,r=actual[j];w=v-a*l-z*r;v=b0*w+b1*l+b2*r;actual[j]=[w,l]
                    self.assertLessEqual(abs(F(v)-u),F(cand['certificate']['absolute_error_bound']))
    def test_reject_invalid_or_tampered(self):
        for a,z in ((0,1),(2,0),(-2,0),(0,math.nan)):
            with self.assertRaises(ValueError):b.contract([[1.,0.,0.,a,z]])
        c=b.contract([[.5,.25,0.,-.5,.125]])
        p=copy.deepcopy(b.discover(c)['selected']['plan']);p['sections'][0][0]=.8
        with self.assertRaises(ValueError):b.certify(c,p)
        with self.assertRaises(ValueError):b.discover(b.contract(c['sections'],budget=0.))

class NonlinearTests(unittest.TestCase):
    def test_budget_and_knot_values(self):
        c=n.contract(2,1e-3);r=n.discover(c)['selected'];p=r['plan'];k=p['steps_per_unit'];self.assertEqual(k,16)
        for i,y in enumerate(p['table']):self.assertAlmostEqual(y,math.tanh(i/k),places=15)
        rng=random.Random(237)
        for _ in range(2000):
            x=rng.uniform(0,2);z=x*k;i=int(z);t=z-i;y=(1-t)*p['table'][i]+t*p['table'][i+1];self.assertLessEqual(abs(y-math.tanh(x)),r['certificate']['absolute_error_bound'])
    def test_tamper(self):
        c=n.contract(1,1e-3);r=n.discover(c)['selected'];p=copy.deepcopy(r['plan']);p['table'][3]=.9;self.assertFalse(n.certify(c,p)['accepted'])
        with self.assertRaises(ValueError):n.native(c,p,r['certificate'])
    def test_abstain(self):
        with self.assertRaises(ValueError):n.discover(n.contract(1,1e-9))

class ProfileTests(unittest.TestCase):
    def setUp(self):self.key='a'*64;self.profile={'schema':'skell.adaptive.cost/1','machine_key':self.key,'coefficients':[1.,2.,3.,4.,5.],'calibration_rows':12}
    def test_atomic_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p=hp.save(d,self.profile,'b'*64);self.assertEqual(hp.load(p,self.key),self.profile);self.assertEqual(hp.save(d,self.profile,'b'*64),p)
            with self.assertRaises(ValueError):hp.load(p,'c'*64)
            raw=json.loads(p.read_text());raw['profile']['coefficients'][0]=9.;p.write_text(json.dumps(raw))
            with self.assertRaises(ValueError):hp.load(p,self.key)
            with self.assertRaises(ValueError):hp.save(d,self.profile,'b'*64)
    def test_rejected_candidates_not_shortlisted(self):
        d=iir.discover(iir.contract([.5]*4,[.125]*4));d['candidates'][0]['certificate']['accepted']=False
        result=hp.shortlist(self.profile,self.key,d['candidates'],64);self.assertTrue(result['requires_measurement']);self.assertNotIn('direct',result['shortlist'])
    def test_measurement_gate_retains_baseline(self):
        a=[{'block':64,'median_ns':100.,'p99_ns':130.,'max_ns':150.}]
        good=[{'block':64,'median_ns':90.,'p99_ns':120.,'max_ns':140.}]
        slow=[{'block':64,'median_ns':80.,'p99_ns':140.,'max_ns':150.}]
        self.assertTrue(hp.measured_gate(a,good,numerically_accepted=True)['eligible_for_further_qualification'])
        self.assertTrue(hp.measured_gate(a,slow,numerically_accepted=True)['retained_baseline'])
        self.assertTrue(hp.measured_gate(a,good,numerically_accepted=False)['retained_baseline'])
        with self.assertRaises(ValueError):hp.measured_gate(a,[dict(good[0],block=32)],numerically_accepted=True)
