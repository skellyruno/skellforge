import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from skellforge.factory_recursive_intelligence import learn_policy,save_policy,load_policy

class Policy(unittest.TestCase):
    def test_outer_gate_and_no_leakage(self):
        def task(i):
            return ('reduce muddiness',[(48000,[i/100]*16,[.2]*16)],[(48000,[(i+1)/100]*16,[.2]*16)])
        calls=[]
        def mock(render,prompt,train,holdout,**kwargs):
            strategy=kwargs['strategy'];value=train[0][1][0];calls.append((strategy,value))
            # Geometry wins development; deliberately loses on outer cohort.
            error=.1 if strategy=='geometry' and value==.01 else .7 if strategy=='geometry' else .4
            return {'baseline_holdout_errors':(1.,),'accepted_holdout_errors':(error,),
                    'refinement_attempts':2,'candidate_count':5,'accepted':{'sha256':'a'*64}}
        with patch('skellforge.factory_recursive_intelligence.discover',side_effect=mock):
            r=learn_policy(None,[task(1)],[task(3)],structural_budget=2)
            self.assertEqual(r['selected_strategy'],'geometry')
            self.assertEqual(r['strategy'],'legacy')
            self.assertFalse(r['promoted'])
            self.assertEqual(calls[-2:],[('legacy',.03),('geometry',.03)])
            self.assertEqual(len(calls),7)
            with self.assertRaises(ValueError):learn_policy(None,[task(1)],[task(1)])
        def win(render,prompt,train,holdout,**kwargs):
            q=mock(render,prompt,train,holdout,**kwargs)
            if kwargs['strategy']=='geometry':q['accepted_holdout_errors']=(.1,)
            return q
        with patch('skellforge.factory_recursive_intelligence.discover',side_effect=win):
            r=learn_policy(None,[task(1)],[task(3)],structural_budget=2)
            self.assertTrue(r['promoted']);self.assertEqual(r['strategy'],'geometry')
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'policy.json';save_policy(p,r)
            self.assertEqual(load_policy(p)['strategy'],'geometry')
            with self.assertRaises(FileExistsError):save_policy(p,r)
            p.write_bytes(p.read_bytes().replace(b'geometry',b'legacy',1))
            with self.assertRaises(ValueError):load_policy(p)
