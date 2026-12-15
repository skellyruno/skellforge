import sys, tempfile, unittest, zipfile, struct, zlib, copy, json, stat
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'forge'))
from skellforge.studio_zip_import import inspect_zip,make_diff,save_design,archive_sha,validate_edits,mask,export_source
SOURCE='''#include "PluginEditor.h"
TestEditor::TestEditor() {
    setSize(640, 360);
    addAndMakeVisible(gain);
    addAndMakeVisible(wet);
    addAndMakeVisible(bypass);
    addAndMakeVisible(title);
    addAndMakeVisible(ambiguous);
    gain.setSliderStyle(juce::Slider::RotaryHorizontalVerticalDrag);
    // fake.setBounds(1,2,3,4);
    const auto text = "gain.setBounds(1,2,3,4)";
}
void TestEditor::resized() {
    gain.setBounds(44, 100, 132, 160);
    wet.setBounds(220, 96, 105, 172);
    bypass.setBounds(380, 132, 150, 54);
    title.setBounds(30, 22, 580, 42);
    ambiguous.setBounds(1, 2, 3, 4);
    ambiguous.setBounds(getLocalBounds());
}
'''
HEADER='''juce::Slider gain; juce::Slider wet; juce::TextButton bypass; juce::Label title; juce::Slider ambiguous;'''
def png(w=200,h=100):
    def chunk(tag,b):return struct.pack('>I',len(b))+tag+b+struct.pack('>I',zlib.crc32(tag+b)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\0'+b'\x19\x30\x20'*w)*h))+chunk(b'IEND',b'')
def fixture(p,source=SOURCE):
    with zipfile.ZipFile(p,'w') as z:
        z.writestr('Demo/Source/PluginEditor.cpp',source);z.writestr('Demo/Source/PluginEditor.h',HEADER);z.writestr('Demo/screenshots/preview.png',png());z.writestr('Demo/assets/face.png',png());z.writestr('Demo/build.py','raise RuntimeError("NEVER EXECUTE")')
    return p
class ImportTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.p=fixture(self.root/'source.zip')
    def tearDown(self):self.tmp.cleanup()
    def test_geometry_and_provenance(self):
        p=inspect_zip(self.p);e=p.editors[0];self.assertEqual((e['width'],e['height']),(640,360));self.assertEqual({c['symbol']:c['kind'] for c in e['controls']},{'gain':'knob','wet':'fader','bypass':'button','title':'label'});self.assertIn('ambiguous',e['skipped']);self.assertEqual(len(p.images),2);self.assertEqual(p.image('Demo/screenshots/preview.png'),png());self.assertEqual(p.digest,archive_sha(self.p))
    def test_edit_diff_only(self):
        p=inspect_zip(self.p);r={c['symbol']:c['rect'][:] for c in p.editors[0]['controls']};r['gain']=[56,102,144,150];d=make_diff(p,0,r);self.assertIn('+    gain.setBounds(56, 102, 144, 150);',d);self.assertNotIn('+    wet',d);dest=self.root/'edit.zip';save_design(p,0,r,dest)
        with zipfile.ZipFile(dest) as z:self.assertEqual(json.loads(z.read('design.json'))['rects']['gain'],r['gain']);self.assertEqual(z.read('geometry-review.diff').decode(),d)
        self.assertEqual(p.digest,archive_sha(self.p));self.assertRaises(FileExistsError,save_design,p,0,r,dest)
    def test_edited_source_copy(self):
        project=inspect_zip(self.p);r={c['symbol']:c['rect'][:] for c in project.editors[0]['controls']};r['gain']=[60,110,120,150];dest=self.root/'edited.zip';export_source(project,0,r,dest)
        with zipfile.ZipFile(self.p) as before,zipfile.ZipFile(dest) as after:
            self.assertEqual(before.namelist(),after.namelist());self.assertIsNone(after.testzip())
            for name in before.namelist():
                if name.endswith('PluginEditor.cpp'):self.assertEqual(after.read(name).decode(),SOURCE.replace('gain.setBounds(44, 100, 132, 160)','gain.setBounds(60, 110, 120, 150)'))
                else:self.assertEqual(before.read(name),after.read(name))
        self.assertEqual(project.digest,archive_sha(self.p));self.assertEqual(inspect_zip(dest).editors[0]['controls'][0]['rect'],r['gain']);self.assertRaises(FileExistsError,export_source,project,0,r,dest)
    def test_bad_edits_and_changed_source(self):
        p=inspect_zip(self.p);r={c['symbol']:c['rect'][:] for c in p.editors[0]['controls']};bad=copy.deepcopy(r);bad['gain'][0]=-1;self.assertRaises(ValueError,validate_edits,p.editors[0],bad);bad=copy.deepcopy(r);bad['gain'][2]=640;self.assertRaises(ValueError,validate_edits,p.editors[0],bad);fixture(self.p,SOURCE+'\n');self.assertRaises(ValueError,make_diff,p,0,r)
    def test_zip_path_escape_duplicates_symlink_encrypted(self):
        for name in ('../evil.cpp','/root.cpp','C:/root.cpp','a\\b.cpp','a/./b.cpp','a./b.cpp'):
            with self.subTest(name=name):
                with zipfile.ZipFile(self.p,'w') as z:z.writestr(name,'x')
                self.assertRaises(ValueError,inspect_zip,self.p)
        with zipfile.ZipFile(self.p,'w') as z:z.writestr('A.cpp','x');z.writestr('a.cpp','y')
        self.assertRaises(ValueError,inspect_zip,self.p)
        with zipfile.ZipFile(self.p,'w') as z:
            i=zipfile.ZipInfo('linked.cpp');i.create_system=3;i.external_attr=(stat.S_IFLNK|0o777)<<16;z.writestr(i,'/etc/passwd')
        self.assertRaises(ValueError,inspect_zip,self.p)
    def test_compression_bomb(self):
        with zipfile.ZipFile(self.p,'w',zipfile.ZIP_DEFLATED) as z:z.writestr('huge.cpp',b'0'*(2*1024*1024))
        self.assertRaises(ValueError,inspect_zip,self.p)
    def test_dynamic_and_comment_only_not_fabricated(self):
        with zipfile.ZipFile(self.p,'w') as z:z.writestr('PluginEditor.cpp','// setSize(640,360);\n// gain.setBounds(10,10,80,80);\nvoid resized(){gain.setBounds(getLocalBounds());}')
        self.assertEqual(inspect_zip(self.p).editors,[])
    def test_no_literal_bounds_inside_raw_string(self):
        text='const char* s=R"delim(gain.setBounds(1,2,3,4); addAndMakeVisible(gain);)delim";'
        self.assertNotIn('setBounds',mask(text))
    def test_overlarge_png_skipped(self):
        with zipfile.ZipFile(self.p,'w') as z:z.writestr('huge.png',png(4096,2048))
        self.assertEqual(inspect_zip(self.p).images,[])
    def test_no_source_execution(self):
        sentinel=self.root/'executed';code=f'from pathlib import Path\nPath({str(sentinel)!r}).touch()'
        with zipfile.ZipFile(self.p,'a') as z:z.writestr('setup.py',code)
        inspect_zip(self.p);self.assertFalse(sentinel.exists())
if __name__=='__main__':unittest.main(verbosity=2)
