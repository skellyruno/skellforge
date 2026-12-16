import tempfile,unittest,zipfile,copy
from pathlib import Path
from test_import import SOURCE,fixture
from skellforge.studio_zip_import import inspect_zip,export_source,make_diff,at_size,source_audit,validate_edits
RECT=SOURCE[:SOURCE.index('void TestEditor::resized()')]+'''void TestEditor::resized() {
    auto area = getLocalBounds().reduced(20);
    title.setBounds(area.removeFromTop(44));
    area.removeFromTop(12);
    auto left = area.removeFromLeft(200).reduced(6, 8);
    gain.setBounds(left);
    wet.setBounds(area.removeFromLeft(140).reduced(8));
    bypass.setBounds(area.removeFromTop(54));
}
void TestEditor::audioHelper() { processAudio(); }
'''
class Rectangle(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.path=fixture(self.root/'source.zip',RECT)
    def tearDown(self):self.tmp.cleanup()
    def get(self):
        p=inspect_zip(self.path);return p,{c['symbol']:c for c in p.editors[0]['controls']}
    def test_sequential_geometry(self):
        p,c=self.get();self.assertEqual({k:v['rect'] for k,v in c.items()},{'title':[20,20,600,44],'gain':[26,84,188,248],'wet':[228,84,124,248],'bypass':[360,76,260,54]});self.assertEqual(at_size(c['bypass'],800,450),[360,76,420,54])
    def test_edit_roundtrip_preserves_strip_consumption(self):
        p,c=self.get();r={k:v['rect'][:] for k,v in c.items()};r['wet']=[234,88,118,240];r['gain'][2]+=2
        d=make_diff(p,0,r);self.assertIn('area.removeFromLeft(140).reduced(8).translated(6, 4).withTrimmedRight(6).withTrimmedBottom(8)',d)
        dest=self.root/'new.zip';export_source(p,0,r,dest);new=inspect_zip(dest);a={v['symbol']:v for v in new.editors[0]['controls']};self.assertEqual({k:v['rect'] for k,v in a.items()},r);self.assertEqual(at_size(a['bypass'],800,450),at_size(c['bypass'],800,450));self.assertIn('void TestEditor::audioHelper() { processAudio(); }',zipfile.ZipFile(dest).read('Demo/Source/PluginEditor.cpp').decode())
    def test_unknown_and_const_abstain(self):
        for src in (RECT.replace('auto area =','const auto area ='),RECT.replace('area.removeFromTop(12);','userCode();'),RECT.replace('left);','left.custom());')):
            fixture(self.path,src);p,c=self.get();self.assertEqual(c,{})
    def test_fresh_anchor_protection(self):
        p,c=self.get();r={k:v['rect'][:] for k,v in c.items()};p.editors[0]['controls'][0]['spans']=[[0,3]];dest=self.root/'bad.zip';self.assertRaisesRegex(ValueError,'metadata changed',export_source,p,0,r,dest);self.assertFalse(dest.exists())
    def test_inventory_and_unchanged_audio(self):
        with zipfile.ZipFile(self.path,'a') as z:z.writestr('Demo/Source/PluginProcessor.cpp','void processBlock() {}');z.writestr('Demo/Source/DSP.h','float kernel(float x){return x*x;}')
        p,c=self.get();a=source_audit(p);self.assertEqual(a['file_counts']['likely_audio_source'],2);self.assertEqual(a['file_counts']['build_or_script'],1)
        r={k:v['rect'][:] for k,v in c.items()};r['gain'][0]+=3;dest=self.root/'new.zip';export_source(p,0,r,dest)
        with zipfile.ZipFile(self.path) as z,zipfile.ZipFile(dest) as out:
            for n in z.namelist():
                if not n.endswith('PluginEditor.cpp'):self.assertEqual(z.read(n),out.read(n))
    def test_nonportable_and_parent_alias(self):
        for names in [('AUX.txt',),('a/b?c',),('Source','Source/Editor.cpp')]:
            with zipfile.ZipFile(self.path,'w') as z:
                for name in names:z.writestr(name,b'x')
            self.assertRaises(ValueError,inspect_zip,self.path)
