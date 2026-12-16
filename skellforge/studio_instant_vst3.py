"""Compiler-free Instant VST3 export using a distribution-qualified native kit.

No CMake, SDK, Git, developer tools, network or user-supplied executables.
The kit is installed with Studio, not discovered on PATH.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from .factory_live_prompt import compile_prompt
from .factory_instant_pack import encode
from .factory_qualify import run_hidden
from .studio_native import pe64,compatible
from .visual_layout_abi import export_resource,RESOURCE,ABI

VARIANT='instant-vst3-dev'
KIT_FILES=('adapter.vst3','moduleinfotool.exe','validator.exe','LICENSE-Steinberg.txt')

def kit_root():
    return Path(__file__).resolve().parents[2]/'native-kit'

def digest(data):return hashlib.sha256(data).hexdigest()

def graph_contract(session):
    from .factory_signal_plugin import SignalSession
    from .factory_unified_product import Product
    if isinstance(session,Product):return session.manifest,session.spec,session.instant_pack()
    if isinstance(session,SignalSession):return session.manifest,session.spec,session.capsule()
    if not compatible(session):raise ValueError('Instant export supports one to six original EQ, compressor and saturation stages')
    _,m,spec=compile_prompt(session.prompt,session.spec['product_uuid'],VARIANT)
    if m['parameters']!=session.manifest['parameters'] or m['host_state_fingerprint']!=session.manifest['host_state_fingerprint']:
        raise ValueError('Instant parameter/state contract differs')
    if m['processor_fuid']==session.manifest['processor_fuid'] or m['controller_fuid']==session.manifest['controller_fuid']:
        raise ValueError('Instant class identity collision')
    return m,spec,encode(m,dict(session.values))

def verify_kit(root):
    root=Path(root).resolve()
    m=json.loads((root/'native-kit.json').read_text(encoding='utf-8'))
    if m.get('schema')!=1 or m.get('abi') not in ('SKFGPK01','SKFGPK01+SKFGSG01','SKFGPK01+SKFGSG01+SKFGUP01') or set(m.get('files',{}))!=set(KIT_FILES):
        raise ValueError('Unexpected Instant native kit')
    if ('visual_layout_abi' in m or 'visual_layout_graphs' in m) and (m.get('visual_layout_abi')!=ABI or m.get('visual_layout_graphs')!=['SKFGPK01']):
        raise ValueError('Unsupported visual layout qualification scope')
    for name in KIT_FILES:
        p=root/name
        if not p.is_file() or p.is_symlink() or digest(p.read_bytes())!=m['files'][name]:
            raise ValueError('Native kit file missing or modified: '+name)
        if name!='LICENSE-Steinberg.txt' and not pe64(p):raise ValueError('Native kit is not Windows x64: '+name)
    return m

def strip_commas(source):
    # Steinberg's generated metadata may contain trailing commas. Remove only
    # outside JSON strings; verify the actual registered IDs afterwards.
    out=[];quoted=False;escaped=False
    for i,c in enumerate(source):
        if quoted:
            out.append(c)
            if escaped:escaped=False
            elif c=='\\':escaped=True
            elif c=='"':quoted=False
        elif c=='"':quoted=True;out.append(c)
        elif c==',' and source[i+1:].lstrip()[:1] in (']','}'):continue
        else:out.append(c)
    return ''.join(out)

def check_metadata(doc,name,m):
    expected={
        ('Audio Module Class',m['processor_fuid'],name),
        ('Component Controller Class',m['controller_fuid'],name+' Edit'),
    }
    classes=doc.get('Classes',[])
    if (doc.get('Name')!=name or doc.get('Version')!='0.1.0' or len(classes)!=2 or
        {(c.get('Category'),str(c.get('CID','')).upper(),c.get('Name')) for c in classes}!=expected):
        raise ValueError('Actual registered classes do not match exported product')

def export(session,dest,*,layout=None):
    if sys.platform!='win32':raise ValueError('Instant VST3 export requires Windows x64')
    kit=kit_root();km=verify_kit(kit)
    m,spec,pack=graph_contract(session)
    visual=export_resource(layout,m,session.spec["product_uuid"],pack,km) if layout is not None else None
    signal=pack[:8]==b'SKFGSG01'
    unified=pack[:8]==b'SKFGUP01'
    if unified and km['abi']!='SKFGPK01+SKFGSG01+SKFGUP01':raise ValueError('Installed native kit does not support unified products')
    if signal and km['abi'] not in ('SKFGPK01+SKFGSG01','SKFGPK01+SKFGSG01+SKFGUP01'):raise ValueError('Installed native kit does not support signal programs')
    if signal and int(session.program[5:8])>km.get('signal_ir_max',2):raise ValueError('Install a native kit supporting this signal instruction version')
    name='Skell Forge '+session.spec['product_uuid'].replace('-','')[:12].upper()+(' Unified DEV' if unified else ' Signal DEV' if signal else ' Instant DEV')
    dest=Path(dest).resolve()
    if dest.exists():raise FileExistsError(dest)
    with tempfile.TemporaryDirectory(prefix='forge-instant-vst3-') as tmp:
        root=Path(tmp);bundle=root/(name+'.vst3')
        arch=bundle/'Contents/x86_64-win';arch.mkdir(parents=True)
        res=bundle/'Contents/Resources';res.mkdir(parents=True)
        binary=arch/(name+'.vst3')
        shutil.copy2(kit/'adapter.vst3',binary)
        if digest(binary.read_bytes())!=km['files']['adapter.vst3']:raise ValueError('Copied adapter differs')
        (res/'instant.skellgraph').write_bytes(pack)
        if visual is not None:(res/RESOURCE).write_bytes(visual)
        metadata=res/'moduleinfo.json'
        # Use installed, hash-checked tools only. Windows system DLLs and
        # the private Studio runtime are the only extra PATH entries.
        env=dict(os.environ,PATH=str(kit)+os.pathsep+str(kit.parent/'runtime')+os.pathsep+str(Path(os.environ['SystemRoot'])/'System32'))
        def run(args,timeout):
            r=run_hidden([str(x) for x in args],capture_output=True,text=True,errors='replace',timeout=timeout,cwd=root,env=env)
            if r.returncode:raise RuntimeError('Native qualification failed: '+(r.stdout+r.stderr)[-6000:])
            return r.stdout+r.stderr
        run([kit/'moduleinfotool.exe','-create','-version','0.1.0','-path',bundle.resolve().as_posix(),'-output',metadata.resolve().as_posix()],60)
        doc=json.loads(strip_commas(metadata.read_text(encoding='utf-8')))
        check_metadata(doc,name,m)
        metadata.write_text(json.dumps(doc,indent=2)+'\n',encoding='utf-8')
        run([kit/'validator.exe',bundle.resolve().as_posix()],240)
        # Preserve selected normalized targets as both the initial graph and
        # an explicit preset. Do not package arbitrary paths or user audio.
        content={bundle.name+'/'+p.relative_to(bundle).as_posix():p.read_bytes() for p in bundle.rglob('*') if p.is_file()}
        report={'schema':1,'target':'windows-x64-instant-vst3-dev','compiler_required':False,
                'native_commit':km['native_commit'],'adapter_sha256':km['files']['adapter.vst3'],
                'official_validator':'passed','physical_fl_studio':'NOT_RUN','release_qualified':False,
                'files':{k:digest(v) for k,v in content.items()}}
        if visual is not None:report['visual_layout']={'abi':ABI,'sha256':digest(visual),'native_ui_capture':'NOT_RUN'}
        content.update({'generated-contract.json':json.dumps(m,indent=2).encode(),'project.json':json.dumps(spec,indent=2).encode(),
                        'studio.forgepreset':session.preset(),'qualification.json':json.dumps(report,indent=2).encode(),
                        'LICENSE-Steinberg.txt':(kit/'LICENSE-Steinberg.txt').read_bytes()})
        with zipfile.ZipFile(dest,'x',zipfile.ZIP_DEFLATED) as z:
            for key,data in content.items():z.writestr(key,data)
        with zipfile.ZipFile(dest) as z:
            if z.testzip() or any(digest(z.read(k))!=digest(v) for k,v in content.items()):raise RuntimeError('Export ZIP verification failed')
        return report
