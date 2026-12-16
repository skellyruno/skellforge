import copy, json, tempfile, unittest, zipfile
from pathlib import Path
from skellforge.factory_unified_product import Product
from skellforge.studio_visual import default_layout,validate_layout
from skellforge.studio_instant_vst3 import graph_contract
from skellforge.visual_candidate import export_candidate
from skellforge.visual_layout_abi import contract_fingerprint,encode_layout,export_resource,ABI

class UnifiedLayoutContract(unittest.TestCase):
    def setUp(self):
        self.p=Product.from_description('spectral: reduce muddiness; signal: soft clip with drive 2','c198aa25-08cc-4ccc-b030-158d8b6e23a2')
    def test_candidate_preserves_original_contract(self):
        p=self.p; before=copy.deepcopy(p.manifest);preset=p.preset();pack=p.instant_pack();layout=default_layout(p)
        self.assertEqual(len(layout['components']),10)
        self.assertEqual(layout['fingerprint'],p.manifest['state_fingerprint'])
        layout['components'][0]['kind']='fader'
        resource=encode_layout(layout,p.manifest,p.product)
        self.assertEqual(resource[16:48],pack[64:96]);self.assertEqual(resource[48:64],pack[16:32])
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'candidate.zip';report=export_candidate(p,layout,path)
            self.assertEqual(report['validator'],'NOT_RUN')
            with zipfile.ZipFile(path) as z:
                self.assertEqual(z.read('instant.skellgraph'),pack)
                self.assertEqual(z.read('studio.forgepreset'),preset)
                self.assertEqual(z.read('visual.skellui'),resource)
                self.assertEqual(json.loads(z.read('generated-contract.json')),before)
        self.assertEqual(p.manifest,before);self.assertEqual(p.preset(),preset)
    def test_conflicting_fingerprints_rejected(self):
        m=dict(self.p.manifest,host_state_fingerprint='00'*32)
        with self.assertRaises(ValueError):contract_fingerprint(m)
        m['host_state_fingerprint']=m['state_fingerprint'];self.assertEqual(contract_fingerprint(m),m['state_fingerprint'])
        for bad in ({},{'state_fingerprint':1},{'state_fingerprint':'x'*64}):
            with self.assertRaises(ValueError):contract_fingerprint(bad)
    def test_unqualified_kit_still_refuses_unified(self):
        p=self.p;layout=default_layout(p);m,_,pack=graph_contract(p)
        with self.assertRaises(ValueError):export_resource(layout,m,p.product,pack,{'visual_layout_abi':ABI,'visual_layout_graphs':['SKFGPK01']})
    def test_mismatched_layout_refused(self):
        p=self.p;layout=default_layout(p);layout['fingerprint']='00'*32
        with self.assertRaises(ValueError):validate_layout(layout,p)
