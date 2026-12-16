import unittest, sys, struct, zlib
from unittest.mock import patch
from skellforge import tk_asset_preview as t, quick4_asset_preview as q
class TkAssets(unittest.TestCase):
 def test_no_pillow_and_geometry(self):
    with patch.dict(sys.modules,{'PIL':None}):
      _,_,_,r=t.prepare('examples/asset_demo.zip');self.assertFalse(r['native_capture']);self.assertEqual(r['dimensions'],[1192,420]);self.assertEqual(len(r['controls']),12)
    _,p=q.render_zip('examples/asset_demo.zip');self.assertEqual([(v['id'],v['rect'],v.get('frame')) for v in r['controls']],[(v['id'],v['rect'],v.get('frame')) for v in p['controls']])
 def test_png_rejects(self):
    from pathlib import Path
    raw=Path('demo_assets/face.png').read_bytes();self.assertEqual(t.png_rgb(raw)[1],(3576,990));self.assertRaises(ValueError,t.png_rgb,raw[:-1]);self.assertRaises(ValueError,t.png_rgb,raw[:40]+bytes([raw[40]^1])+raw[41:])
