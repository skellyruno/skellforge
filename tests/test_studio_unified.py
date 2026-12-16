import tempfile
import unittest
from pathlib import Path
from skellforge.factory_unified_product import Product
from skellforge.studio_unified import UnifiedGraph,open_source
from skellforge.studio_visual import default_layout,save_visual,open_visual
from skellforge.studio_instant_vst3 import graph_contract

class UnifiedStudio(unittest.TestCase):
    def product(self):return Product.from_description('spectral: reduce muddiness; signal: soft clip with drive 2')
    def test_snapshot_and_source_visual_recall(self):
        p=self.product();p.set(next(iter(p.values)),.73);d=default_layout(p);d['components'][0]['kind']='fader'
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p.export(root/'source.zip');s=open_source(root/'source.zip')
            self.assertEqual(s.instant_pack(),p.instant_pack());self.assertEqual(s.preset(),p.preset())
            save_visual(p,d,root/'visual.zip');s,l=open_visual(root/'visual.zip')
            self.assertEqual(l,d);self.assertEqual(s.preset(),p.preset())
            frozen=p.snapshot();p.set(next(iter(p.values)),.31)
            frozen.export_instant(root/'graph.skellgraph')
            self.assertEqual((root/'graph.skellgraph').read_bytes(),graph_contract(frozen)[2]);self.assertNotEqual(p.preset(),frozen.preset())
    def test_draft_reorder_new_identity_and_value_preservation(self):
        p=self.product();p.set(next(iter(p.values)),.73);old=p.preset();g=UnifiedGraph(p);g.move(0,1);q=g.create()
        self.assertNotEqual(p.product,q.product);self.assertEqual(old,p.preset());self.assertEqual(q.graph['stages'][1],p.graph['stages'][0]);self.assertEqual(list(q.values.values())[5],.73)
        with self.assertRaises(ValueError):q.restore(old)
    def test_edit_transaction(self):
        p=self.product();g=UnifiedGraph(p);before=list(g.nodes)
        with self.assertRaises(ValueError):g.edit(0,'garbage')
        self.assertEqual(g.nodes,before);g.edit(0,'signal: soft clip with drive 3');q=g.create();self.assertEqual(q.graph['stages'][0].kind,'signal');self.assertEqual(q.graph['stages'][0].key,p.graph['stages'][0].key)
        self.assertEqual(p.graph['stages'][0].kind,'spectral')
    def test_bounds(self):
        g=UnifiedGraph()
        with self.assertRaises(ValueError):g.create()
        for i in range(4):g.add('signal')
        with self.assertRaises(ValueError):g.add('spectral')
        g.remove(0);g.add('spectral');self.assertEqual(len({s.key for s in g.nodes}),4)
