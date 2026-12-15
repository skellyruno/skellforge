import unittest,tempfile,copy,zipfile
from pathlib import Path
from skellforge.studio_visual import Graph,default_layout,validate_layout,save_visual,open_visual,catalog_key,signal_hints,add_component
from skellforge.studio_workbench import Session
from skellforge.factory_plugin_catalog import CATALOG,session as catalog_session
from skellforge.studio_instant_vst3 import graph_contract

class Visual(unittest.TestCase):
    def test_catalog_exact_and_visual_roundtrip(self):
        for key in CATALOG:
            s=catalog_session(key);self.assertEqual(catalog_key(s),key)
            self.assertEqual(len(signal_hints(s)),4)
            id=next(iter(s.values));s.set(id,.72)
            doc=default_layout(s);doc['components'][0]['x']+=2
            with tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/'visual.zip';save_visual(s,doc,path)
                restored,layout=open_visual(path)
                self.assertEqual(layout,doc);self.assertEqual(restored.capsule(),s.capsule())
                with self.assertRaises(FileExistsError):save_visual(s,doc,path)
                self.assertEqual(graph_contract(restored)[2],s.capsule())
    def test_layout_reject_invalid_binding_and_geometry(self):
        s=Session('Build a plugin with EQ and compressor')
        doc=default_layout(s)
        for key,value in [('param',0),('x',-1),('w',9999),('kind','unknown')]:
            bad=copy.deepcopy(doc);bad['components'][0][key]=value
            with self.assertRaises(ValueError):validate_layout(bad,s)
        with self.assertRaises(ValueError):validate_layout(doc,Session(s.prompt))
    def test_serial_graph_new_identity_and_values(self):
        s=Session('Build a plugin: presence = EQ (gain 4 dB); compressor')
        id=next(iter(s.values));s.set(id,.81)
        graph=Graph(s);graph.add('saturation');graph.move(2,-1)
        fork=graph.create()
        self.assertNotEqual(fork.spec['product_uuid'],s.spec['product_uuid'])
        self.assertEqual([n['kind'] for n in fork.spec['chain']],['bell-eq','saturation','compressor'])
        self.assertEqual(fork.values[next(iter(fork.values))],.81)
        self.assertEqual(s.values[id],.81)
        self.assertEqual(len(s.spec['chain']),2)
        self.assertTrue(graph_contract(fork)[2].startswith(b'SKFGPK01'))
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'project.zip';save_visual(fork,default_layout(fork),p)
            restored,_=open_visual(p);self.assertEqual(restored.preset(),fork.preset())

    def test_new_components_do_not_overlap(self):
        s=catalog_session('grasp_pro');doc=default_layout(s)
        for kind in ('fader','label','knob','fader'):
            old=doc;doc,id=add_component(doc,s,kind)
            item=next(v for v in doc['components'] if v['id']==id)
            self.assertTrue(all(item['x']+item['w']<=v['x'] or v['x']+v['w']<=item['x'] or item['y']+item['h']<=v['y'] or v['y']+v['h']<=item['y'] for v in old['components']))

    def test_reserved_controls_not_exposed(self):
        from skellforge.factory_signal_plugin import SignalSession
        from skellforge.studio_visual import active_ids
        s=SignalSession('out=x*p0')
        self.assertEqual(len(s.values),4)
        self.assertEqual(active_ids(s),[next(iter(s.values))])
        self.assertEqual(len(default_layout(s)['components']),1)
