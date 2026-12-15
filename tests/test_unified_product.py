import ctypes as c
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from skellforge.factory_unified_product import Product,develop,emit
from skellforge.factory_unified_dsp import Stage

class Event(c.Structure):
    _fields_=[('offset',c.c_uint32),('id',c.c_uint32),('value',c.c_double)]

class Contracts(unittest.TestCase):
    def test_project(self):
        p=Product.from_description('spectral: remove rumble; signal: soft clip with drive 2')
        ids=list(p.values);p.set(ids[-1],.25)
        from skellforge.studio_instant_vst3 import graph_contract
        pack=graph_contract(p)[2]
        self.assertEqual(pack[:8],b'SKFGUP01')
        self.assertEqual(pack[96:-4],p.capsule())
        self.assertEqual(int.from_bytes(pack[8:12],'little'),len(pack))
        self.assertEqual(pack[64:96],p.preset()[:32])
        self.assertEqual(len(ids),10)
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'project.zip';p.export(path)
            q=Product.open(path)
            self.assertEqual(p.capsule(),q.capsule())
            self.assertEqual(p.preset(),q.preset())
            with self.assertRaises(FileExistsError):p.export(path)
        q=Product(reversed(p.graph['stages']),p.product)
        self.assertEqual(set(p.values),set(q.values))
        with self.assertRaises(ValueError):q.restore(p.preset())
        previous=p.preset()
        bad=bytearray(previous);struct.pack_into('<d',bad,len(bad)-8,float('nan'))
        with self.assertRaises(ValueError):p.restore(bad)
        self.assertEqual(previous,p.preset())

@unittest.skipUnless(os.environ.get('FORGE_PRODUCT_TEST'),'Native product bridge qualification')
class Native(unittest.TestCase):
    def test_bridge(self):
        if not os.environ.get('FORGE_PRODUCT_WORKER'):
            with tempfile.TemporaryDirectory() as root:
                subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-p','test_unified_product.py','-v'],
                               env=dict(os.environ,FORGE_PRODUCT_WORKER=root),check=True,timeout=180)
            return
        root=Path(os.environ['FORGE_PRODUCT_WORKER']);emit(root/'src')
        subprocess.run(['cmake','-S',str(root/'src'),'-B',str(root/'build')]+
                       (['-A','x64'] if os.name=='nt' else ['-DCMAKE_BUILD_TYPE=Release']),check=True)
        subprocess.run(['cmake','--build',str(root/'build'),'--config','Release'],check=True)
        d=c.CDLL(str(next((root/'build').rglob('forge-unified.dll' if os.name=='nt' else 'libforge-unified.so'))))
        for prefix in ('graph','product'):
            create=getattr(d,'forge_'+prefix+'_create');create.argtypes=[c.c_double,c.c_uint,c.c_void_p,c.c_size_t];create.restype=c.c_void_p
            destroy=getattr(d,'forge_'+prefix+'_destroy');destroy.argtypes=[c.c_void_p];destroy.restype=None
            latency=getattr(d,'forge_'+prefix+'_latency');latency.argtypes=[c.c_void_p];latency.restype=c.c_uint
        for name in ('get_state','set_state'):
            f=getattr(d,'forge_product_'+name);f.argtypes=[c.c_void_p,c.c_void_p,c.c_size_t];f.restype=c.c_int
        d.forge_product_state_size.argtypes=[c.c_void_p];d.forge_product_state_size.restype=c.c_uint
        def render(blob,rate,x):
            P=c.POINTER(c.c_double);f=d.forge_graph_process64
            f.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t];f.restype=c.c_int
            h=d.forge_graph_create(rate,256,blob,len(blob));self.assertTrue(h);out=[]
            try:
                for start in range(0,len(x),256):
                    a=x[start:start+256];A=c.c_double*len(a);l,r,u,v=A(*a),A(),A(),A()
                    self.assertEqual(f(h,(P*2)(l,r),(P*2)(u,v),len(a)),1);out.extend(u)
            finally:d.forge_graph_destroy(h)
            return out
        def fixture(rate,phase):
            x=[];y=[]
            for i in range(8000):
                env=min(1.,i/1024,(7999-i)/1024)
                lo=.25*math.sin(2*math.pi*500*i/rate+phase)*env
                hi=.35*math.sin(2*math.pi*9000*i/rate+.1)*env
                x.append(lo+hi);y.append(math.tanh(2*lo)/math.tanh(2))
            return rate,x,y
        p,q=develop('signal: soft clip with drive 2; spectral: reduce frequencies above 3000 Hz by 48 dB with 500 Hz transition',
                    render,[fixture(48000,.1)],[fixture(44100,.7),fixture(48000,.9)],max_latency_ms=25)
        self.assertTrue(q['promoted'])
        self.assertEqual(p.graph['sha256'],q['accepted']['sha256'])
        blob=p.capsule();pid=next(k for k in p.values if k==p.manifest['parameters'][4]['id'])
        self.assertEqual(p.graph['stages'][0].kind,'spectral')
        def state(h):
            buf=c.create_string_buffer(d.forge_product_state_size(h))
            self.assertEqual(d.forge_product_get_state(h,buf,len(buf)),1);return buf.raw
        cases=0
        for rate in (44100,48000,96000,192000):
            for bits,T in ((32,c.c_float),(64,c.c_double)):
                P=c.POINTER(T);f=getattr(d,'forge_product_process'+str(bits))
                f.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t,c.POINTER(Event),c.c_uint];f.restype=c.c_int
                a=d.forge_product_create(rate,256,blob,len(blob));b=d.forge_product_create(rate,256,blob,len(blob))
                self.assertTrue(a and b)
                try:
                    self.assertEqual(d.forge_product_latency(a),p.manifest['latency_samples'])
                    self.assertEqual(state(a),p.preset())
                    A=T*256;l,r=A(*[.3*math.sin(i*.13) for i in range(256)]),A()
                    u,v,w,z=A(),A(),A(),A()
                    bad=(Event*2)(Event(0,pid,.2),Event(1,pid,float('nan')))
                    self.assertEqual(f(a,(P*2)(l,r),(P*2)(u,v),256,bad,2),0)
                    self.assertEqual(state(a),p.preset())
                    event=Event(111,pid,.25)
                    self.assertEqual(f(a,(P*2)(l,r),(P*2)(u,v),256,c.byref(event),1),1)
                    ptr=lambda a,i:c.cast(c.byref(a,i*c.sizeof(T)),P)
                    for start,end in ((0,111),(111,256)):
                        if start:
                            e=Event(0,pid,.25);self.assertEqual(f(b,None,None,0,c.byref(e),1),1)
                        self.assertEqual(f(b,(P*2)(ptr(l,start),ptr(r,start)),(P*2)(ptr(w,start),ptr(z,start)),end-start,None,0),1)
                    self.assertEqual(bytes(u)+bytes(v),bytes(w)+bytes(z))
                    # Tail flush ensures spectral-delayed output is exercised.
                    for _ in range(10):
                        silence=A()
                        self.assertEqual(f(a,(P*2)(silence,silence),(P*2)(u,v),256,None,0),1)
                        self.assertEqual(f(b,(P*2)(silence,silence),(P*2)(w,z),256,None,0),1)
                        self.assertEqual(bytes(u)+bytes(v),bytes(w)+bytes(z))
                    self.assertEqual(state(a),state(b))
                    badstate=bytearray(state(a));struct.pack_into('<d',badstate,len(badstate)-8,float('nan'))
                    self.assertEqual(d.forge_product_set_state(a,bytes(badstate),len(badstate)),0)
                    self.assertEqual(state(a),state(b))
                    preset=p.preset();self.assertEqual(d.forge_product_set_state(a,preset,len(preset)),1)
                    self.assertEqual(state(a),preset);cases+=1
                finally:d.forge_product_destroy(a);d.forge_product_destroy(b)
        bad=bytearray(blob);bad[60:64]=bad[48:52];bad[-4:]=struct.pack('<I',zlib.crc32(bad[:-4])&0xffffffff)
        self.assertFalse(d.forge_product_create(48000,256,bytes(bad),len(bad)))
        print('PASS description-to-native product',cases,'automation/state cases; architecture',q['candidate_count'],
              q['baseline_holdout_errors'],q['accepted_holdout_errors'],flush=True)
