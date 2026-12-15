"""Offline native VST3 export through the existing SkellNative adapter.

Requires an explicitly selected trusted local native checkout and complete SDK.
No downloads, installation, arbitrary source imports or existing ZIP replacement.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import tempfile
import zipfile
from .factory_qualify import worker_python,run_hidden,compiler_for
from .factory_identity import canonical_uuid

NATIVE_REV='c7385adfadb24727d95718fc5770567f8ef2d3eb'
SDK_REV='3cdf9ca5d1f5b1b21e0a86832aa4abe55607bd96'

def check_checkout(path,rev):
    path=Path(path).resolve()
    if not path.is_dir():raise ValueError('Missing local checkout')
    def git(*args):
        r=run_hidden(['git','-C',str(path),*args],capture_output=True,text=True,timeout=20,check=True)
        return r.stdout.strip()
    if git('rev-parse','HEAD')!=rev:raise ValueError('Checkout must match '+rev)
    if git('status','--porcelain','--untracked-files=no'):raise ValueError('Checkout contains tracked modifications')
    return path

def compatible(session):
    return 1<=len(session.spec['chain'])<=6 and all(n['source']=='original-live' for n in session.spec['chain']) and len(session.values)<=24

def pe64(path):
    with path.open('rb') as f:
        if f.read(2)!=b'MZ':return False
        f.seek(60);o=f.read(4)
        if len(o)!=4:return False
        offset=struct.unpack('<I',o)[0]
        if offset>path.stat().st_size-26:return False
        f.seek(offset);h=f.read(26)
        return h[:4]==b'PE\0\0' and h[4:6]==b'\x64\x86' and h[24:26]==b'\x0b\x02'

def export(session,native,sdk,dest):
    if sys.platform!='win32':raise ValueError('Native VST3 compilation requires Windows x64')
    if not compatible(session):raise ValueError('Native generated DEV supports 1–6 original EQ, compressor and saturation stages')
    compiler_for('msvc')
    native=check_checkout(native,NATIVE_REV);sdk=check_checkout(sdk,SDK_REV)
    if not (sdk/'public.sdk/source/vst/vstaudioeffect.h').is_file():raise ValueError('SDK checkout must include submodules')
    dest=Path(dest).resolve()
    if dest.exists():raise FileExistsError(dest)
    source=Path(__file__).resolve().parents[1]
    # Snapshot the current preset and preserve its established identity.
    preset=session.preset()
    name='Skell Forge '+canonical_uuid(session.spec['product_uuid']).replace('-','')[:12].upper()+' DEV'
    logs={}
    with tempfile.TemporaryDirectory(prefix='forge-native-') as tmp:
        root=Path(tmp);gen=root/'generated';build=root/'build'
        def run(label,args,timeout):
            r=run_hidden(args,capture_output=True,text=True,errors='replace',timeout=timeout,cwd=root)
            logs[label+'.log']=r.stdout+r.stderr
            if r.returncode:raise RuntimeError(label+' failed: '+logs[label+'.log'][-6000:])
        run('generate',[worker_python(),str(native/'tools/generate_forge_generic.py'),'--source',str(source),
                        '--prompt',session.prompt,'--product',session.spec['product_uuid'],'--dest',str(gen)],45)
        m=json.loads((gen/'manifest.json').read_text())
        for key in ('product_uuid','processor_fuid','controller_fuid','host_state_fingerprint','parameters'):
            if m[key]!=session.manifest[key]:raise ValueError('Generated native contract mismatch: '+key)
        if (gen/'product.txt').read_text()!=name:raise ValueError('Generated product name mismatch')
        run('configure',['cmake','-S',str(native/'native/vst3/ForgeGenerated'),'-B',str(build),'-A','x64',
                         '-DSKELLNATIVE_STEINBERG_SDK='+str(sdk),'-DSKELLFORGE_GENERATED_DIR='+str(gen),
                         '-DPython3_EXECUTABLE='+worker_python(),'-DFETCHCONTENT_FULLY_DISCONNECTED=ON'],240)
        run('compile',['cmake','--build',str(build),'--config','Release','--target','SkellForgeGeneratedBinaryTests','--parallel','2'],600)
        run('qualify',['ctest','--test-dir',str(build),'-C','Release','-R','^SkellForgeGenerated(BinaryTests|OfficialValidator)$','--output-on-failure','--no-tests=error'],480)
        bundle=build/'VST3'/'Release'/(name+'.vst3')
        binary=bundle/'Contents'/'x86_64-win'/(name+'.vst3')
        if not binary.is_file() or not pe64(binary):raise ValueError('Missing qualified x64 VST3')
        files=sorted(bundle.rglob('*'))
        if bundle.is_symlink() or any(p.is_symlink() or not(p.is_file() or p.is_dir()) for p in files):
            raise ValueError('Unexpected bundle entry')
        metadata=json.loads((bundle/'Contents/Resources/moduleinfo.json').read_text())
        if metadata['Name']!=name or {x['CID'].upper() for x in metadata['Classes']}!={m['processor_fuid'],m['controller_fuid']}:
            raise ValueError('Native metadata does not match contract')
        report={'schema':1,'native_commit':NATIVE_REV,'sdk_commit':SDK_REV,'product':name,'target':'windows-x64-vst3-dev',
                'official_validator':'passed','loaded_binary_tests':'passed','physical_fl_studio':'NOT_RUN',
                'release_qualified':False,'files':[]}
        content={}
        for p in files:
            if p.is_file():
                key=name+'.vst3/'+p.relative_to(bundle).as_posix()
                content[key]=p.read_bytes()
                report['files'].append({'path':key,'sha256':hashlib.sha256(content[key]).hexdigest()})
        content.update({'generated-contract.json':(gen/'manifest.json').read_bytes(),'project.json':(gen/'project.json').read_bytes(),
                        'studio.forgepreset':preset,'qualification.json':json.dumps(report,indent=2).encode()})
        for path in (build/'forge-generated-screenshots').glob('*.bmp'):
            content['actual-ui/'+path.name]=path.read_bytes()
        # Logs can include private machine paths; keep them out of shared exports.
        with zipfile.ZipFile(dest,'x',zipfile.ZIP_DEFLATED) as z:
            for key,data in content.items():z.writestr(key,data)
        with zipfile.ZipFile(dest) as z:
            if z.testzip() is not None:raise RuntimeError('Corrupt exported archive')
        return report
