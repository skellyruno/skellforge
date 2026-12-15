import math,tempfile,unittest
from pathlib import Path
from skellforge.factory_plugin_catalog import CATALOG,session,export,preset_bank,physical
from skellforge.factory_signal_ir import reference
class CatalogContracts(unittest.TestCase):
    def test_distinct_identity_and_controls(self):
        seen=set()
        with tempfile.TemporaryDirectory() as root:
            for key,d in CATALOG.items():
                s=session(key);self.assertNotIn(s.manifest['processor_fuid'],seen)
                seen.add(s.manifest['processor_fuid'])
                self.assertEqual(len(set(s.values)),4)
                folder=Path(root)/key
                export(key,folder)
                from skellforge.factory_signal_plugin import SignalSession
                for name,values in preset_bank(key).items():
                    slug=name.lower().replace(' ','-')
                    reopened=SignalSession.open(folder/'presets'/(slug+'.zip'))
                    self.assertEqual(reopened.manifest,s.manifest)
                    self.assertEqual(tuple(reopened.values.values()),values)
                    self.assertEqual(reopened.preset(),(folder/'presets'/(slug+'.forgepreset')).read_bytes())
                for rate in (44100,48000,96000,192000):
                    x=[.3*math.sin(2*math.pi*317*i/rate) if i<rate*.025 else 0. for i in range(int(rate*.24))]
                    baseline=reference(s.program,x,d['defaults'],rate=rate)
                    self.assertTrue(all(math.isfinite(v) and abs(v)<=2 for v in baseline))
                    self.assertGreater(max(map(abs,baseline)),.001)
                    for j in range(4):
                        values=list(d['defaults']);values[j]=.9
                        out=reference(s.program,x,values,rate=rate)
                        self.assertGreater(max(abs(a-b) for a,b in zip(out,baseline)),1e-6,(key,rate,j))

    def test_physical_values(self):
        self.assertEqual(physical('ghost',0,0.),15.)
        self.assertEqual(physical('ghost',0,1.),200.)
        self.assertEqual(physical('strike',0,.5),0.)
        self.assertEqual(physical('ember',0,1.),5.)

    def test_protect_r3_capsules(self):
        import hashlib
        expected={
            'ember':'114073a0ee4c94e2335a528fa0f729f93c37bcfcb39aa63fbc36b4c4c43fc902',
            'strike':'35c8aa0cf193f5f159d48ba8257622638caeb0655da5b8af0dea1bb08a7eea8f',
            'ghost':'2ea076f139a0532c43888ce3aa3ee8fa93e33722d344ed1b8ca6f3e6ad2fed17',
            'veil':'1f347f4c93ed30be1b94c957a4a26259ebc5797771368c7ade1d5bed6c140515',
            'grasp':'34117018462bee8b8cdd6004e296ac2297374f59891b31d3f7cc2c7610573630',
        }
        for key,digest in expected.items():
            self.assertEqual(hashlib.sha256(session(key).capsule()).hexdigest(),digest,key)

    def test_veil_bell(self):
        s=session('veil')
        for rate in (44100,48000,96000,192000):
            center=1000.;freq=(center-100.)/7900.
            n=int(rate*.12)
            x=[.1*math.sin(2*math.pi*center*i/rate) for i in range(n)]
            def db(y):
                a=x[n//2:];b=y[n//2:]
                return 10*math.log10(math.fsum(v*v for v in b)/math.fsum(v*v for v in a))
            for p,g in ((0.,-12.),(.5,0.),(1.,12.)):
                y=reference(s.program,x,(freq,.5,p,1.),rate=rate)
                self.assertAlmostEqual(db(y),g,delta=.05)
            for params in ((freq,.5,.5,1.),(freq,.5,1.,0.)):
                y=reference(s.program,x,params,rate=rate)
                self.assertLess(max(abs(a-b) for a,b in zip(x,y)),1e-12)

    def test_grasp_transfer_and_time_constants(self):
        s=session('grasp')
        for rate in (44100,48000,96000,192000):
            threshold=10**(-18/20)
            for amp in (.05,.25,.8):
                x=[amp]*int(.2*rate)
                y=reference(s.program,x,(.5,1.,0.,0.),rate=rate)
                expected=amp*math.sqrt(threshold/max(threshold,amp))
                self.assertAlmostEqual(y[-1],expected,delta=1e-8)
                self.assertTrue(all(0<=v<=amp+1e-12 for v in y))
            n=int(.1*rate)
            x=[.8]*n+[.05]*n
            fast=reference(s.program,x,(.5,1.,0.,0.),rate=rate)
            slow=reference(s.program,x,(.5,1.,1.,1.),rate=rate)
            k=int(.005*rate)
            self.assertLess(fast[k],slow[k])
            self.assertGreater(fast[n+k],slow[n+k])
            neutral=reference(s.program,x,(.5,0.,.5,.5),rate=rate)
            self.assertEqual(neutral,x)

    def test_grasp_pro_preserves_qualified_architecture(self):
        from skellforge.factory_professional_dynamics import session as qualified,oracle
        s=session('grasp_pro')
        self.assertEqual(s.capsule(),qualified().capsule())
        self.assertEqual(preset_bank('grasp_pro')['Dynamic Contrast'],(.75,.2,.3,.1))
        left=[.7]*2048;right=[.07]*2048
        a,b,_=oracle(left,right,s.spec['defaults'],48000)
        for x,y,z in zip(a,b,left):
            self.assertAlmostEqual(x/z,y/.07,delta=1e-10)
