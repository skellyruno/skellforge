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
            app.root.geometry('1180x790');app.tabs.select(app.visual_tab);app.root.update()
            v=app.visual;self.assertIsNotNone(v.doc)
            c=v.doc['components'][0];old=c['x'];ox,oy,scale=v.geometry()
            x,y=round(ox+(c['x']+c['w']/2)*scale),round(oy+(c['y']+c['h']/2)*scale)
            v.canvas.event_generate('<Button-1>',x=x,y=y)
            v.canvas.event_generate('<B1-Motion>',x=x+round(12*scale),y=y)
            v.canvas.event_generate('<ButtonRelease-1>',x=x+round(12*scale),y=y)
            app.root.update();self.assertGreater(v.item()['x'],old)
            v.undo();self.assertEqual(v.doc['components'][0]['x'],old);v.redo()
            v.binding.current(1);v.binding_changed()
            v.put(v.value,'.73');v.apply()
            self.assertAlmostEqual(app.session.values[list(app.session.values)[1]],.73)
            v.add('fader');self.assertEqual(v.item()['kind'],'fader')
            with tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/'visual.zip'
                with patch('skellforge.studio_visual.filedialog.asksaveasfilename',return_value=str(path)):v.save()
                self.assertTrue(path.is_file())
                with patch('skellforge.studio_app.filedialog.askopenfilename',return_value=str(path)),patch('skellforge.studio_app.messagebox.askyesno',return_value=True):
                    app.open_project()
                app.root.update();self.assertEqual(len(app.visual.doc['components']),4)
                self.assertAlmostEqual(app.session.values[list(app.session.values)[1]],.73)
            from PIL import ImageGrab
            app.root.update_idletasks();app.root.update()
            ImageGrab.grab().save(dest.with_name('studio-visual-designer.png'))
            app.tabs.select(app.graph_tab);app.root.update()
            g=app.graph;g.add('bell-eq');g.add('compressor');g.add('saturation');g.move(-1)
            self.assertEqual([n['kind'] for n in g.graph.nodes],['bell-eq','saturation','compressor'])
            app.root.update()
            def center(rect):return round((rect[0]+rect[2])/2),round((rect[1]+rect[3])/2)
            x,y=center(g.node_rects[1]);u,v=center(g.node_rects[0])
            g.canvas.event_generate('<Button-1>',x=x,y=y);g.canvas.event_generate('<ButtonRelease-1>',x=u,y=v)
            app.root.update();self.assertEqual([n['kind'] for n in g.graph.nodes],['saturation','bell-eq','compressor'])
            app.root.update_idletasks();app.root.update()
            ImageGrab.grab().save(dest.with_name('studio-dsp-graph.png'))
            with patch('skellforge.studio_app.messagebox.askyesno',return_value=True):g.create()
            self.assertEqual(len(app.session.spec['chain']),3)
            app.tabs.select(app.graph_tab);g.catalog.set('grasp_pro');g.presets();g.preset.set('Dynamic Contrast')
            with patch('skellforge.studio_app.messagebox.askyesno',return_value=True):g.load_catalog()
            from skellforge.studio_visual import catalog_key
            self.assertEqual(catalog_key(app.session),'grasp_pro')
            self.assertEqual(tuple(app.session.values.values()),(.75,.2,.3,.1))
            print('PASS actual visual drag, undo/redo, parameter binding, visual ZIP recall, serial native graph and catalog preset',flush=True)
            print('PASS real Tk window, graph and original designs, minimum-width toolbar and actual captures',flush=True)
        finally:
            with patch('skellforge.studio_app.messagebox.askyesno',return_value=True):app._close()

    def test_unified_graph_and_visual_recall(self):
        from skellforge.factory_unified_product import Product
        from PIL import ImageGrab
        app=StudioApp()
        try:
            app.root.geometry('960x680');app.root.update()
            app.prompt.delete(0,'end');app.prompt.insert(0,'Unified: spectral: reduce muddiness; signal: soft clip with drive 2')
            app.create();app.root.update();self.assertIsInstance(app.session,Product)
            self.assertEqual(len(app.modules.winfo_children()),2)
            old=app.session;old_state=old.preset();app.tabs.select(app.graph_tab);app.root.update()
            g=app.graph;self.assertEqual(g.mode.get(),'Unified');g.add('signal');g.move(-1);app.root.update()
            dest=Path(os.environ['FORGE_STUDIO_CAPTURE']);ImageGrab.grab().save(dest.with_name('studio-unified-graph.png'))
            with patch('skellforge.studio_app.messagebox.askyesno',return_value=True):g.create()
            app.root.update();self.assertEqual(len(app.session.values),15);self.assertNotEqual(old.product,app.session.product);self.assertEqual(old_state,old.preset())
            app.tabs.select(app.visual_tab);app.root.update();v=app.visual;v.add('fader');v.put(v.value,'.73');v.apply();app.root.update()
            ImageGrab.grab().save(dest.with_name('studio-unified-visual.png'))
            with tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/'unified.zip';state=app.session.preset()
                with patch('skellforge.studio_visual.filedialog.asksaveasfilename',return_value=str(path)):v.save()
                self.assertTrue(path.exists())
                with patch('skellforge.studio_app.filedialog.askopenfilename',return_value=str(path)),patch('skellforge.studio_app.messagebox.askyesno',return_value=True):app.open_project()
                app.root.update();self.assertIsInstance(app.session,Product);self.assertEqual(len(app.visual.doc['components']),16);self.assertEqual(app.session.preset(),state)
            print('PASS actual Unified stage editing, visual binding, new identity and source recall',flush=True)
        finally:
            with patch('skellforge.studio_app.messagebox.askyesno',return_value=True):app._close()
