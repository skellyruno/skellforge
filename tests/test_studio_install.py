import hashlib,json
from pathlib import Path
import tempfile
import unittest
from skellforge.studio_install import install_to

class Installer(unittest.TestCase):
    def test_verified_versioned_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);src=root/'package';src.mkdir()
            files={'SkellForge Studio.exe':b'studio','runtime/python.exe':b'py','runtime/pythonw.exe':b'pyw',
                   'runtime/forge-instant.dll':b'engine','studio_boot.py':b'boot','app/.gitignore.in':b'template'}
            for name,data in files.items():
                p=src/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
            m={k:hashlib.sha256(v).hexdigest() for k,v in files.items()}
            (src/'package-sha256.json').write_text(json.dumps(m))
            a=install_to(src,root/'versions')
            self.assertEqual((a/'app/.gitignore.in').read_bytes(),b'template')
            self.assertEqual(install_to(src,root/'versions'),a)
            (src/'runtime/forge-instant.dll').write_bytes(b'changed')
            with self.assertRaises(ValueError):install_to(src,root/'versions')
            self.assertEqual((a/'runtime/forge-instant.dll').read_bytes(),b'engine')
            m['../escape']='0'*64;(src/'package-sha256.json').write_text(json.dumps(m))
            with self.assertRaises(ValueError):install_to(src,root/'versions')
