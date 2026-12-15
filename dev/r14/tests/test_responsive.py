import sys, tempfile, unittest, zipfile, copy
from pathlib import Path
from test_import import fixture,SOURCE
from skellforge.studio_zip_import import inspect_zip,make_diff,export_source,at_size,integer_expr,validate_edits,export_sources
DYNAMIC=SOURCE.replace('    gain.setBounds(44, 100, 132, 160);', '''    const int margin = 24;
    const auto rowWidth = getWidth() - 2 * margin;
    gain.setBounds(margin, getHeight() / 4, rowWidth / 3, getHeight() / 2);''').replace('    gain.setSliderStyle', '''    auto gainLink = std::make_unique<juce::AudioProcessorValueTreeState::SliderAttachment>(state, "gain.db", gain);
    bypass.setButtonText("Bypass FX");
    gain.setSliderStyle''')+'\nvoid TestEditor::paint(juce::Graphics& g) { g.fillAll(juce::Colour(0xff243341)); }\n'
class Responsive(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.path=fixture(self.root/'input.zip',DYNAMIC)
    def tearDown(self):self.tmp.cleanup()
    def get(self):
        p=inspect_zip(self.path);e=p.editors[0];c={x['symbol']:x for x in e['controls']};return p,e,c
    def test_responsive_and_metadata(self):
        p,e,c=self.get();self.assertEqual(c['gain']['layout'],'responsive');self.assertEqual(c['gain']['rect'],[24,90,197,180]);self.assertEqual(c['gain']['binding'],'gain.db');self.assertEqual(c['bypass']['label'],'Bypass FX');self.assertEqual(e['background'],'#243341');self.assertEqual(at_size(c['gain'],800,450),[24,112,250,225])
    def test_delta_rewrite_and_roundtrip(self):
        p,e,c=self.get();r={k:v['rect'][:] for k,v in c.items()};r['gain'][0]+=10;r['gain'][1]+=4;r['gain'][2]-=5
        diff=make_diff(p,0,r);self.assertIn('(margin) + 10',diff);self.assertIn('(getHeight() / 4) + 4',diff);self.assertIn('(rowWidth / 3) - 5',diff)
        dest=self.root/'out.zip';export_source(p,0,r,dest);new=inspect_zip(dest);a=next(v for v in new.editors[0]['controls'] if v['symbol']=='gain');self.assertEqual(a['rect'],r['gain']);self.assertEqual(at_size(a,800,450),[34,116,245,225]);self.assertEqual(a['binding'],'gain.db')
        with zipfile.ZipFile(self.path) as old,zipfile.ZipFile(dest) as after:
            self.assertEqual(old.namelist(),after.namelist())
            for n in old.namelist():
                if not n.endswith('PluginEditor.cpp'):self.assertEqual(old.read(n),after.read(n))
            self.assertEqual(after.read('Demo/Source/PluginEditor.cpp').decode(),DYNAMIC.replace('gain.setBounds(margin, getHeight() / 4, rowWidth / 3, getHeight() / 2)','gain.setBounds((margin) + 10, (getHeight() / 4) + 4, (rowWidth / 3) - 5, getHeight() / 2)'))
    def test_resize_boundary(self):
        p,e,c=self.get();r={k:v['rect'][:] for k,v in c.items()};r['gain'][0]=640-r['gain'][2];self.assertRaisesRegex(ValueError,'sampled resize',validate_edits,e,r)
    def test_unknown_flow_and_ambiguous(self):
        for text in [DYNAMIC.replace('    const int margin','    if (state.active()) return;\n    const int margin'),DYNAMIC.replace('    const int margin','    #if DEMO\n    const int margin').replace('    const auto rowWidth','    #endif\n    const auto rowWidth'),DYNAMIC.replace('    const int margin','    for (int i = 0; i < 2; ++i) {\n    const int margin').replace('    wet.setBounds','    }\n    wet.setBounds')]:
            with self.subTest(text=text):
                fixture(self.path,text);p,e,c=self.get();self.assertNotIn('gain',c)
    def test_no_mutation_outside_resized(self):
        fixture(self.path,SOURCE.replace('    gain.setBounds(44, 100, 132, 160);','')+'\nvoid TestEditor::other() { gain.setBounds(44, 100, 132, 160); }');p,e,c=self.get();self.assertNotIn('gain',c)
    def test_integer_parser(self):
        self.assertEqual(integer_expr('-7 / 3',{}),-2)
        for expr in ['1/0','2147483647+1','1.5','2**3','1_0','0x10','01','foo()','__width','a++','7//2','(1,2)','__import__(x)']:
            with self.subTest(expr=expr):self.assertRaises(ValueError,integer_expr,expr,{'__width':1})
    def test_multi_editor_export(self):
        with zipfile.ZipFile(self.path,'a') as z:
            z.writestr('Other/',b'');z.writestr('Other/PluginEditor.cpp',SOURCE);z.writestr('Other/DSP.cpp','double process(double x) {return x*2;}')
        project=inspect_zip(self.path);self.assertEqual(len(project.editors),2);changes={}
        for i,e in enumerate(project.editors):
            changes[i]={c['symbol']:c['rect'][:] for c in e['controls']};changes[i]['gain'][0]+=5
        dest=self.root/'multi.zip';export_sources(project,changes,dest);reopened=inspect_zip(dest)
        for i,e in enumerate(reopened.editors):self.assertEqual(next(c for c in e['controls'] if c['symbol']=='gain')['rect'],changes[i]['gain'])
        with zipfile.ZipFile(self.path) as old,zipfile.ZipFile(dest) as new:
            for n in old.namelist():
                if not n.endswith('PluginEditor.cpp'):self.assertEqual(old.read(n),new.read(n))
        self.assertRaises(FileExistsError,export_sources,project,changes,dest)
    def test_nonliteral_binding_abstains(self):
        fixture(self.path,DYNAMIC.replace('"gain.db", gain','name, gain'));p,e,c=self.get();self.assertIsNone(c['gain']['binding'])
if __name__=='__main__':unittest.main(verbosity=2)
