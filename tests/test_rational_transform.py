import unittest
from skellforge.factory_capability_synthesis import Recurrence
from skellforge.factory_rational_transform import enumerate_forms,discover

class RationalTransformContracts(unittest.TestCase):
    def test_exact_cancellation(self):
        a=Recurrence((.25,),(.5,)).descriptor()
        b=Recurrence((.5,-.25),()).descriptor()
        rows,rejected=enumerate_forms([a,b])
        c=next(r for r in rows if r['kind']=='cancelled')
        self.assertEqual(c['descriptor']['capability']['recurrence']['feedforward'],(.125,))
        self.assertEqual(c['descriptor']['capability']['recurrence']['feedback'],())
        self.assertTrue(c['proof']['cross_product_equal'])
        self.assertEqual(c['state_slots'],0)
        self.assertLess(c['registers'],rows[0]['registers'])
    def test_exact_fusion(self):
        rows,_=enumerate_forms([Recurrence((.25,),(.25,)).descriptor(),
                                 Recurrence((.5,),(-.25,)).descriptor()])
        c=next(r for r in rows if r['kind']=='fused')
        self.assertEqual(c['descriptor']['capability']['recurrence']['feedforward'],(.125,))
        self.assertEqual(c['descriptor']['capability']['recurrence']['feedback'],(0.,-.0625))
    def test_reject_unsafe_and_nonrepresentable(self):
        with self.assertRaisesRegex(ValueError,'Intermediate'):
            enumerate_forms([Recurrence((1.,),(.5,)).descriptor(),Recurrence((.25,),()).descriptor()])
        rows,rejected=enumerate_forms([Recurrence((.1,),()).descriptor(),Recurrence((.1,),()).descriptor()])
        self.assertEqual(len(rows),1)
        self.assertTrue(any('binary64' in r['reason'] for r in rejected))
