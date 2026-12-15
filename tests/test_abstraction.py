import unittest,math
from skellforge.factory_abstraction import Operator,forward,reload_operator
from skellforge.factory_signal_ir import compile_signal
class AbstractionContracts(unittest.TestCase):
    def test_derivatives_and_normalization(self):
        op=Operator((.31,.12),(.43,-.17),'tanh-feedback')
        x=[.6*math.sin(i*.19) for i in range(128)]
        y,j=forward(op,x,differentiate=True)
        theta=op.b+op.a;h=1e-6
        for k in range(len(theta)):
            a=list(theta);b=list(theta);a[k]+=h;b[k]-=h
            u,_=forward(Operator(tuple(a[:2]),tuple(a[2:]),op.basis),x)
            v,_=forward(Operator(tuple(b[:2]),tuple(b[2:]),op.basis),x)
            self.assertLess(max(abs((p-q)/(2*h)-r[k]) for p,q,r in zip(u,v,j)),1e-8)
        padded=Operator((.3,0.,0.),(.4,0.),'tanh-feedback')
        self.assertEqual(forward(padded,x)[0],forward(padded.normalized(),x)[0])
        self.assertLess(compile_signal(padded.source(simplify=True))[8],compile_signal(padded.source())[8])
        self.assertEqual(reload_operator(op.descriptor()),op)
        with self.assertRaises(ValueError):Operator((.4,),(.9,.2),'tanh-feedback').certificate()
