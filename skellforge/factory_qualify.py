"""One-command local build and qualification for original adjustable DSP.

Windows and Linux portable DEV libraries only, not VST3s. Never execute user-supplied
source, download a compiler or silently change a project identity.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from .factory_live_prompt import parse
from .factory_hybrid_host import generate as serial
from .factory_fusion import generate as fused

WORKER=r'''
import ctypes as c,hashlib,json,math,statistics,sys,time
from pathlib import Path
class Event(c.Structure):
    _fields_=[("offset",c.c_uint32),("id",c.c_uint32),("value",c.c_double)]
d=c.CDLL(sys.argv[1]);m=json.loads(Path(sys.argv[2]).read_text())
d.forge_host_create.argtypes=[c.c_double,c.c_size_t];d.forge_host_create.restype=c.c_void_p
d.forge_host_destroy.argtypes=[c.c_void_p];d.forge_host_destroy.restype=None
params=m["parameters"];results={}
for bits,T in ((32,c.c_float),(64,c.c_double)):
    ptr=c.POINTER(T);fn=getattr(d,"forge_host_process"+str(bits))
    fn.argtypes=[c.c_void_p,c.POINTER(ptr),c.POINTER(ptr),c.c_size_t,c.POINTER(Event),c.c_uint];fn.restype=c.c_int
    for rate in (44100,48000,96000,192000):
        for block in (17,256):
            h=d.forge_host_create(rate,block)
            if not h:raise RuntimeError("Prepare failed")
            try:
                digest=hashlib.sha256();energy=0.
                for k in range(24):
                    a=(T*block)(*[.4*math.sin(2*math.pi*217*(k*block+i)/rate) for i in range(block)])
                    b=(T*block)(*[.2*math.cos(2*math.pi*419*(k*block+i)/rate) for i in range(block)])
                    if k==0:a[0]=float("nan");b[0]=float("inf")
                    x=(T*block)();y=(T*block)();ip=(ptr*2)(a,b);op=(ptr*2)(x,y)
                    events=(Event*len(params))(*[Event(block//2,p["id"],.2 if p["normalized_default"]>.5 else .8) for p in params])
                    if k==1:
                        bad=Event(0,params[0]["id"],float("nan"))
                        if fn(h,ip,op,block,c.byref(bad),1)!=0:raise RuntimeError("Invalid event accepted")
                        if any(x) or any(y):raise RuntimeError("Invalid event wrote audio")
                    if fn(h,ip,op,block,events if k==4 else None,len(params) if k==4 else 0)!=1:raise RuntimeError("Render failed")
                    if not all(math.isfinite(v) for plane in (x,y) for v in plane):raise RuntimeError("Nonfinite output")
                    energy+=sum(v*v for v in x)+sum(v*v for v in y)
                    digest.update(bytes(x));digest.update(bytes(y))
                if energy<=1e-12:raise RuntimeError("No audible signal on fixture")
                results[f"{bits}:{rate}:{block}"]=digest.hexdigest()
            finally:d.forge_host_destroy(h)
ptr=c.POINTER(c.c_double);fn=d.forge_host_process64
fn.argtypes=[c.c_void_p,c.POINTER(ptr),c.POINTER(ptr),c.c_size_t,c.POINTER(Event),c.c_uint];fn.restype=c.c_int
n=256;h=d.forge_host_create(48000,n)
if not h:raise RuntimeError("Timing prepare failed")
try:
    l=(c.c_double*n)(*[.4*math.sin(i*.13) for i in range(n)]);r=(c.c_double*n)(*l)
    a=(c.c_double*n)();b=(c.c_double*n)();ip=(ptr*2)(l,r);op=(ptr*2)(a,b)
    for _ in range(64):
        if fn(h,ip,op,n,None,0)!=1:raise RuntimeError("Warm-up failed")
    times=[]
    for _ in range(7):
        start=time.perf_counter_ns()
        for j in range(128):
            if fn(h,ip,op,n,None,0)!=1:raise RuntimeError("Timing render failed")
        times.append((time.perf_counter_ns()-start)/(128*n))
finally:d.forge_host_destroy(h)
print(json.dumps({"fixture_sha256":results,"median_ns_per_stereo_frame":statistics.median(times)},allow_nan=False))
'''

def write_json(path,data):
    path.write_text(json.dumps(data,indent=2,allow_nan=False)+'\n',encoding='utf-8')

def binary_name():
    return 'graph.dll' if sys.platform=='win32' else 'graph.so'

def worker_python():
    # A windowed launcher must still use a console Python for captured stdout.
    p=Path(sys.executable)
    sibling=p.with_name('python.exe')
    return str(sibling if sys.platform=='win32' and sibling.is_file() else p)

def run_hidden(args,**kwargs):
    if sys.platform=='win32':kwargs['creationflags']=subprocess.CREATE_NO_WINDOW
    return subprocess.run(args,**kwargs)

def compiler_for(request='auto'):
    if request=='auto':request='msvc' if sys.platform=='win32' else 'g++'
    if sys.platform=='win32' and request=='msvc':
        if not shutil.which('cmake'):raise ValueError('Install or select local CMake and Visual Studio C++ build tools')
        return 'msvc'
    if sys.platform.startswith('linux') and request in ('g++','clang++'):
        cc=shutil.which(request)
        if cc:return cc
    raise ValueError('Supported local toolchain unavailable')

def build_one(root,files,manifest,compiler):
    root.mkdir()
    for name,source in files.items():
        if not re.fullmatch(r'[a-z0-9_]+\.cpp',name):raise ValueError('Unexpected source filename')
        (root/name).write_text(source,encoding='utf-8',newline='\n')
    write_json(root/'manifest.json',manifest)
    binary=root/binary_name()
    if compiler=='msvc':
        # Reviewed ABI, not arbitrary export-all-symbols or downloaded SDK.
        exports=('create','destroy','latency','parameter_count','parameter_id','parameter_get',
                 'process32','process64','state_size','state_save','state_restore')
        (root/'graph.def').write_text('EXPORTS\n'+''.join('    forge_host_'+x+'\n' for x in exports),encoding='ascii')
        cmake='''cmake_minimum_required(VERSION 3.20)
project(ForgePortable LANGUAGES CXX)
if(NOT MSVC OR NOT CMAKE_SIZEOF_VOID_P EQUAL 8)
  message(FATAL_ERROR "Requires MSVC x64")
endif()
add_library(graph SHARED '''+' '.join(sorted(files))+''' graph.def)
target_compile_features(graph PRIVATE cxx_std_17)
target_compile_options(graph PRIVATE /O2 /fp:strict)
set_target_properties(graph PROPERTIES MSVC_RUNTIME_LIBRARY "MultiThreaded" RUNTIME_OUTPUT_DIRECTORY_RELEASE "''' + str(root.as_posix()) + '''")
'''
        # Root is a private temporary directory. Use a relative output path to
        # avoid interpolating any user-supplied directory into CMake syntax.
        cmake=cmake.replace(str(root.as_posix()),'${CMAKE_CURRENT_SOURCE_DIR}')
        (root/'CMakeLists.txt').write_text(cmake,encoding='utf-8')
        commands=[['cmake','-S',str(root),'-B',str(root/'build'),'-A','x64'],
                  ['cmake','--build',str(root/'build'),'--config','Release','--parallel','2']]
    else:
        commands=[[compiler,'-std=c++17','-O3','-fno-fast-math','-ffp-contract=off','-shared','-fPIC',
                   *[str(root/name) for name in sorted(files)],'-o',str(binary)]]
    with (root/'compiler.log').open('w',encoding='utf-8') as log:
        for args in commands:
            result=run_hidden(args,capture_output=True,text=True,errors='replace',timeout=180,cwd=root)
            log.write(result.stdout+result.stderr)
            if result.returncode:raise RuntimeError('Compilation failed: '+(result.stdout+result.stderr)[-3000:])
    if not binary.is_file():raise RuntimeError('Compiler did not create the expected binary')
    return binary

def probe(binary,manifest):
    r=run_hidden([worker_python(),'-I','-c',WORKER,str(binary),str(manifest)],
                     capture_output=True,text=True,timeout=45)
    if r.returncode:raise RuntimeError('Qualification worker failed: '+r.stderr[-3000:])
    data=json.loads(r.stdout)
    expected={f'{b}:{r}:{n}' for b in (32,64) for r in (44100,48000,96000,192000) for n in (17,256)}
    if set(data['fixture_sha256'])!=expected or any(not re.fullmatch(r'[a-f0-9]{64}',v) for v in data['fixture_sha256'].values()):
        raise RuntimeError('Incomplete fixture evidence')
    t=data['median_ns_per_stereo_frame']
    if type(t) not in (int,float) or not math.isfinite(t) or t<=0:raise RuntimeError('Invalid timing')
    return data

def qualify(prompt,product,out,compiler='auto'):
    cc=compiler_for(compiler)
    out=Path(out).resolve()
    if out.exists():raise FileExistsError(out)
    spec=parse(prompt,product)
    if any(n['source']!='original-live' for n in spec['chain']):
        raise ValueError('This local builder supports original adjustable EQ, compressor and saturation only')
    reference,m=serial(spec);candidate,cm=fused(spec)
    report={'schema':1,'product_uuid':m['product_uuid'],'compiler':('MSVC x64 via local CMake' if cc=='msvc' else subprocess.check_output([cc,'--version'],text=True,timeout=10).splitlines()[0]),
            'binary_name':binary_name(),'target':'windows-portable-dev' if sys.platform=='win32' else 'linux-portable-dev','release_qualified':False,'vst3_export_verified':False,'candidates':{}}
    with tempfile.TemporaryDirectory(prefix='forge-qualify-') as tmp:
        root=Path(tmp);a=root/'serial';b=root/'fused'
        ref=build_one(a,reference,m,cc)
        baseline=probe(ref,a/'manifest.json')
        report['candidates']['serial']={'status':'pass','binary_sha256':hashlib.sha256(ref.read_bytes()).hexdigest(),**baseline}
        selected='serial'
        if cm['fusion']['groups']:
            try:
                alt=build_one(b,candidate,cm,cc)
                test=probe(alt,b/'manifest.json')
                exact=test['fixture_sha256']==baseline['fixture_sha256']
                # Alternate subsequent probes and use the worst paired speedup.
                ratios=[]
                if exact:
                    for _ in range(2):
                        aa=probe(ref,a/'manifest.json');bb=probe(alt,b/'manifest.json')
                        if aa['fixture_sha256']!=baseline['fixture_sha256'] or bb['fixture_sha256']!=baseline['fixture_sha256']:
                            exact=False;break
                        ratios.append(aa['median_ns_per_stereo_frame']/bb['median_ns_per_stereo_frame'])
                eligible=exact and bool(ratios) and min(ratios)>=1.05
                report['candidates']['fused']={'status':'pass' if eligible else 'rejected',
                    'exact':exact,'speedup_repeats':ratios,'binary_sha256':hashlib.sha256(alt.read_bytes()).hexdigest(),**test}
                if eligible:selected='fused'
            except (RuntimeError,subprocess.SubprocessError,OSError,ValueError) as exc:
                report['candidates']['fused']={'status':'failed','reason':str(exc)[-3000:]}
        else:report['candidates']['fused']={'status':'not_applicable'}
        report['selected']=selected
        # Publish only after reference qualification and measured selection.
        # Exclusive directory creation protects an existing project.
        out.mkdir()
        chosen=root/selected
        for path in chosen.iterdir():
            if path.is_file() and path.suffix in ('.cpp','.json','.so','.dll','.log','.def','.txt'):
                shutil.copy2(path,out/path.name)
        for name in ('serial','fused'):
            log=root/name/'compiler.log'
            if log.exists():shutil.copy2(log,out/(name+'-compiler.log'))
        write_json(out/'project.json',spec);write_json(out/'qualification.json',report)
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prompt',required=True);p.add_argument('--product')
    p.add_argument('--out',type=Path,required=True);p.add_argument('--compiler',choices=('auto','msvc','g++','clang++'),default='auto')
    a=p.parse_args()
    try:
        r=qualify(a.prompt,a.product or str(uuid.uuid4()),a.out,a.compiler)
        print(json.dumps(r,indent=2,allow_nan=False))
    except (ValueError,RuntimeError,OSError,subprocess.SubprocessError) as exc:p.error(str(exc))
    return 0
if __name__=='__main__':raise SystemExit(main())
