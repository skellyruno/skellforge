"""Real Studio controls, persistent appearance, and backward-compatible export gates."""
import copy, os, struct, tempfile, unittest, zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from skellforge.studio_app import StudioApp
from skellforge.studio_appearance import AppearanceDialog
from skellforge.studio_wizard import compile_idea,authored_layout,edit_signal_equation
from skellforge.studio_visual import save_visual,open_visual,validate_layout
from skellforge.studio_instant_vst3 import graph_contract
from skellforge.visual_layout_abi import encode_layout,export_resource,layout_scope
from skellforge.visual_appearance import *

class AppearanceTests(unittest.TestCase):
    def test_versioned_resource(self):
        for idea in ('Build a plugin with compressor and saturation','Design: soft clip with drive 3','Unified: spectral: reduce muddiness; signal: soft clip with drive 2'):
            s=compile_idea(idea);m,_,pack=graph_contract(s);state=s.preset();doc=authored_layout(s,'RELIC','Stage design',800,500)
            legacy=encode_layout(doc,m,s.spec['product_uuid'])
            for name in PRESETS:
                d=with_appearance(doc,preset(name,'Engraved'));validate_layout(d,s)
                v2=encode_layout(d,m,s.spec['product_uuid']);self.assertEqual(v2[:8],b'SKFGUI02');self.assertEqual(v2[8:-20],legacy[8:-4]);self.assertEqual(v2[-20:-4],encode(d['appearance']));self.assertEqual(struct.unpack('<I',v2[-4:])[0],zlib.crc32(v2[:-4]));self.assertEqual(encode_layout(without_appearance(d),m,s.spec['product_uuid']),legacy)
                self.assertEqual(s.preset(),state);self.assertEqual(graph_contract(s)[2],pack)
            with tempfile.TemporaryDirectory() as tmp:
                p=Path(tmp)/'styled.zip';save_visual(s,d,p);r,rd=open_visual(p);self.assertEqual(rd,d);self.assertEqual(r.preset(),state);self.assertEqual(graph_contract(r)[2],pack)
    def test_gated_export(self):
        s=compile_idea('Build a plugin with compressor and saturation');m,_,pack=graph_contract(s);doc=authored_layout(s,'RELIC','',760,440);d=with_appearance(doc,preset());kit={'visual_layout_abi':'SKFGUI01','visual_layout_graphs':['SKFGPK01']}
        self.assertTrue(export_resource(doc,m,s.spec['product_uuid'],pack,kit).startswith(b'SKFGUI01'))
        with self.assertRaisesRegex(ValueError,'appearance'):export_resource(d,m,s.spec['product_uuid'],pack,kit)
        self.assertTrue(export_resource(d,m,s.spec['product_uuid'],pack,dict(kit,visual_layout_theme_abi=THEME_ABI)).startswith(b'SKFGUI02'))
        for bad in ({'visual_layout_theme_abi':THEME_ABI},dict(kit,visual_layout_theme_abi='unknown')):
            with self.assertRaises(ValueError):layout_scope(bad)
        for bad in (dict(preset(),ink='#101b19'),dict(preset(),font='path.ttf'),dict(preset(),background='#ffffff'),dict(preset(),surface='file.png')):
            with self.assertRaises(ValueError):validate(bad)
    def test_live_edit_preview_and_circuit(self):
        a=StudioApp()
        try:
            a.root.geometry('960x680');a.root.update();a.home.assistant.invoke();w=a.home.wizard;w.title.set('RELIC');w.advance();w.advance();w.style.set('Bone Porcelain');w.font.set('Engraved');w.advance();w.advance();a.root.update();v=a.visual
            self.assertEqual(v.doc['appearance'],preset('Bone Porcelain','Engraved'));self.assertEqual(v.doc['schema'],2)
            old=copy.deepcopy(v.doc);pid=v.item()['param'];value=v.session.values[pid];d=AppearanceDialog(v);d.preset.set('Bloodstone');d.choose_preset();d.apply();a.root.update();self.assertEqual(v.doc['appearance']['background'],PRESETS['Bloodstone'][0]);v.undo();self.assertEqual(v.doc,old);v.redo();self.assertEqual(v.doc['appearance']['background'],PRESETS['Bloodstone'][0]);d=AppearanceDialog(v);d.preset.set('Bone Porcelain');d.choose_preset();d.apply();v.change_kind();self.assertEqual(v.item()['kind'],'fader');v.layer(1);self.assertEqual(v.doc['components'][1]['param'],pid)
            geo=copy.deepcopy(v.doc);v.toggle_preview();ox,oy,s=v.geometry();c=v.item();x=round(ox+(c['x']+c['w']/2)*s);y=round(oy+(c['y']+c['h']/2)*s);v.down(SimpleNamespace(x=x,y=y));v.move(SimpleNamespace(x=x,y=y+32 if value>.5 else y-32));v.up();self.assertNotEqual(v.session.values[pid],value);self.assertEqual(v.doc,geo)
            if os.getenv('FORGE_APPEARANCE_CAPTURE'):
                from PIL import ImageGrab
                a.root.lift();a.root.update();ImageGrab.grab(bbox=(a.root.winfo_rootx(),a.root.winfo_rooty(),a.root.winfo_rootx()+a.root.winfo_width(),a.root.winfo_rooty()+a.root.winfo_height())).save('studio-appearance-preview.png')
            old_session=compile_idea('Equation: out=x*p0');a.session=old_session;a.draw_modules();old_preset=old_session.preset()
            with patch('tkinter.simpledialog.askstring',return_value='out=x*(1-p0)'),patch('skellforge.studio_app.messagebox.askyesno',return_value=True):edit_signal_equation(a)
            self.assertIsNot(a.session,old_session);self.assertNotEqual(a.session.spec['product_uuid'],old_session.spec['product_uuid']);self.assertEqual(old_session.preset(),old_preset)
        finally:
            with patch('skellforge.studio_app.messagebox.askyesno',return_value=True):a._close()
