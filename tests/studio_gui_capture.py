"""Actual Tk desktop interaction and X11 screen capture, no mockup."""
import os
from pathlib import Path
import subprocess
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
            with patch('skellforge.studio_app.messagebox.askyesno',return_value=True):
                app.create(True)
            app.root.update()
            self.assertEqual(len(app.session.values),21)
            self.assertEqual(len(app.modules.winfo_children()),7)
            dest=Path(os.environ['FORGE_STUDIO_CAPTURE'])
            subprocess.run(['import','-window','root',str(dest)],check=True,timeout=10)
            print('PASS real Tk window, two prompt recipes and actual screen capture',flush=True)
        finally:
            with patch('skellforge.studio_app.messagebox.askyesno',return_value=True):app._close()
