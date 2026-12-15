import math
import unittest
from skellforge.factory_audio_quality import peak_estimate,tone_metrics,propose_makeup,qualify_makeup

class Quality(unittest.TestCase):
    def test_intersample_peak(self):
        # Quarter-rate sine, samples below 0.8, continuous peak 1.
        x=[math.sin(math.pi*i/2+math.pi/4) for i in range(256)]
        self.assertLess(max(map(abs,x)),.72)
        self.assertGreater(peak_estimate(x),.99)
        self.assertGreaterEqual(peak_estimate(x,factor=8,radius=32),.99)
        self.assertEqual(peak_estimate([0.]*16),0.)
        with self.assertRaises(ValueError):peak_estimate([float('nan')])
    def test_native_independent_metric_math(self):
        # Pure analytical fixture verifies the measurement, not native DSP.
        render=lambda rate,x,drive:[math.tanh(v*drive) for v in x]
        a=tone_metrics(render,48000,71,.9,4.,1)
        b=tone_metrics(render,48000,71,.9,4.,4)
        self.assertLess(b['reference_error_db'],a['reference_error_db']-5)
        self.assertLess(b['out_of_harmonic_energy_db'],a['out_of_harmonic_energy_db']-5)
    def test_makeup_freshness(self):
        def fixture(rate,phase):
            x=[.4*math.sin(.13*i+phase) for i in range(512)]
            return rate,x,[.3*v for v in x]
        def render(db,rate,l,r,p):
            g=.5*10**(db/20)
            return [g*v for v in l],[g*v for v in r]
        training=[fixture(48000,.1),fixture(48000,.2)]
        p=propose_makeup(render,training,(.5,)*4)
        q=qualify_makeup(render,p,[fixture(44100,.3),fixture(96000,.4)])
        self.assertTrue(q['promoted'])
        with self.assertRaises(ValueError):qualify_makeup(render,p,[training[0],fixture(96000,.5)])
