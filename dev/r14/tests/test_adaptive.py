import unittest,random,math
from fractions import Fraction as F
from skellforge import adaptive_discovery as a,adaptive_cost as cost

class AdaptiveTests(unittest.TestCase):
    def test_grouping_and_mapping(self):
        c=a.contract([.5,.75,.5,.5],[.125,.25,.25,.125]);d=a.discover(c);s=d['selected']['certificate'];self.assertEqual(s['state_count'],2);self.assertEqual(s['multiplications'],4);self.assertTrue(s['exact_transfer']);self.assertEqual(s['state_mapping'],[[0,0],[1,1],[2,0],[3,0]])
    def test_independent_fraction_oracle(self):
        rng=random.Random(817)
        for _ in range(8):
            p=[rng.choice([-.75,-.25,.25,.5,.875]) for _ in range(7)];g=[rng.uniform(-.5,.5) for _ in p];c=a.contract(p,g);row=a.discover(c)['selected'];plan=row['plan'];cert=row['certificate'];ref=[F(0)]*len(p);s=[0.]*len(plan['groups'])
            for x in [1.,-1.,0.]+[rng.uniform(-1,1) for _ in range(72)]:
                ref=[F.from_float(k)*z+F.from_float(x) for k,z in zip(p,ref)];y=sum(F.from_float(k)*z for k,z in zip(g,ref));terms=[]
                for i,group in enumerate(plan['groups']):s[i]=s[i]*group['pole']+x;terms.extend(s[i]*w for w in group['weights']);self.assertLessEqual(abs(s[i]),cert['state_bounds'][i])
                self.assertLessEqual(abs(F.from_float(sum(terms))-y),F.from_float(cert['absolute_error_bound']))
    def test_reject_unstable_and_near_boundary(self):
        for pole in (1.,-1.,math.nan):
            with self.assertRaises(ValueError):a.contract([pole],[1.])
        with self.assertRaises(ValueError):a.discover(a.contract([math.nextafter(1.,0.)],[1.]))
    def test_tamper(self):
        c=a.contract([.5,.5],[.25,.25]);r=a.discover(c)['selected'];r['plan']['groups'][0]['indices']=[0,0]
        with self.assertRaises(ValueError):a.certify(c,r['plan'])
    def test_budget_rejection(self):
        with self.assertRaises(ValueError):a.discover(a.contract([.5],[.1],budget=0.))
    def test_unmerged_weights_reject(self):
        c=a.contract([.5,.5],[.25,.25]);r=a.discover(c)['candidates'][1];r['plan']['groups'][0]['weights']=[.25,.1]
        with self.assertRaises(ValueError):a.certify(c,r['plan'])
    def test_profile_hardware_guard(self):
        cert=a.discover(a.contract([.5,.5],[.25,.25]))['selected']['certificate'];rows=[{'certificate':cert,'block':n,'median_ns':100+2*n} for n in range(8,128,8)];p=cost.fit(rows,'machine');self.assertGreater(cost.predict(p,'machine',cert,32),0.)
        with self.assertRaises(ValueError):cost.predict(p,'wrong',cert,32)

    def test_strategy_training_only(self):
        rows=[]
        for n in (3,4,5):
            d=a.discover(a.contract([.5]*n,[.125]*n));
            for r in d['candidates']:
                for block in (32,64):
                    c=r['certificate'];rows.append({'certificate':c,'block':block,'median_ns':50+block*c['multiplications']})
        s=cost.strategy_search(rows,'machine');self.assertEqual(s['calibration_topologies'],3);self.assertEqual(len(s['candidate_evidence']),4);self.assertIn(s['profile']['selected_strategy'],('full','arithmetic','state','multiply'))
