"""Actual Tk desktop interaction and X11 screen capture, no mockup."""
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch
from skellforge.studio_app import StudioApp

class GUI(unittest.TestCase):
    def test_prompt_workbench(self):
        app=StudioApp()
        try:
            app.root.update()
            app.create()
            app.root.update()
            self.assertEqual(len(app.session.values),8)
            self.assertEqual(len(app.modules.winfo_children()),3)
            if os.environ.get('FORGE_STUDIO_TEST'):
                # Exercise actual desktop callbacks, not just model helpers.
                def wait():
                    deadline=time.monotonic()+90
                    while app.busy and time.monotonic()<deadline:
                        app.root.update();time.sleep(.02)
                    self.assertFalse(app.busy)
                app.build();wait();self.assertIsNotNone(app.session.report)
                with tempfile.TemporaryDirectory() as tmp:
                    with patch('skellforge.studio_app.filedialog.askdirectory',return_value=tmp):
                        app.render();wait()
                    self.assertEqual(len(list(Path(tmp).glob('Forge-AB-*/wet.wav'))),1)
                    target=Path(tmp)/'project.zip'
                    with patch('skellforge.studio_app.filedialog.asksaveasfilename',return_value=str(target)):
                        app.export()
                    self.assertTrue(target.is_file())
            with patch('skellforge.studio_app.messagebox.askyesno',return_value=True):
                app.create(True)
            app.root.update()
            self.assertEqual(len(app.session.values),21)
            self.assertEqual(len(app.modules.winfo_children()),7)
            dest=Path(os.environ['FORGE_STUDIO_CAPTURE'])
            try:
                from PIL import ImageGrab
            except ImportError:
                subprocess.run(['import','-window','root',str(dest)],check=True,timeout=10)
            else:
                ImageGrab.grab().save(dest)
            from skellforge.factory_signal_design import EXAMPLE
            app.prompt.delete(0,'end');app.prompt.insert(0,EXAMPLE)
            with patch('skellforge.studio_app.messagebox.askyesno',return_value=True):app.create()
            app.root.geometry('960x680');app.root.update()
            self.assertEqual(app.session.prompt,EXAMPLE)
            self.assertEqual(len(app.modules.winfo_children()),1)
            def descendants(w):
                yield w
                for c in w.winfo_children():yield from descendants(c)
            buttons=[w for w in descendants(app.root) if w.winfo_class()=='Button' and w.cget('text')=='OPEN']
            self.assertEqual(len(buttons),1);self.assertTrue(buttons[0].winfo_ismapped());self.assertTrue(app.status.winfo_ismapped())
            try:
                from PIL import ImageGrab
            except ImportError:subprocess.run(['import','-window','root',str(dest.with_name('studio-design-minimum.png'))],check=True,timeout=10)
            else:ImageGrab.grab().save(dest.with_name('studio-design-minimum.png'))
            print('PASS real Tk window, graph and original designs, minimum-width toolbar and actual captures',flush=True)
        finally:
            with patch('skellforge.studio_app.messagebox.askyesno',return_value=True):app._close()
