import unittest,math
from skellforge.factory_capability_synthesis import select_recurrence
from skellforge.factory_abstraction import Operator
from skellforge.factory_transformations import candidates,discover,qualify_transformation

class TransformContracts(unittest.TestCase):
    def test_minimum_order(self):
        a={'error':2e-16,'input_order':2,'output_order':2,'sha256':'a','family':'recurrence'}
        b={'error':3e-16,'input_order':1,'output_order':2,'sha256':'b','family':'recurrence'}
        self.assertEqual(select_recurrence([a,b]),b)
        self.assertEqual(select_recurrence([a,{**b,'error':1e-5}]),a)
    def test_transformation_candidates(self):
        for op in (Operator((.31,.12),(.43,-.17),'tanh-feedback'),
                   Operator((.31,.12),(.43,-.17),'tanh-input')):
            a,b=candidates(op.descriptor())
            self.assertEqual(a['tanh_instructions'],2)
            self.assertEqual(b['tanh_instructions'],1)
            self.assertEqual(a['state_slots'],b['state_slots'])
            self.assertNotEqual(a['graph_sha256'],b['graph_sha256'])
            self.assertEqual(b['proof']['activation_at_zero'],0.)
        self.assertEqual(len(candidates(Operator((.31,),(.43,), 'tanh-feedback').descriptor())),1)
