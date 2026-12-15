import unittest
from skellforge.factory_capability_synthesis import Recurrence
from skellforge.factory_transformation_sequences import explore,discover
class SequenceContracts(unittest.TestCase):
    def test_recursive_search(self):
        ds=[Recurrence((.25,),(.125,)).descriptor() for _ in range(4)]
        result=explore(ds)
        nodes=result['nodes']
        self.assertTrue(any(len(n['steps'])>=2 for n in nodes))
        self.assertTrue(all(n['global_proof']['cross_product_equal'] for n in nodes))
        self.assertEqual(len({n['row']['graph_sha256'] for n in nodes}),len(nodes))
        self.assertTrue(any(len(n['steps'])>=2 and n['row']['stage_count']==2 for n in nodes))
        self.assertTrue(explore(ds,max_nodes=2)['truncated'])
    def test_cancel_chain(self):
        ds=[Recurrence((.25,),(.5,)).descriptor(),Recurrence((.5,-.25),()).descriptor(),
            Recurrence((.25,),(.25,)).descriptor(),Recurrence((.5,-.125),()).descriptor()]
        nodes=explore(ds)['nodes']
        self.assertTrue(any(n['row']['state_slots']==0 and n['row']['stage_count']==1 for n in nodes))
