"""Model and export preflight tests; Windows native validator is a separate gate."""
import copy,struct,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from skellforge.studio_workbench import Session
from skellforge.studio_visual import default_layout,active_ids
from skellforge.studio_instant_vst3 import graph_contract
from skellforge.visual_candidate import export_candidate
from skellforge.visual_layout_abi import export_resource,ABI
from skellforge.factory_plugin_catalog import session as catalog_session

class DesignedExport(unittest.TestCase):
    def setUp(self):
        self.s=Session('Build a plugin with EQ, compressor and saturation','ebc085bf-15a2-4a42-b22b-f56d59be9398')
        self.layout=default_layout(self.s)
        self.m,_,self.pack=graph_contract(self.s)
        self.kit={'visual_layout_abi':ABI,'visual_layout_graphs':['SKFGPK01']}
    def test_layout_preserves_identity_and_values(self):
        before=self.s.preset();self.layout['components'][0]['kind']='fader'
        self.layout['components'][0]['text']='Gain 🎚'
        resource=export_resource(self.layout,self.m,self.s.spec['product_uuid'],self.pack,self.kit)
        self.assertEqual(resource[16:48],self.pack[64:96]);self.assertEqual(resource[48:64],self.pack[16:32])
        self.assertEqual(struct.unpack_from('<I',resource,68)[0],self.layout['components'][0]['param'])
        self.assertEqual(self.s.preset(),before);self.assertEqual(graph_contract(self.s)[2],self.pack)
    def test_old_or_unscoped_kit_fails_closed(self):
        for kit in ({},{'visual_layout_abi':ABI},{'visual_layout_abi':ABI,'visual_layout_graphs':['SKFGSG01']}):
            with self.assertRaises(ValueError):export_resource(self.layout,self.m,self.s.spec['product_uuid'],self.pack,kit)
    def test_signal_layout_candidate_only(self):
        s=catalog_session('grasp_pro');layout=default_layout(s);m,_,pack=graph_contract(s)
        self.assertTrue(all(c['param'] in active_ids(s) for c in layout['components']))
        with self.assertRaisesRegex(ValueError,'generic'):export_resource(layout,m,s.spec['product_uuid'],pack,self.kit)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'candidate.zip';report=export_candidate(s,layout,p)
            self.assertEqual(report['validator'],'NOT_RUN')
            with zipfile.ZipFile(p) as z:self.assertIn('visual.skellui',z.namelist())
    def test_foreign_layout_rejected(self):
        bad=copy.deepcopy(self.layout);bad['fingerprint']='00'*32
        with self.assertRaises(ValueError):export_resource(bad,self.m,self.s.spec['product_uuid'],self.pack,self.kit)
