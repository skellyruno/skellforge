"""Model checks; actual native loaded qualification is in Windows CI."""
import copy
import unittest
from skellforge.factory_signal_plugin import SignalSession
from skellforge.factory_signal_design import design
from skellforge.factory_plugin_catalog import session as catalog_session
from skellforge.factory_unified_product import Product
from skellforge.studio_visual import default_layout
from skellforge.studio_instant_vst3 import graph_contract
from skellforge.visual_layout_abi import ABI,GRAPH_FAMILIES,layout_scope,export_resource

KIT=dict(abi='+'.join(GRAPH_FAMILIES),signal_ir_max=5,visual_layout_abi=ABI,
         visual_layout_graphs=list(GRAPH_FAMILIES),visual_layout_signal_versions=[2,3,4])

class CrossGraphScope(unittest.TestCase):
    def check(self,session):
        layout=default_layout(session);m,_,pack=graph_contract(session);preset=session.preset()
        resource=export_resource(layout,m,session.spec['product_uuid'],pack,KIT)
        self.assertEqual(resource[16:48],pack[64:96]);self.assertEqual(resource[48:64],pack[16:32])
        self.assertEqual(session.preset(),preset);self.assertEqual(graph_contract(session)[2],pack)
    def test_signal_versions(self):
        for source in ('out=x*exp(-dt/(.005+.045*p0))','t0=delay(x,.001+.249*p0); out=x*(1-p1)+t0*p1','t0=delay_cubic(x,.001+.249*p0); out=x*(1-p1)+t0*p1'):
            with self.subTest(source=source):self.check(SignalSession(source))
    def test_unified(self):
        self.check(Product.from_description('spectral: reduce muddiness; signal: soft clip with drive 2'))
    def test_preserve_meter(self):
        s=catalog_session('grasp_pro');m,_,pack=graph_contract(s)
        with self.assertRaisesRegex(ValueError,'meter'):export_resource(default_layout(s),m,s.spec['product_uuid'],pack,KIT)
    def test_unknown_signal_version(self):
        s=SignalSession('out=x*p0');m,_,pack=graph_contract(s)
        with self.assertRaisesRegex(ValueError,'version'):export_resource(default_layout(s),m,s.spec['product_uuid'],pack,KIT)
    def test_legacy_and_malformed_scope(self):
        self.assertEqual(layout_scope({}),())
        self.assertEqual(layout_scope(dict(visual_layout_abi=ABI,visual_layout_graphs=['SKFGPK01'])),('SKFGPK01',))
        self.assertEqual(layout_scope(KIT),GRAPH_FAMILIES)
        for field,bad in [('visual_layout_graphs',['SKFGPK01','SKFGUP01']),('visual_layout_signal_versions',[2,3,5]),('visual_layout_signal_versions',[2.,3,4]),('abi','SKFGPK01'),('signal_ir_max',3)]:
            with self.subTest(field=field,bad=bad),self.assertRaises(ValueError):layout_scope(dict(KIT,**{field:bad}))
        k=copy.deepcopy(KIT);del k['visual_layout_signal_versions']
        with self.assertRaises(ValueError):layout_scope(k)
