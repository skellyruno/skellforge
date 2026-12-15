"""Real compiled LUT search, separate tuning and held-out stimuli."""
import hashlib
import json
import math
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest
from skellforge.factory_search import generate,choose,WIDTHS,DETECTORS
from skellforge.factory_lab import generate as baseline
from test_factory_lab import Kernel

LIMIT=2e-5
TUNING_LIMIT=LIMIT*.5  # retain margin for unseen signals/settings

class Contract(unittest.TestCase):
    def test_search_contract(self):
        rows=[{'bits':b,'errors':{'a':1e-4 if b<5 else 1e-6}} for b in WIDTHS]
        self.assertEqual(choose(rows,['a'],LIMIT),5)
        self.assertIsNone(choose(rows,['a'],1e-9))
        with self.assertRaises(ValueError):choose(rows[:-1],['a'],LIMIT)
        with self.assertRaises(ValueError):choose(rows,['a','b'],LIMIT)
        with self.assertRaises(ValueError):generate('peak',True)
        self.assertEqual(generate('peak',6),generate('peak',6))
        self.assertEqual(generate('peak',6)[1]['table_bytes'],22024)

def stimulus(rate,seed):
    rng=random.Random(seed)
    return [(.08+.74*(.5+.5*math.sin(2*math.pi*11*i/rate)))*
            (.7*math.sin(2*math.pi*373*i/rate)+.3*math.sin(2*math.pi*2227*i/rate))
            +rng.uniform(-.025,.025) for i in range(8192)]

def error(a,b):
    return max(abs(x-y) for x,y in zip(a[0]+a[1],b[0]+b[1]))

@unittest.skipUnless(os.name=='posix' and os.environ.get('FORGE_SEARCH_REPORT'),'Dedicated compiled search')
class Compiled(unittest.TestCase):
    def test_search_and_holdout(self):
        compilers=[x for x in ('g++','clang++') if shutil.which(x)]
        self.assertTrue(compilers)
        report={'schema':1,'error_limit':LIMIT,'tuning_limit':TUNING_LIMIT,'selection':'smallest table with 2x tuning margin; fresh holdout required',
                'release_qualified':False,'detectors':[]}
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for detector in DETECTORS:
                rows=[{'bits':b,'table_bytes':generate(detector,b)[1]['table_bytes'],'errors':{},'timings':{}} for b in WIDTHS]
                fixtures=[]
                for compiler in compilers:
                    for k,settings in enumerate(({'threshold':-24.,'ratio':4.},{'threshold':-42.,'ratio':12.},
                                                  {'threshold':-12.,'ratio':2.5,'attack':3.,'release':70.})):
                        name=f'{compiler}-{detector}-{k}'
                        src,_=baseline('compressor',detector,settings)
                        reference=Kernel(src,compiler,root/(name+'-reference'),root)
                        candidates=[Kernel(generate(detector,b,settings)[0],compiler,root/(name+f'-{b}'),root) for b in WIDTHS]
                        rates=(48000,192000) if k==2 else (44100,96000)
                        for rate in rates:
                            key=f'{compiler}:{k}:{rate}';fixtures.append(key)
                            x=stimulus(rate,937 if k==2 else 719+k);right=x[::-1]
                            expected=reference.run(x,right,rate)
                            for row,kernel in zip(rows,candidates):
                                result=kernel.run(x,right,rate,timing=True)
                                row['errors'][key]=error(expected,result)
                                row['timings'][key]=result[2]
                width=choose(rows,fixtures,TUNING_LIMIT)
                heldout=[]
                if width is not None:
                    for compiler in compilers:
                        settings={'threshold':-36.,'ratio':8.,'attack':2.,'release':300.}
                        name=f'{compiler}-{detector}-holdout'
                        ref=Kernel(baseline('compressor',detector,settings)[0],compiler,root/(name+'-ref'),root)
                        candidate=Kernel(generate(detector,width,settings)[0],compiler,root/(name+'-chosen'),root)
                        for rate in (48000,192000):
                            x=stimulus(rate,1387);right=x[::-1]
                            e=error(ref.run(x,right,rate),candidate.run(x,right,rate))
                            heldout.append({'compiler':compiler,'rate':rate,'max_abs_error':e})
                passed=bool(heldout) and max(x['max_abs_error'] for x in heldout)<=LIMIT
                outcome={'detector':detector,'candidates':rows,'selected_bits':width,'holdout':heldout,
                         'research_gate_pass':passed}
                report['detectors'].append(outcome)
                print(detector,'selected bits',width,'held-out',heldout,'passed',passed,flush=True)
        Path(os.environ['FORGE_SEARCH_REPORT']).write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
        self.assertTrue(all(x['research_gate_pass'] for x in report['detectors']))
