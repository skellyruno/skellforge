"""Prompt Studio workbench. Local source, qualification, A/B and explicit export.

No arbitrary binary imports or user source execution. Native export accepts
only the exact previously qualified package, matching the generated contract.
"""
from __future__ import annotations
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import uuid
import wave
import zipfile
from .factory_live_prompt import compile_prompt
from .factory_qualify import qualify,worker_python,run_hidden
from .factory_instant import descriptor,BIND
from .factory_instant_pack import encode as encode_instant

VOCAL_PRODUCT='3a54ce13-c271-42ca-b50e-5b9a623309c3'
VOCAL_ARCHIVE_SHA='4aaa9d2cab853336ce5ec8b5cdc5320f5f0e9bf1a36c92601122b71f7fd0ddc8'

def sha(data):return hashlib.sha256(data).hexdigest()
def encode(obj):return json.dumps(obj,indent=2,allow_nan=False).encode()+b'\n'

class Session:
    def __init__(self,prompt,product=None):
        self.prompt=prompt
        self.files,self.manifest,self.spec=compile_prompt(prompt,product or str(uuid.uuid4()))
        self.values={p['id']:p['normalized_default'] for p in self.manifest['parameters']}
        self.build_dir=None;self.report=None
    def set(self,id,value):
        if id not in self.values or type(value) not in (float,int) or not math.isfinite(value) or not 0<=value<=1:
            raise ValueError('Invalid normalized control')
        self.values[id]=float(value)
    def preset(self):
        return bytes.fromhex(self.manifest['host_state_fingerprint'])+struct.pack(
            '<'+'d'*len(self.values),*(self.values[p['id']] for p in self.manifest['parameters']))
    def build(self,destination,compiler='auto'):
        destination=Path(destination).resolve()
        report=qualify(self.prompt,self.spec['product_uuid'],destination,compiler)
        actual=json.loads((destination/'manifest.json').read_text())
        if actual['host_state_fingerprint']!=self.manifest['host_state_fingerprint']:
            raise RuntimeError('Built parameter contract differs')
        self.build_dir=destination;self.report=report
        return report
    def binary(self):
        if self.build_dir is None or not self.report:raise ValueError('Build and qualify this project first')
        p=self.build_dir/self.report.get('binary_name','graph.so')
        if sha(p.read_bytes())!=self.report['candidates'][self.report['selected']]['binary_sha256']:
            raise ValueError('Qualified binary changed')
        return p
    @classmethod
    def open(cls,path):
        """Reconstruct reviewed source only. Never execute a binary from ZIP."""
        path=Path(path)
        if path.stat().st_size>20_000_000:raise ValueError('Studio archive too large')
        with zipfile.ZipFile(path) as z:
            names=z.namelist()
            if len(names)!=len(set(names)):raise ValueError('Duplicate archive entry')
            def read(name,limit):
                if z.getinfo(name).file_size>limit:raise ValueError('Oversize project field')
                return z.read(name)
            data=json.loads(read('studio-session.json',16384))
            if set(data)!={'schema','prompt','product_uuid','fingerprint'} or data['schema']!=1:
                raise ValueError('Unsupported Studio project')
            session=cls(data['prompt'],data['product_uuid'])
            if (session.spec!=json.loads(read('project.json',65536)) or
                session.manifest['host_state_fingerprint']!=data['fingerprint']):
                raise ValueError('Project contract changed; explicit migration required')
            preset=read('studio.forgepreset',544)
            if len(preset)!=len(session.preset()) or preset[:32]!=session.preset()[:32]:
                raise ValueError('Preset contract mismatch')
            vals=struct.unpack('<'+'d'*len(session.values),preset[32:])
            for id,value in zip(session.values,vals):session.set(id,value)
        return session

    def export_instant(self,path):
        data=encode_instant(self.manifest,self.values)
        with Path(path).open('xb') as f:f.write(data)
        return Path(path)
    def export(self,path):
        # Exclusive new archive, no arbitrary files, recordings or compiler logs.
        path=Path(path)
        contents={**{k:v.encode() for k,v in self.files.items()},
                  'manifest.json':encode(self.manifest),'project.json':encode(self.spec),
                  'studio.forgepreset':self.preset(),
                  'studio-session.json':encode({'schema':1,'prompt':self.prompt,'product_uuid':self.spec['product_uuid'],
                                               'fingerprint':self.manifest['host_state_fingerprint']})}
        if 1<=len(self.spec['chain'])<=6 and all(n['source']=='original-live' for n in self.spec['chain']):
            contents['instant.skellgraph']=encode_instant(self.manifest,self.values)
        if self.report:
            binary=self.binary()
            contents['qualification.json']=encode(self.report)
            contents['qualified/'+binary.name]=binary.read_bytes()
            compiled=json.loads((self.build_dir/'manifest.json').read_text())
            contents['qualified/manifest.json']=encode(compiled)
            # Retain the actual selected sources, not just the unfused reference.
            for source in self.build_dir.glob('*.cpp'):
                contents['qualified/'+source.name]=source.read_bytes()
        with zipfile.ZipFile(path,'x',zipfile.ZIP_DEFLATED) as z:
            for name,data in contents.items():z.writestr(name,data)
        return path
    def export_native(self,source,destination):
        if self.spec['product_uuid']!=VOCAL_PRODUCT:raise ValueError('Select the verified vocal recipe first')
        source=Path(source);destination=Path(destination)
        if source.stat().st_size>2_000_000:raise ValueError('Unexpected package size')
        data=source.read_bytes()
        if sha(data)!=VOCAL_ARCHIVE_SHA:raise ValueError('Not the exact qualified Live vocal suite archive')
        import io
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            manifest=json.loads(z.read('generated-contract.json'))
            for key in ('product_uuid','processor_fuid','controller_fuid','host_state_fingerprint'):
                if manifest[key]!=self.manifest[key]:raise ValueError('Native package does not match project')
            if [p['id'] for p in manifest['parameters']]!=list(self.values):
                raise ValueError('Native parameter contract mismatch')
        with destination.open('xb') as f:f.write(data)
        return destination

AUDITION=r'''
import ctypes as c,json,math,struct,sys,wave
from pathlib import Path
binary,destination,params,input_file=sys.argv[1:]
params=json.loads(params);dest=Path(destination)
rate=48000
if input_file:
    with wave.open(input_file,'rb') as w:
        rate=w.getframerate();channels=w.getnchannels();n=w.getnframes()
        if rate not in (44100,48000,96000,192000) or channels not in (1,2) or w.getsampwidth()!=2 or not 1<=n<=rate*10:
            raise ValueError('Use mono/stereo PCM16 WAV, supported sample rate, up to 10 seconds')
        data=struct.unpack('<'+'h'*(n*channels),w.readframes(n))
        l=[data[i*channels]/32768. for i in range(n)]
        r=[data[i*channels+channels-1]/32768. for i in range(n)]
else:
    n=rate*2
    l=[(.10+.30*(.5+.5*math.sin(i*2*math.pi*3/rate)))*math.sin(i*2*math.pi*217/rate) for i in range(n)]
    r=[.7*x for x in l]
class Event(c.Structure):_fields_=[('offset',c.c_uint32),('id',c.c_uint32),('value',c.c_double)]
d=c.CDLL(binary);d.forge_host_create.argtypes=[c.c_double,c.c_size_t];d.forge_host_create.restype=c.c_void_p
d.forge_host_destroy.argtypes=[c.c_void_p];d.forge_host_destroy.restype=None
P=c.POINTER(c.c_double);fn=d.forge_host_process64
fn.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t,c.POINTER(Event),c.c_uint];fn.restype=c.c_int
h=d.forge_host_create(rate,256)
if not h:raise RuntimeError('Prepare failed')
wetL=[];wetR=[]
try:
    e=(Event*len(params))(*[Event(0,int(k),v) for k,v in params.items()])
    for i in range(0,n,256):
        count=min(256,n-i);T=c.c_double*count
        a,b=T(*l[i:i+count]),T(*r[i:i+count]);x,y=T(),T()
        if fn(h,(P*2)(a,b),(P*2)(x,y),count,e if i==0 else None,len(e) if i==0 else 0)!=1:
            raise RuntimeError('Audio render failed')
        wetL.extend(x);wetR.extend(y)
finally:d.forge_host_destroy(h)
if not all(math.isfinite(x) for x in wetL+wetR):raise RuntimeError('Nonfinite audio')
def metrics(a,b):
    return {'rms':math.sqrt(sum(x*x for x in a+b)/(2*n)),'peak':max(map(abs,a+b)),
            'clipped_samples':sum(abs(x)>32767/32768 for x in a+b)}
def save(name,a,b):
    with wave.open(str(dest/name),'wb') as w:
        w.setparams((2,2,rate,n,'NONE','not compressed'))
        w.writeframes(b''.join(struct.pack('<hh',*(max(-32768,min(32767,round(v*32768))) for v in (x,y))) for x,y in zip(a,b)))
save('dry.wav',l,r);save('wet.wav',wetL,wetR)
print(json.dumps({'rate':rate,'frames':n,'dry':metrics(l,r),'wet':metrics(wetL,wetR),
                  'difference_rms':math.sqrt(sum((x-y)**2 for x,y in zip(l+r,wetL+wetR))/(2*n)),
                  'source':'local WAV' if input_file else 'synthetic tone','listening_verified':False}))
'''
def audition(session,destination,input_file=None,*,values=None,instant=False):
    # Only a binary built by this live session and still matching its digest.
    from .factory_signal_plugin import SignalSession
    from .factory_unified_product import Product
    unified=isinstance(session,Product)
    signal=isinstance(session,SignalSession)
    graph=None
    if unified:
        binary=Path(__file__).resolve().parents[2]/'runtime'/'forge-unified.dll'
        if not binary.is_file():raise ValueError('Bundled Unified runtime unavailable')
        graph=session.capsule().hex()
    elif signal:
        binary=Path(__file__).resolve().parents[2]/'runtime'/'forge-signal.dll'
        if not binary.is_file():raise ValueError('Bundled signal runtime unavailable')
        graph=session.capsule().hex()
    elif instant:
        binary=Path(__file__).resolve().parents[2]/'runtime'/'forge-instant.dll'
        if not binary.is_file():raise ValueError('Bundled instant runtime unavailable')
        graph=descriptor(session.manifest)
    else:binary=session.binary()
    snapshot=dict(session.values) if values is None else dict(values)
    if set(snapshot)!=set(session.values) or any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1 for v in snapshot.values()):
        raise ValueError('Invalid audition snapshot')
    dest=Path(destination).resolve();dest.mkdir()
    script=AUDITION
    if unified:
        script=script.replace('binary,destination,params,input_file=sys.argv[1:]','binary,destination,params,input_file,graph=sys.argv[1:]')
        script=script.replace('d.forge_host_create.argtypes=[c.c_double,c.c_size_t];d.forge_host_create.restype=c.c_void_p','d.forge_product_create.argtypes=[c.c_double,c.c_uint,c.c_void_p,c.c_size_t];d.forge_product_create.restype=c.c_void_p')
        script=script.replace('h=d.forge_host_create(rate,256)','blob=bytes.fromhex(graph);h=d.forge_product_create(rate,256,blob,len(blob))')
        script=script.replace('forge_host_destroy','forge_product_destroy').replace('forge_host_process64','forge_product_process64')
        # Align the wet render using actual native latency, padding the input
        # with zeros and retaining precisely the original dry length.
        script=script.replace('    for i in range(0,n,256):',"    d.forge_product_latency.argtypes=[c.c_void_p];d.forge_product_latency.restype=c.c_uint\n    latency=d.forge_product_latency(h)\n    if latency>16384:raise RuntimeError('Unsupported Unified latency')\n    l.extend([0.]*latency);r.extend([0.]*latency)\n    for i in range(0,n+latency,256):")
        script=script.replace('count=min(256,n-i);','count=min(256,n+latency-i);')
        script=script.replace('finally:d.forge_product_destroy(h)','finally:d.forge_product_destroy(h)\nl=l[:n];r=r[:n];wetL=wetL[latency:latency+n];wetR=wetR[latency:latency+n]')
        script=script.replace("'source':'local WAV'", "'latency_samples':latency,'latency_compensated':True,'tail_retained':False,'source':'local WAV'")
    elif signal:
        script=script.replace('binary,destination,params,input_file=sys.argv[1:]','binary,destination,params,input_file,graph=sys.argv[1:]')
        script=script.replace('d.forge_host_create.argtypes=[c.c_double,c.c_size_t];d.forge_host_create.restype=c.c_void_p','d.forge_signal_capsule_create.argtypes=[c.c_double,c.c_size_t,c.c_void_p,c.c_size_t];d.forge_signal_capsule_create.restype=c.c_void_p')
        script=script.replace('h=d.forge_host_create(rate,256)','blob=bytes.fromhex(graph);h=d.forge_signal_capsule_create(rate,256,blob,len(blob))')
        script=script.replace('forge_host_destroy','forge_signal_capsule_destroy').replace('forge_host_process64','forge_signal_capsule_process64')
    elif instant:
        script=BIND+'\n'+script.replace('binary,destination,params,input_file=sys.argv[1:]','binary,destination,params,input_file,graph=sys.argv[1:]')
        script=script.replace("d.forge_host_create.argtypes=[c.c_double,c.c_size_t];d.forge_host_create.restype=c.c_void_p","")
        script=script.replace('h=d.forge_host_create(rate,256)','h=prepare_instant(d,rate,256,json.loads(graph))')
        script=script.replace('forge_host_destroy','forge_instant_destroy').replace('forge_host_process64','forge_instant_process64')
    try:
        r=run_hidden([worker_python(),'-I','-c',script,str(binary),str(dest),
                          json.dumps(snapshot),str(Path(input_file).resolve()) if input_file else '']+([graph] if signal or unified else [json.dumps(graph)] if instant else []),
                          capture_output=True,text=True,timeout=45)
        if r.returncode:raise RuntimeError(r.stderr[-3000:])
        result=json.loads(r.stdout)
        result['runtime']='bundled-unified' if unified else 'bundled-signal' if signal else 'bundled-instant' if instant else 'qualified-generated'
        (dest/'ab-report.json').write_bytes(encode(result))
        return result
    except Exception:
        # Never pretend a partial output is a completed audition.
        (dest/'FAILED.txt').write_text('Render failed; do not use partial audio.',encoding='utf-8')
        raise
