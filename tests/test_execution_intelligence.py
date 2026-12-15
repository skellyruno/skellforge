import unittest
from skellforge.factory_execution_intelligence import _fit,_predict,context,FEATURES
class ExecutionContracts(unittest.TestCase):
    def test_ridge_and_context(self):
        rows=[{'features':[1.,float(i),float(i*3),0.,float(i*2),float(i),0.,float(i)],'cost':10.+i*5.} for i in range(1,12)]
        s,w=_fit(rows)
        self.assertEqual(len(w),len(FEATURES))
        self.assertLess(_predict(rows[0]['features'],s,w),_predict(rows[-1]['features'],s,w))
        with self.assertRaises(ValueError):context('',48000)
