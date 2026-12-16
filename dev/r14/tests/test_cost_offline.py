import sys, unittest, math
from unittest.mock import patch
from skellforge import adaptive_cost as cost
class OfflineCost(unittest.TestCase):
 def test_without_numpy(self):
    rows=[{'certificate':{'multiplications':n,'additions':n*2,'state_count':n//2,'contract_sha256':str(n)},'block':b,'median_ns':20+b*(n+2)} for n in (2,4,6,8) for b in (16,64,256)]
    with patch.dict(sys.modules,{'numpy':None}):
      fit=cost.fit(rows,'machine');self.assertTrue(all(math.isfinite(v) and v>=0 for v in fit['coefficients']));self.assertLess(fit['training_relative_error_median'],.1)
      search=cost.strategy_search(rows,'machine');self.assertEqual(search['calibration_topologies'],4);self.assertEqual(len(search['candidate_evidence']),4)
