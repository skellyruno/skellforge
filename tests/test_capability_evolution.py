import unittest
from fractions import Fraction
from skellforge.factory_capability_synthesis import Recurrence
from skellforge.factory_capability_evolution import split_coefficient,proposals
class EvolutionContracts(unittest.TestCase):
    def test_split_exact(self):
        x=Fraction(.1)*Fraction(.1)
        self.assertNotEqual(Fraction(float(x)),x)
        parts=split_coefficient(x)
        self.assertGreater(len(parts),1)
        self.assertEqual(sum(map(Fraction,parts)),x)
        with self.assertRaises(ValueError):split_coefficient(x,1)
        with self.assertRaises(ValueError):split_coefficient(Fraction(1,3))
        with self.assertRaises(ValueError):split_coefficient(Fraction(1,2**200))
    def test_recover_blocked(self):
        ds=[Recurrence((.1,),()).descriptor() for _ in range(2)]
        failure,base,rows,rejected=proposals(ds)
        self.assertTrue(failure['blocked'])
        self.assertEqual(base['stage_count'],2)
        self.assertEqual(len(rows),1)
        self.assertTrue(rows[0]['proof']['cross_product_equal'])
        self.assertEqual(rows[0]['stage_count'],1)
        self.assertEqual(rows[0]['state_slots'],0)
        self.assertGreater(len(rows[0]['representation']['feedforward_parts'][0]),1)
        with self.assertRaises(ValueError):proposals([Recurrence((.25,),()).descriptor() for _ in range(2)])
