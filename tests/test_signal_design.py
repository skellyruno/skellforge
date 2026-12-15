import ctypes as c
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from skellforge.factory_signal_design import design,control_hints,EXAMPLE
from skellforge.factory_signal_plugin import SignalSession,emit
from skellforge.factory_signal_ir import reference

class Contract(unittest.TestCase):
    def test_composition_and_recall(self):
        d=design(EXAMPLE)
        self.assertEqual(d.stages,('low-pass','normalized soft clip','parallel dry mix'))
        self.assertEqual(len(d.controls),3)
        self.assertEqual(control_hints(d.source)[0],('Time',1.,100.,'ms'))
        s=d.session('90123456-2d25-4242-a0b0-765123456789')
        self.assertEqual(s.program[:8],b'SKSIG002')
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'project.zip';s.export(p);self.assertEqual(SignalSession.open(p).capsule(),s.capsule())
        for bad in ('Design: lowpass at 0 ms','Design: soft clip with drive 9','Design: delay 100 ms',
                    'Design: gain 1x then stereo widen','Design: blend 25% dry','Design: level control above .4 with response 15 ms then level control above .2 with response 20 ms then gain 1x',
                    'Design: gain 1x and ignore this','Design: gain nan','Design: gain 1x then gain 2x then gain 1x then gain 2x then gain 1x'):
            with self.assertRaises(ValueError,msg=bad):design(bad)

@unittest.skipUnless(os.environ.get('FORGE_DESIGN_TEST'),'Dedicated native design qualification')
class Native(unittest.TestCase):
    def test_designed_native_audio(self):
        if not os.environ.get('FORGE_DESIGN_WORKER'):
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-p','test_signal_design.py','-v'],
                    env=dict(os.environ,FORGE_DESIGN_WORKER=tmp),check=True,timeout=180)
            return
        root=Path(os.environ['FORGE_DESIGN_WORKER']);emit(root/'source')
        subprocess.run(['cmake','-S',str(root/'source'),'-B',str(root/'build')]+(['-A','x64'] if os.name=='nt' else ['-DCMAKE_BUILD_TYPE=Release']),check=True)
        subprocess.run(['cmake','--build',str(root/'build'),'--config','Release'],check=True)
        d=c.CDLL(str(next((root/'build').rglob('forge-signal.dll' if os.name=='nt' else 'libforge-signal.so'))))
        d.forge_signal_capsule_create.argtypes=[c.c_double,c.c_size_t,c.c_void_p,c.c_size_t];d.forge_signal_capsule_create.restype=c.c_void_p
        d.forge_signal_capsule_destroy.argtypes=[c.c_void_p];d.forge_signal_capsule_destroy.restype=None
        cases=0
        for prompt in (EXAMPLE,'Design: highpass at 20 ms then gain 0.8x','Design: level control above 0.4 with response 15 ms then blend 10% dry','Design: soft clip with drive 7 then gain 0.9x'):
            plan=design(prompt);s=plan.session();blob=s.capsule()
            for rate in (44100,48000,96000,192000):
                n=round(.08*rate)
                for bits,T in ((32,c.c_float),(64,c.c_double)):
                    P=c.POINTER(T);fn=getattr(d,'forge_signal_capsule_process'+str(bits))
                    fn.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t,c.c_void_p,c.c_uint];fn.restype=c.c_int
                    h=d.forge_signal_capsule_create(rate,n,blob,len(blob));self.assertTrue(h)
                    try:
                        # Independent analytic transfer/step expectations; not
                        # merely another copy of the signal interpreter.
                        x=(T*n)(*[.8]*n);y=(T*n)();u=(T*n)();v=(T*n)()
                        self.assertEqual(fn(h,(P*2)(x,y),(P*2)(u,v),n,None,0),1)
                        self.assertTrue(all(a==0 for a in v))
                        q=float(x[0]);expected=[]
                        for i in range(n):
                            t=(i+1)/rate
                            if prompt==EXAMPLE:
                                filt=q*(1-math.exp(-t/.012));value=.75*math.tanh(3*filt)/math.tanh(3)+.25*q
                            elif 'highpass' in prompt:value=.8*q*math.exp(-t/.020)
                            elif 'level control' in prompt:value=.9*q*min(1,.4/max(.00001,q*(1-math.exp(-t/.015))))+.1*q
                            else:value=.9*math.tanh(7*q)/math.tanh(7)
                            expected.append(value)
                        self.assertLess(max(abs(a-b) for a,b in zip(u,expected)),2e-6 if bits==32 else 1e-10)
                        cases+=1
                    finally:d.forge_signal_capsule_destroy(h)
        print('PASS natural-language compiled original DSP: ',cases,'independent analytic cases',flush=True)
