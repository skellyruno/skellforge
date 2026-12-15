"""Compile and exercise the generated interactive ABI; no SDK or DAW needed."""
import ctypes as c
import math
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from .factory_interactive import generate

PRODUCT = 'fca5187c-4222-4a45-a9d4-0fb843713b87'


class Event(c.Structure):
    _fields_ = [('offset',c.c_uint32),('id',c.c_uint32),('value',c.c_double)]


class Tests(unittest.TestCase):
    def test_contract(self):
        p = 'Create a stereo effect: gain -6 dB, lowpass 3.5 kHz, saturation 1.7.'
        s,m=generate(p,PRODUCT)
        self.assertEqual((s,m),generate(p,PRODUCT))
        s2,m2=generate(p,PRODUCT,'juce-dev')
        self.assertEqual(s,s2)
        self.assertEqual(m['state_fingerprint'],m2['state_fingerprint'])
        self.assertNotEqual(m['processor_fuid'],m2['processor_fuid'])
        self.assertNotEqual(m['state_fingerprint'],generate(p, 'd47c6538-dc69-41f7-9193-132e6ec12859')[1]['state_fingerprint'])
        self.assertEqual(m['state_bytes'],56)
        self.assertEqual(len(m['ui_controls']),3)

    def test_compiled_automation(self):
        compilers=[x for x in ('g++','clang++') if shutil.which(x)]
        if not compilers:self.skipTest('No compiler')
        with tempfile.TemporaryDirectory() as tmp:
            for channels in (1,2):
                source, manifest=generate('Create a '+('mono' if channels==1 else 'stereo')+' effect: gain -6 dB, lowpass 3.5 kHz, saturation 1.7.',PRODUCT)
                path=Path(tmp)/'graph.cpp';path.write_text(source)
                ids=[p['id'] for p in manifest['parameters']]
                for compiler in compilers:
                    so=Path(tmp)/f'{compiler}-{channels}.so'
                    subprocess.run([compiler,'-std=c++17','-O2','-Wall','-Wextra','-Werror','-shared','-fPIC',str(path),'-o',str(so)],check=True)
                    d=c.CDLL(str(so));d.forge_create.argtypes=[c.c_double];d.forge_create.restype=c.c_void_p
                    d.forge_destroy.argtypes=[c.c_void_p];d.forge_destroy.restype=None
                    d.forge_parameter_get.argtypes=[c.c_void_p,c.c_uint32,c.POINTER(c.c_double)];d.forge_parameter_get.restype=c.c_int
                    d.forge_state_size.restype=c.c_size_t
                    for name in ('forge_state_save','forge_state_restore'):
                        fn=getattr(d,name);fn.argtypes=[c.c_void_p,c.c_void_p,c.c_size_t];fn.restype=c.c_int
                    for T,bits in ((c.c_float,32),(c.c_double,64)):
                        fn=getattr(d,f'forge_automate{bits}');ptr=c.POINTER(T)
                        fn.argtypes=[c.c_void_p,c.POINTER(ptr),c.POINTER(ptr),c.c_uint,c.c_size_t,c.POINTER(Event),c.c_uint];fn.restype=c.c_int
                        for rate in (1234.568,44100.,48000.,96000.,192000.,1234567.8):
                            for frames in (17,256):
                                with self.subTest(compiler=compiler,channels=channels,bits=bits,rate=rate,frames=frames):
                                    a=d.forge_create(rate);b=d.forge_create(rate);self.assertTrue(a and b)
                                    try:
                                        def state(h):
                                            buf=c.create_string_buffer(d.forge_state_size());self.assertEqual(d.forge_state_save(h,buf,len(buf)),1);return buf.raw
                                        initial=state(a)
                                        vals=[.2,.45,.8];offsets=[0,frames//2,frames-1]
                                        ev=(Event*4)(Event(offsets[0],ids[0],vals[0]),Event(offsets[1],ids[1],vals[1]),Event(offsets[2],ids[2],vals[2]),Event(frames,ids[0],.7))
                                        inp=[(T*frames)(*[.4*math.sin(i*.19+k) for i in range(frames)]) for k in range(channels)]
                                        out=[(T*frames)(*([42.]*frames)) for _ in range(channels)]
                                        ip=(ptr*channels)(*[c.cast(x,ptr) for x in inp]);op=(ptr*channels)(*[c.cast(x,ptr) for x in out])
                                        invalid=(Event*2)(ev[0],Event(1,ids[1],float('nan')))
                                        self.assertEqual(fn(a,ip,op,channels,frames,invalid,2),0)
                                        self.assertEqual(state(a),initial);self.assertTrue(all(x==42 for plane in out for x in plane))
                                        self.assertEqual(fn(a,ip,op,channels,frames,ev,4),1)
                                        # Independent split-block reference via one-sample calls and mathematical equations.
                                        z=[0.]*channels;g=-6.;hz=3500.;drive=1.7
                                        for i in range(frames):
                                            if i==offsets[0]:g=-60+84*vals[0]
                                            if i==offsets[1]:hz=20*1000**vals[1]
                                            if i==offsets[2]:drive=.1+7.9*vals[2]
                                            coef=-math.expm1(-2*math.pi*min(hz,rate*.49)/rate)
                                            for ch in range(channels):
                                                x=float(inp[ch][i])*10**(g/20);z[ch]+=coef*(x-z[ch]);z[ch]=0. if abs(z[ch])<1e-30 else z[ch]
                                                expected=T(math.tanh(z[ch]*drive)/math.tanh(drive)).value
                                                self.assertAlmostEqual(out[ch][i],expected,places=6 if bits==32 else 12)
                                        current=state(a);self.assertEqual(struct.unpack('<3d',current[32:]),(.7,.45,.8))
                                        self.assertEqual(d.forge_state_restore(b,current,len(current)),1);self.assertEqual(state(b),current)
                                        corrupt=current[:32]+struct.pack('<d',float('nan'))+current[40:]
                                        self.assertEqual(d.forge_state_restore(b,corrupt,len(corrupt)),0);self.assertEqual(state(b),current)
                                        self.assertEqual(d.forge_state_restore(b,b'X'+current[1:],len(current)),0)
                                        self.assertEqual(d.forge_state_restore(b,initial,len(initial)),1);self.assertEqual(state(b),initial)
                                        # Parameter-only flush, no buffers; verifies generated stable ID dispatch.
                                        event=Event(0,ids[1],.25)
                                        self.assertEqual(fn(b,None,None,channels,0,c.byref(event),1),1)
                                        v=c.c_double();self.assertEqual(d.forge_parameter_get(b,ids[1],c.byref(v)),1);self.assertEqual(v.value,.25)
                                    finally:d.forge_destroy(a);d.forge_destroy(b)


if __name__=='__main__':unittest.main()
