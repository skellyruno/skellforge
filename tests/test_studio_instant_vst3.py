import tempfile
from pathlib import Path
import unittest
from skellforge.studio_workbench import Session
from skellforge.studio_instant_vst3 import graph_contract,strip_commas,verify_kit,check_metadata
class Contract(unittest.TestCase):
    def test_separate_identity_and_same_state(self):
        s=Session('Build a plugin with EQ, compressor and saturation')
        s.set(next(iter(s.values)),.87)
        m,spec,pack=graph_contract(s)
        self.assertEqual(spec['product_uuid'],s.spec['product_uuid'])
        self.assertNotEqual(m['processor_fuid'],s.manifest['processor_fuid'])
        self.assertEqual(m['host_state_fingerprint'],s.manifest['host_state_fingerprint'])
        self.assertEqual(pack[32:48].hex().upper(),m['processor_fuid'])
        self.assertEqual(pack[64:96].hex(),s.manifest['host_state_fingerprint'])
        self.assertEqual(graph_contract(s),(m,spec,pack))
        with self.assertRaises(ValueError):graph_contract(Session('Build a vocal suite'))
    def test_metadata_and_missing_kit(self):
        self.assertEqual(strip_commas('{"a": [1,], "b": ",}",}'),'{"a": [1], "b": ",}"}')
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):verify_kit(Path(tmp))

    def test_metadata_rejects_empty_bundle_and_swapped_class_ids(self):
        m,_,_=graph_contract(Session('Build a plugin with EQ'))
        name='Skell Forge Test Instant DEV'
        doc={'Name':name,'Version':'0.1.0','Classes':[
            {'Category':'Audio Module Class','CID':m['processor_fuid'],'Name':name},
            {'Category':'Component Controller Class','CID':m['controller_fuid'],'Name':name+' Edit'}]}
        check_metadata(doc,name,m)
        doc['Name']=''
        with self.assertRaises(ValueError):check_metadata(doc,name,m)
        doc['Name']=name
        doc['Classes'][0]['CID'],doc['Classes'][1]['CID']=doc['Classes'][1]['CID'],doc['Classes'][0]['CID']
        with self.assertRaises(ValueError):check_metadata(doc,name,m)
