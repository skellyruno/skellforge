"""Native exact optimized-versus-unoptimized signal qualification; no compiler."""
from __future__ import annotations
import json
from pathlib import Path
import struct
import zlib
from .factory_signal_ir import compile_signal
from .factory_qualify import run_hidden,worker_python

WORKER=r'''
import ctypes as c,json,math,sys,statistics,time
binary,base,candidate,ids=sys.argv[1:];base=bytes.fromhex(base);candidate=bytes.fromhex(candidate);ids=json.loads(ids)
d=c.CDLL(binary)
d.forge_signal_capsule_create.argtypes=[c.c_double,c.c_size_t,c.c_void_p,c.c_size_t];d.forge_signal_capsule_create.restype=c.c_void_p
d.forge_signal_capsule_destroy.argtypes=[c.c_void_p];d.forge_signal_capsule_destroy.restype=None
class Event(c.Structure):_fields_=[('offset',c.c_uint32),('id',c.c_uint32),('value',c.c_double)]
cases=0;processed=0;max_error=0.
for rate in (44100.,48000.,96000.,192000.):
    for bits,T in ((32,c.c_float),(64,c.c_double)):
        P=c.POINTER(T);fn=getattr(d,'forge_signal_capsule_process'+str(bits))
        fn.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t,c.POINTER(Event),c.c_uint];fn.restype=c.c_int
        for block in (64,256):
            handles=[d.forge_signal_capsule_create(rate,block,b,len(b)) for b in (base,candidate)]
            try:
                if not all(handles):raise RuntimeError('Native preparation failed')
                # Exercise both channels, nonfinite input, tails, and an exact
                # parameter-epoch boundary in a sustained 350 ms fixture.
                for start in range(0,int(rate*.35),block):
                    n=min(block,int(rate*.35)-start);A=T*n
                    l=A(*[.4*math.sin(.13*(start+i)) if start+i<rate*.12 else 0. for i in range(n)])
                    r=A(*[.22*math.cos(.31*(start+i)) if start+i<rate*.12 else 0. for i in range(n)])
                    if start==0:l[0]=float('nan');r[0]=float('inf')
                    x,y,u,v=A(),A(),A(),A()
                    ev=(Event*len(ids))(*[Event(n//2,id,.73 if i%2 else .21) for i,id in enumerate(ids)])
                    k=len(ev) if start==block*2 else 0
                    for h,o in zip(handles,((P*2)(x,y),(P*2)(u,v))):
                        if fn(h,(P*2)(l,r),o,n,ev if k else None,k)!=1:raise RuntimeError('Native render failed')
                    if not all(math.isfinite(q) for q in list(u)+list(v)):raise RuntimeError('Nonfinite output')
                    error=max(abs(a-b) for a,b in zip(list(x)+list(y),list(u)+list(v)))
                    max_error=max(max_error,error)
                    if bytes(x)+bytes(y)!=bytes(u)+bytes(v):raise RuntimeError('Optimized audio differs from baseline')
                    processed+=n
                cases+=1
            finally:
                for h in handles:
                    if h:d.forge_signal_capsule_destroy(h)
# Compare complete capsule processing with identical 48 kHz blocks.
T=c.c_double;P=c.POINTER(T);fn=d.forge_signal_capsule_process64
block=4096;A=T*block;l=A(*[.2*math.sin(i*.1) for i in range(block)]);r=A(*[.3*math.cos(i*.16) for i in range(block)])
x,y=A(),A();ip=(P*2)(l,r);op=(P*2)(x,y)
timings=[[],[]]
for order in ((0,1),(1,0),(0,1),(1,0),(0,1)):
    for j in order:
        blob=(base,candidate)[j];h=d.forge_signal_capsule_create(48000.,block,blob,len(blob))
        if not h:raise RuntimeError('Native timing prepare failed')
        try:
            fn(h,ip,op,block,None,0)
            t=time.perf_counter_ns()
            for _ in range(30):
                if fn(h,ip,op,block,None,0)!=1:raise RuntimeError('Timing render failed')
            timings[j].append((time.perf_counter_ns()-t)/(30*block))
        finally:d.forge_signal_capsule_destroy(h)
a,b=map(statistics.median,timings)
print(json.dumps({'cases':cases,'stereo_frames':processed,'max_abs_error':max_error,'bit_exact':True,
                  'baseline_ns_per_stereo_frame':a,'optimized_ns_per_stereo_frame':b,'measured_speedup':a/b,
                  'listening_verified':False,'release_qualified':False}))
'''
def qualify_signal(session,*,runtime=None):
    # Baseline capsule is an ephemeral test-only representation, never exported
    # or assigned the optimized preset fingerprint as a released product.
    raw=compile_signal(session.spec['source'],optimize=False)
    prefix=bytearray(session.capsule()[:176]);struct.pack_into('<I',prefix,8,len(prefix)+len(raw)+4)
    base=bytes(prefix)+raw;base+=struct.pack('<I',zlib.crc32(base)&0xffffffff)
    path=Path(runtime) if runtime else Path(__file__).resolve().parents[2]/'runtime'/'forge-signal.dll'
    if not path.is_file():raise ValueError('Bundled signal runtime unavailable')
    r=run_hidden([worker_python(),'-I','-c',WORKER,str(path.resolve()),base.hex(),session.capsule().hex(),json.dumps(list(session.values))],
                 capture_output=True,text=True,timeout=45)
    if r.returncode:raise RuntimeError('Native signal qualification failed: '+r.stderr[-3000:])
    report=json.loads(r.stdout)
    report.update({'baseline_registers':raw[8],'optimized_registers':session.program[8],
                   'selected':'optimized' if report['measured_speedup']>=1 else 'exact optimized code (no measured speed advantage)',
                   'target':'compiler-free-native-signal','benchmark_scope':'48k/4096 double precision, median of 5 trials'})
    return report
