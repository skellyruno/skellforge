import unittest
from skellforge.factory_capability_synthesis import Recurrence
from skellforge.factory_experiment_intelligence import preflight
class ExperimentContracts(unittest.TestCase):
    def test_capability_diagnosis(self):
        blocked=preflight([Recurrence((.1,),()).descriptor() for _ in range(2)])
        self.assertTrue(blocked['blocked'])
        self.assertGreater(blocked['rejection_counts']['exact-coefficient-representation'],0)
        possible=preflight([Recurrence((.25,),(.125,)).descriptor() for _ in range(4)])
        self.assertFalse(possible['blocked'])
        self.assertGreater(possible['rejection_counts']['higher-order-representation'],0)
        self.assertGreater(possible['available_hypotheses']['recursive'],0)
