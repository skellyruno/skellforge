"""Local append-only evidence archive for spectral discovery.

Stores reproducible equation descriptors and sample hashes, never recordings.
One writer per directory; no trust in historical scores for current ranking.
Historical records are research evidence, not release approval.
"""
from __future__ import annotations
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import tempfile
import uuid

def input_digest(samples):
    h=hashlib.sha256()
    for v in samples:h.update(struct.pack('<d',0. if v==0 else v))
    return h.hexdigest()

def target_digest(rate,x,y):
    return hashlib.sha256(struct.pack('<d',rate)+bytes.fromhex(input_digest(x))
                          +bytes.fromhex(input_digest(y))).hexdigest()

def _hex(s):
    return isinstance(s,str) and len(s)==64 and all(c in '0123456789abcdef' for c in s)

class DiscoveryMemory:
    """Explicit opt-in directory; bounded read; failed searches remain evidence."""
    def __init__(self,folder):
        self.folder=Path(folder)
        self.folder.mkdir(parents=True,exist_ok=True)
    def records(self):
        paths=sorted(self.folder.glob('run-*.json'))
        if len(paths)>512:raise ValueError('Archive limit exceeded; curate before continuing')
        result=[]
        for p in paths:
            if p.is_symlink() or not p.is_file() or p.stat().st_size>262144:
                raise ValueError('Invalid discovery archive entry')
            raw=json.loads(p.read_text(encoding='utf-8'))
            if (not isinstance(raw,dict) or raw.get('version')!=1 or raw.get('domain')!='spectral'
                or not isinstance(raw.get('goals'),list) or not 1<=len(raw['goals'])<=3
                or any(g not in ('rumble','mud','harsh','sibilance','quiet') for g in raw['goals'])
                or len(set(raw['goals']))!=len(raw['goals'])
                or type(raw.get('promoted'))!=bool or not isinstance(raw.get('winner'),dict)):
                raise ValueError('Invalid discovery archive schema')
            for key in ('train_inputs','holdout_inputs','train_fixtures','holdout_fixtures'):
                v=raw.get(key)
                if not isinstance(v,list) or not 1<=len(v)<=4 or not all(_hex(s) for s in v):
                    raise ValueError('Invalid archive hashes')
            for key in ('baseline_errors','candidate_errors'):
                v=raw.get(key)
                if not isinstance(v,list) or len(v)!=len(raw['holdout_inputs']) or any(
                    type(a) not in (float,int) or not math.isfinite(a) or a<0 for a in v):
                    raise ValueError('Invalid archive errors')
            if raw['promoted'] and not (max(raw['candidate_errors'])<.95*max(raw['baseline_errors'])
                    and all(b<=a+1e-9 for a,b in zip(raw['baseline_errors'],raw['candidate_errors']))):
                raise ValueError('Invalid historical promotion')
            result.append(raw)
        return result
    def prepare(self,goals,train,holdout):
        records=self.records()
        ti=[input_digest(x) for _,x,_ in train];hi=[input_digest(x) for _,x,_ in holdout]
        prior={s for r in records for key in ('train_inputs','holdout_inputs') for s in r[key]}
        if prior.intersection(hi):raise ValueError('Holdout audio previously used in discovery archive')
        context={'train_inputs':ti,'holdout_inputs':hi,
                 'train_fixtures':[target_digest(*f) for f in train],
                 'holdout_fixtures':[target_digest(*f) for f in holdout]}
        # Preserve provenance; historical scores do not rank new audio.
        candidates=[];seen=set()
        for r in records:
            if r['goals']==list(goals) and r['promoted']:
                row=r['winner'];key=row.get('sha256')
                if not _hex(key):raise ValueError('Invalid learned capsule hash')
                if key not in seen:
                    seen.add(key);candidates.append(row)
        if len(candidates)>32:raise ValueError('Too many compatible winners; curate archive')
        return context,candidates
    def append(self,context,report):
        record={'version':1,'domain':'spectral','goals':list(report['goals']),**context,
                'promoted':report['promoted'],'winner':report['accepted'],
                'baseline_errors':report['baseline_holdout_errors'],
                'candidate_errors':report['candidate_holdout_errors'],
                'candidate_count':report['candidate_count'],'release_qualified':False}
        data=json.dumps(record,sort_keys=True,separators=(',',':'),allow_nan=False)
        if len(data.encode('utf-8'))>262144:raise ValueError('Archive entry too large')
        if len(list(self.folder.glob('run-*.json')))>=512:raise ValueError('Archive full')
        # Unique destination and atomic publication, no overwrite of previous runs.
        fd,temp=tempfile.mkstemp(prefix='.pending-',dir=self.folder)
        try:
            with os.fdopen(fd,'w',encoding='utf-8') as f:
                f.write(data);f.flush();os.fsync(f.fileno())
            dest=self.folder/('run-'+uuid.uuid4().hex+'.json')
            os.replace(temp,dest)
            return dest.name
        finally:
            if os.path.exists(temp):os.unlink(temp)
