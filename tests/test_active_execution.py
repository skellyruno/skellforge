import unittest
from skellforge.factory_active_execution import _committee,_estimate
class ActiveContracts(unittest.TestCase):
    def test_group_uncertainty(self):
        rows=[]
        for g in range(4):
            for i in range(5):
                rows.append({'group':str(g),'features':[1.,float(i+1),float(3*i+2),0.,float(i),1.,0.,1.],
                             'cost':20.+5*i+g})
        committee=_committee(rows)
        near=_estimate(rows[0]['features'],committee)
        far=_estimate([1.,100.,300.,0.,100.,1.,0.,1.],committee)
        self.assertLess(near['lower'],near['prediction'])
        self.assertGreater(near['upper'],near['prediction'])
        self.assertGreater(far['feature_extrapolation'],near['feature_extrapolation'])
        with self.assertRaises(ValueError):_committee(rows[:5])
