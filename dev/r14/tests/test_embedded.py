import unittest, tempfile,zipfile,json
from pathlib import Path
from test_asset_preview import fixture
from skellforge.quick4_asset_preview import render_zip,composite,digest
class Embedded(unittest.TestCase):
    def build(self,path,duplicate=False,bad=False):
        c,face,atlas=fixture();source=[];header=[]
        for i,(symbol,raw) in enumerate([('face_png',face),('knobs_png',atlas)]):
            data=','.join(map(str,raw+b'\0\0'));data=data.replace(',','+1,',1) if bad and i==0 else data
            source.append(f'static const unsigned char temp_binary_data_{i}[] = {{ {data} }};\nconst char* {symbol} = (const char*) temp_binary_data_{i};\n');header.append(f'const int {symbol}Size = {len(raw)};\n')
        with zipfile.ZipFile(path,'w') as z:
            z.writestr('Demo/Resources/presets.json',json.dumps(c));z.writestr('Demo/JuceLibraryCode/BinaryData.cpp',''.join(source));z.writestr('Demo/JuceLibraryCode/BinaryData.h',''.join(header));
            if duplicate:z.writestr('Demo/JuceLibraryCode/BinaryData2.cpp',''.join(source))
        return c,face,atlas
    def test_reconstruct(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/'demo.zip';c,f,k=self.build(path);before=digest(path.read_bytes());raw,r=render_zip(path);self.assertEqual(raw,composite(c,f,k)[0]);self.assertEqual(before,digest(path.read_bytes()));self.assertIn('Demo/JuceLibraryCode/BinaryData.cpp#face_png',r['inputs'])
    def test_ambiguous_and_nonliteral(self):
        with tempfile.TemporaryDirectory() as t:
            for i,kwargs in enumerate([{'duplicate':True},{'bad':True}]):
                path=Path(t)/f'demo{i}.zip';self.build(path,**kwargs)
                with self.assertRaises(ValueError):render_zip(path)
