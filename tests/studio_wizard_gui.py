"""Test real Tk wizard and authored layout/graph recall; no generated imagery."""
import os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from skellforge.studio_app import StudioApp
from skellforge.studio_wizard import authored_layout,compile_idea,circuit_text,CreationWizard
from skellforge.studio_visual import save_visual,open_visual
from skellforge.studio_instant_vst3 import graph_contract
from skellforge.visual_layout_abi import encode_layout

class WizardGUI(unittest.TestCase):
    def test_live_create_and_recall(self):
        a=StudioApp()
        try:
            a.root.geometry('1180x790');a.root.update();a.home.assistant.invoke();w=a.home.wizard;a.root.update()
            w.title.set('LOCK N');w.subtitle.set('Compressor / saturation');w.window.update()
            self.assertIn('LOCK N',[w.preview.itemcget(i,'text') for i in w.preview.find_all() if w.preview.type(i)=='text'])
            self.assertIsNone(a.session)
            def capture(name):
                if os.getenv('FORGE_WIZARD_CAPTURE'):
                    from PIL import ImageGrab
                    w.window.update();w.window.lift();w.window.update()
                    x,y=w.window.winfo_rootx(),w.window.winfo_rooty();ImageGrab.grab(bbox=(x,y,x+w.window.winfo_width(),y+w.window.winfo_height())).save('studio-wizard-'+name+'.png')
            capture('name');w.advance();w.idea.set('Unsupported magic');w.advance();self.assertEqual(w.step,1);self.assertIsNone(a.session)
            w.idea.set('Build a plugin with compressor and saturation');w.window.update();capture('sound');w.advance();w.style.set('Bone Porcelain');w.font.set('Engraved');w.window.update();capture('material');w.advance();w.set_size((800,500));w.window.update();capture('shape');w.advance();a.root.update()
            self.assertIsNotNone(a.session);doc=a.visual.doc;self.assertEqual((doc['width'],doc['height']),(800,500));self.assertEqual([c['text'] for c in doc['components'] if c['kind']=='label'],['LOCK N','Compressor / saturation']);self.assertEqual(len([c for c in doc['components'] if c['kind']!='label']),len(a.session.values))
            self.assertIn('compressor',circuit_text(a.session));self.assertIn('saturation',circuit_text(a.session))
            before=graph_contract(a.session)[2];state=a.session.preset();resource=encode_layout(doc,a.session.manifest,a.session.spec['product_uuid'])
            with tempfile.TemporaryDirectory() as tmp:
                p=Path(tmp)/'visual.zip';save_visual(a.session,doc,p);restored,layout=open_visual(p)
                self.assertEqual(graph_contract(restored)[2],before);self.assertEqual(restored.preset(),state);self.assertEqual(encode_layout(layout,restored.manifest,restored.spec['product_uuid']),resource)
            a.tabs.select(a.home_tab);a.root.update();a.home.assistant.invoke();a.home.wizard.window.destroy();a.root.update();self.assertEqual(a.session.preset(),state)
        finally:
            with patch('skellforge.studio_app.messagebox.askyesno',return_value=True):a._close()
    def test_all_supported_layout_models(self):
        for idea in ('Build a plugin with compressor and saturation','Design: soft clip with drive 3','Unified: spectral: reduce muddiness; signal: soft clip with drive 2'):
            s=compile_idea(idea);before=s.preset();d=authored_layout(s,'TEST','Bound graph',800,500);self.assertTrue(encode_layout(d,s.manifest,s.spec['product_uuid']).startswith(b'SKFGUI01'));self.assertEqual(before,s.preset());self.assertIn('HOST PARAMETER BINDINGS',circuit_text(s))
        with self.assertRaises(ValueError):authored_layout(s,'bad\nlabel','',800,500)
        with self.assertRaises(ValueError):authored_layout(s,'TEST','',10,500)
if __name__=='__main__':unittest.main()
