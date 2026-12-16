"""Exercise real landing-page actions; run with Xvfb on Linux."""
import os
import unittest
from unittest.mock import patch
from skellforge.studio_app import StudioApp
class HomeGUI(unittest.TestCase):
    def test_actions_and_preservation(self):
        app=StudioApp()
        try:
            app.root.geometry('960x680');app.root.update()
            h=app.home
            self.assertEqual(app.tabs.select(),str(app.home_tab))
            self.assertFalse(app.prompt.winfo_ismapped())
            for button in (h.assistant,h.manual,h.import_btn,h.open_btn,h.catalog,h.source,h.vst,h.graph):
                self.assertTrue(button.winfo_ismapped())
                self.assertLessEqual(button.winfo_rooty()+button.winfo_height(),app.root.winfo_rooty()+app.root.winfo_height())
            self.assertEqual(h.vst['state'],'disabled')
            if os.getenv('FORGE_HOME_CAPTURE'):
                from PIL import ImageGrab
                ImageGrab.grab().save(os.environ['FORGE_HOME_CAPTURE'])
            h.assistant.invoke();app.root.update();wizard=h.wizard
            wizard.title.set('LOCK N');wizard.subtitle.set('Compression / Saturation');wizard.advance();wizard.advance();wizard.advance();wizard.advance();app.root.update()
            original=app.session;self.assertIsNotNone(original);state=original.preset()
            self.assertIn('LOCK N',[c['text'] for c in app.visual.doc['components']])
            app.tabs.select(app.home_tab);app.root.update();self.assertEqual(h.vst['state'],'normal')
            with patch('skellforge.studio_home.messagebox.askyesno',return_value=True):h.manual.invoke()
            app.root.update();self.assertEqual(app.tabs.select(),str(app.graph_tab));self.assertEqual(app.graph.graph.nodes,[])
            self.assertIs(app.session,original);self.assertEqual(original.preset(),state)
            app.tabs.select(app.home_tab);app.root.update()
            with patch.object(app.import_workspace,'open') as cb:h.import_btn.invoke();cb.assert_called_once()
            self.assertEqual(app.tabs.select(),str(app.import_tab))
            app.tabs.select(app.home_tab);app.root.update()
            with patch.object(app,'export_instant_vst3') as cb:h.vst.invoke();cb.assert_called_once()
            self.assertEqual(original.preset(),state)
        finally:
            with patch('skellforge.studio_app.messagebox.askyesno',return_value=True):app._close()
if __name__=='__main__':unittest.main()
