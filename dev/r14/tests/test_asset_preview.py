import unittest,copy,io,json,tempfile,zipfile
from pathlib import Path
from PIL import Image,ImageDraw
from skellforge.quick4_asset_preview import composite,render_zip,load_json,digest

def png(im):
    b=io.BytesIO();im.save(b,format='PNG');return b.getvalue()
def fixture():
    c={'canvas':{'width':180,'face_height':100,'header_height':20,'footer_height':20,'scale':3},'knobs_atlas':{'frames':4,'cols':2,'frame_size':16},'parameters':[{'id':'gain','x':50,'y':50,'size':24,'min':0,'max':1,'default':.5,'start':0,'end':270}]}
    face=png(Image.new('RGB',(540,300),(10,20,30)));atlas=Image.new('RGBA',(32,32));d=ImageDraw.Draw(atlas)
    for i,col in enumerate(['red','green','blue','yellow']):x=i%2*16;y=i//2*16;d.rectangle((x,y,x+15,y+15),fill=col)
    return c,face,png(atlas)
class Composite(unittest.TestCase):
    def test_frames_and_exact_pixels(self):
        c,f,k=fixture();raw,r=composite(c,f,k);self.assertFalse(r['native_capture']);self.assertEqual(r['controls'][0]['frame'],2);self.assertEqual(Image.open(io.BytesIO(raw)).getpixel((50,70)),(0,0,255));self.assertEqual(Image.open(io.BytesIO(raw)).getpixel((0,40)),(10,20,30));self.assertEqual(r['face_sha256'],digest(f));self.assertEqual(composite(c,f,k),(raw,r))
        raw,r=composite(c,f,k,{'gain':1});self.assertEqual(r['controls'][0]['frame'],3);self.assertEqual(Image.open(io.BytesIO(raw)).getpixel((50,70)),(255,255,0))
    def test_reject_bad_inputs(self):
        c,f,k=fixture()
        for key,value in [('default',float('nan')),('size',0),('x',0),('min',1)]:
            bad=copy.deepcopy(c);bad['parameters'][0][key]=value
            with self.assertRaises(ValueError):composite(bad,f,k)
        self.assertRaises(ValueError,composite,c,f,k,{'unknown':.2});self.assertRaises(ValueError,composite,c,k,f);self.assertRaises(ValueError,load_json,b'{"a":1,"a":2}')
    def test_archive_no_mutation_and_reject_paths(self):
        c,f,k=fixture()
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'x.zip'
            with zipfile.ZipFile(path,'w') as z:
                for name,raw in [('presets.json',json.dumps(c)),('face.png',f),('knobs.png',k)]:z.writestr('X/Resources/'+name,raw)
                z.writestr('never_execute.py','raise RuntimeError("must not execute")')
            before=path.read_bytes();raw,r=render_zip(path);self.assertEqual(path.read_bytes(),before);self.assertEqual(r['source_zip_sha256'],digest(before))
            with zipfile.ZipFile(path,'a') as z:z.writestr('../escape','x')
            self.assertRaises(ValueError,render_zip,path)
    def test_toggle_value(self):
        c,f,k=fixture();c['parameters'].append({'id':'power','x':110,'y':50,'size':16,'toggle':True,'default':0})
        a,r=composite(c,f,k);b,s=composite(c,f,k,{'power':1});self.assertNotEqual(a,b);self.assertEqual(r['controls'][1]['value'],0);self.assertEqual(s['controls'][1]['value'],1)
    def test_pixel_comparison(self):
        from skellforge.quick4_compare import compare
        c,f,k=fixture();a,m=composite(c,f,k);b,_=composite(c,f,k,{'gain':1});_,report=compare(a,m,b,'asset-composite');self.assertGreater(report['global']['changed_pixels'],0);self.assertGreater(report['controls'][0]['changed_pixels'],0);self.assertFalse(report['native_capture_verified']);self.assertEqual(compare(a,m,a)[1]['global']['changed_pixels'],0)
        with self.assertRaises(ValueError):compare(b,m,a)
        with self.assertRaises(ValueError):compare(a,m,png(Image.new('RGB',(1,1))))
