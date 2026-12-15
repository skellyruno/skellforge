import unittest
from skellforge.factory_capability_synthesis import Recurrence,load_capability,reference
from skellforge.factory_signal_ir import compile_signal

class CapabilityContracts(unittest.TestCase):
    def test_certificate_and_lowering(self):
        r=Recurrence((.3,.15),(.4,-.2))
        d=r.descriptor()
        self.assertEqual(load_capability(d),r)
        self.assertEqual(r.certificate()['states'],3)
        self.assertLess(r.certificate()['unit_input_bound'],2.)
        self.assertEqual(compile_signal(r.source()),compile_signal(load_capability(d).source()))
        self.assertAlmostEqual(reference(r,[1.,0.,0.])[1],.27)
        for bad in (Recurrence((.1,),(.8,.3)),Recurrence((16.,),(.9,)),Recurrence((.1,), (float('nan'),))):
            with self.assertRaises(ValueError):bad.descriptor()
        with self.assertRaises(ValueError):reference(r,[1.01])
        corrupt={'capability':{**d['capability'],'source':'out=0'},'sha256':d['sha256']}
        with self.assertRaises(ValueError):load_capability(corrupt)
