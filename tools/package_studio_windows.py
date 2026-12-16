"""Package the installed Windows Python/Tk runtime; no network or PyInstaller."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

BOOT=r'''
import sys
from pathlib import Path
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/'app'))
if '--install' in sys.argv or '--install-smoke' in sys.argv:
    from skellforge.studio_install import setup
    setup(root,smoke='--install-smoke' in sys.argv)
elif '--smoke' in sys.argv or '--instant-smoke' in sys.argv:
    from skellforge.studio_app import StudioApp
    from skellforge.studio_workbench import Session,audition
    from unittest.mock import patch
    import tempfile,json,zipfile
    app=StudioApp()
    try:
        app.root.update();app.create();app.root.update()
        assert len(app.session.values)==8 and len(app.modules.winfo_children())==3
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            instant=audition(app.session,p/'instant-ab',instant=True)
            assert instant['runtime']=='bundled-instant' and instant['difference_rms']>0
            graph=app.session.export_instant(p/'test.skellgraph')
            assert graph.read_bytes().startswith(b'SKFGPK01')
            if '--smoke' in sys.argv:
                report=app.session.build(p/'build')
                assert report['target']=='windows-portable-dev' and report['binary_name']=='graph.dll'
                ab=audition(app.session,p/'ab');assert ab['difference_rms']>0
            # Exercise the actual packaged visual workspace and preserve
            # normalized control state in a separate visual project archive.
            from skellforge.studio_visual import save_visual,open_visual
            app.tabs.select(app.visual_tab);app.root.update()
            v=app.visual;v.add('fader');v.put(v.value,'.71');v.apply()
            save_visual(app.session,v.doc,p/'visual.zip')
            visual_session,layout=open_visual(p/'visual.zip')
            assert visual_session.preset()==app.session.preset() and len(layout['components'])==9
            app.session.export(p/'project.zip')
            assert Session.open(p/'project.zip').preset()==app.session.preset()
            if '--instant-smoke' in sys.argv and (root/'native-kit/native-kit.json').is_file():
                from skellforge.studio_instant_vst3 import export
                result=export(app.session,p/'instant-vst3.zip')
                from skellforge.studio_instant_vst3 import verify_kit
                km=verify_kit(root/'native-kit')
                if km.get('visual_layout_abi')=='SKFGUI01':
                    # Export the exact edited and recalled layout, not an unrelated default.
                    designed=export(app.session,p/'designed-vst3.zip',layout=layout)
                    assert designed['official_validator']=='passed' and designed['visual_layout']['abi']=='SKFGUI01'
                    with zipfile.ZipFile(p/'designed-vst3.zip') as z:
                        from skellforge.visual_layout_abi import encode_layout
                        from skellforge.studio_instant_vst3 import graph_contract
                        m,_,pack=graph_contract(app.session)
                        names=[n for n in z.namelist() if n.endswith('/visual.skellui')]
                        assert len(names)==1 and z.read(names[0])==encode_layout(layout,m,app.session.spec['product_uuid'])
                        assert z.read(names[0].replace('visual.skellui','instant.skellgraph'))==pack
                        assert z.read('studio.forgepreset')==app.session.preset()
                    print('PASS: packaged Studio designed VST3 export and real official validator',flush=True)
                assert result['compiler_required'] is False and result['official_validator']=='passed'
            from skellforge.factory_signal_plugin import SignalSession
            from skellforge.factory_signal_design import EXAMPLE,design
            app.prompt.delete(0,'end');app.prompt.insert(0,EXAMPLE)
            with patch('skellforge.studio_app.messagebox.askyesno',return_value=True):app.create()
            app.root.update();signal=app.session
            assert isinstance(signal,SignalSession) and signal.program[:8]==b'SKSIG002'
            assert len(app.modules.winfo_children())==1 and signal.spec['source']==design(EXAMPLE).source
            from skellforge.studio_signal_qualify import qualify_signal
            qa=qualify_signal(signal);assert qa['cases']==16 and qa['bit_exact']
            from skellforge.factory_signal_design import design
            echo=design('Design: echo after 100 ms at 30% wet').session()
            er=audition(echo,p/'echo-ab',instant=True);assert er['runtime']=='bundled-signal' and er['difference_rms']>0
            spectral=design('Design: lowpass at 1500 Hz with Q 0.707 then blend 20% dry').session()
            cubic=design('Design: cubic delay by 12.5 ms then blend 30% dry').session()
            for label,session in (('spectral',spectral),('cubic',cubic)):
                assert session.program[:8]==b'SKSIG004'
                rendered=audition(session,p/(label+'-ab'),instant=True)
                assert rendered['runtime']=='bundled-signal' and rendered['difference_rms']>0
                check=qualify_signal(session);assert check['cases']==16 and check['bit_exact']
            sr=audition(signal,p/'signal-ab',instant=True)
            assert sr['runtime']=='bundled-signal' and sr['difference_rms']>0
            signal.export(p/'signal.zip');assert SignalSession.open(p/'signal.zip').capsule()==signal.capsule()
            # Exercise actual Unified authoring and latency-compensated native audition.
            from skellforge.factory_unified_product import Product
            app.prompt.delete(0,'end');app.prompt.insert(0,'Unified: spectral: reduce muddiness; signal: soft clip with drive 2')
            with patch('skellforge.studio_app.messagebox.askyesno',return_value=True):app.create()
            app.root.update();product=app.session
            assert isinstance(product,Product) and len(product.values)==10
            app.graph.move(-1)
            u=audition(product,p/'unified-ab',instant=True)
            assert u['runtime']=='bundled-unified' and u['latency_compensated'] and u['latency_samples']==512 and u['difference_rms']>0
            save_visual(product,app.visual.doc,p/'unified-visual.zip')
            restored,unified_layout=open_visual(p/'unified-visual.zip')
            assert restored.instant_pack()==product.instant_pack() and restored.preset()==product.preset()
            print('PASS actual Unified Studio authoring, native latency-compensated audition and visual recall',flush=True)
            if '--instant-smoke' in sys.argv and (root/'native-kit/native-kit.json').is_file():
                from skellforge.studio_instant_vst3 import verify_kit,export
                km=verify_kit(root/'native-kit')
                if km['abi'] in ('SKFGPK01+SKFGSG01','SKFGPK01+SKFGSG01+SKFGUP01'):
                    report=export(signal,p/'signal-vst3.zip');assert report['official_validator']=='passed'
                    if 'SKFGSG01' in km.get('visual_layout_graphs',[]):
                        from skellforge.studio_visual import default_layout
                        from skellforge.visual_layout_abi import encode_layout
                        from skellforge.studio_instant_vst3 import graph_contract
                        designed=default_layout(spectral)
                        report=export(spectral,p/'spectral-designed.zip',layout=designed)
                        assert report['official_validator']=='passed' and report['visual_layout']['abi']=='SKFGUI01'
                        with zipfile.ZipFile(p/'spectral-designed.zip') as z:
                            names=[n for n in z.namelist() if n.endswith('/visual.skellui')]
                            m,_,pack=graph_contract(spectral)
                            assert len(names)==1 and z.read(names[0])==encode_layout(designed,m,spectral.spec['product_uuid'])
                            assert z.read(names[0].replace('visual.skellui','instant.skellgraph'))==pack
                            assert z.read('studio.forgepreset')==spectral.preset()
                        print('PASS: installed designed Signal export',flush=True)
                    if verify_kit(root/'native-kit').get('signal_ir_max',2)>=3:
                        report=export(echo,p/'echo-vst3.zip');assert report['official_validator']=='passed'
                    if verify_kit(root/'native-kit').get('signal_ir_max',2)>=4:
                        for label,session in (('spectral',spectral),('cubic',cubic)):
                            report=export(session,p/(label+'-vst3.zip'));assert report['official_validator']=='passed'
                    if km.get('signal_ir_max',2)>=5:
                        from skellforge.factory_plugin_catalog import session as catalog_session,preset_bank
                        grasp=catalog_session('grasp_pro')
                        for id,value in zip(grasp.values,preset_bank('grasp_pro')['Dynamic Contrast']):grasp.set(id,value)
                        gr=audition(grasp,p/'grasp-pro-ab',instant=True);assert gr['difference_rms']>0
                        report=export(grasp,p/'grasp-pro-vst3.zip');assert report['official_validator']=='passed'
                        if 'SKFGSG01' in km.get('visual_layout_graphs',[]):
                            try:export(grasp,p/'grasp-custom.zip',layout=default_layout(grasp))
                            except ValueError as exc:assert 'meter' in str(exc) and not (p/'grasp-custom.zip').exists()
                            else:raise AssertionError('Protected meter layout accepted')
                if km['abi']=='SKFGPK01+SKFGSG01+SKFGUP01':
                    from skellforge.factory_unified_product import Product
                    product=Product.from_description('spectral: reduce muddiness; signal: soft clip with drive 2')
                    report=export(product,p/'unified-vst3.zip');assert report['official_validator']=='passed'
                    if 'SKFGUP01' in km.get('visual_layout_graphs',[]):
                        designed=default_layout(product)
                        report=export(product,p/'unified-designed.zip',layout=designed)
                        assert report['official_validator']=='passed' and report['visual_layout']['abi']=='SKFGUI01'
                        with zipfile.ZipFile(p/'unified-designed.zip') as z:
                            names=[n for n in z.namelist() if n.endswith('/visual.skellui')]
                            m,_,pack=graph_contract(product)
                            assert len(names)==1 and z.read(names[0])==encode_layout(designed,m,product.spec['product_uuid'])
                            assert z.read(names[0].replace('visual.skellui','instant.skellgraph'))==pack
                            assert z.read('studio.forgepreset')==product.preset()
                        print('PASS: installed designed Unified export',flush=True)
        with patch('skellforge.studio_app.messagebox.askyesno',return_value=True):
            app.create(True)
        app.root.update();assert len(app.session.values)==21
        if '--smoke' in sys.argv:
            (root/'smoke-result.json').write_text(json.dumps({'gui':'pass','compiled_dll':'pass','offline_ab':'pass','recall':'pass'}))
    finally:
        with patch('skellforge.studio_app.messagebox.askyesno',return_value=True):app._close()
else:
    from skellforge.studio_app import main
    main()
'''
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True);p.add_argument('--instant-kit',type=Path);a=p.parse_args()
    if sys.platform!='win32':raise RuntimeError('Windows build only')
    import tkinter
    base=Path(sys.base_prefix);out=a.out.resolve();out.parent.mkdir(parents=True,exist_ok=True);out.mkdir()
    runtime=out/'runtime';runtime.mkdir()
    for name in ('Lib','DLLs','tcl'):
        src=base/name
        if not src.is_dir():raise RuntimeError('Installed runtime incomplete: '+name)
        shutil.copytree(src,runtime/name,ignore=shutil.ignore_patterns('__pycache__','site-packages','test','tests','*.pyc'))
    for src in base.iterdir():
        if src.is_file() and (src.suffix.lower()=='.dll' or src.name.lower() in ('python.exe','pythonw.exe','license.txt','news.txt')):
            shutil.copy2(src,runtime/src.name)
    for name in ('python.exe','pythonw.exe','LICENSE.txt'):
        if not (runtime/name).is_file():raise RuntimeError('Missing runtime file: '+name)
    root=Path(__file__).resolve().parents[1]
    shutil.copytree(root/'skellforge',out/'app'/'skellforge',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    (out/'studio_boot.py').write_text(BOOT,encoding='utf-8')
    if a.instant_kit:
        sys.path.insert(0,str(root))
        from skellforge.studio_instant_vst3 import verify_kit
        verify_kit(a.instant_kit);shutil.copytree(a.instant_kit,out/'native-kit')
    build=out.parent/(out.name+'-launcher-build');build.mkdir()
    # Compile the shared engine once at distribution build time, never on the user's PC.
    subprocess.run([sys.executable,'-m','skellforge.factory_instant',str(build/'instant')],cwd=root,check=True,timeout=30)
    subprocess.run(['cmake','-S',str(build/'instant'),'-B',str(build/'instant-build'),'-A','x64'],check=True,timeout=120)
    subprocess.run(['cmake','--build',str(build/'instant-build'),'--config','Release'],check=True,timeout=120)
    shutil.copy2(build/'instant-build'/'Release'/'forge-instant.dll',runtime/'forge-instant.dll')
    subprocess.run([sys.executable,'-m','skellforge.factory_signal_plugin',str(build/'signal')],cwd=root,check=True,timeout=30)
    subprocess.run(['cmake','-S',str(build/'signal'),'-B',str(build/'signal-build'),'-A','x64'],check=True,timeout=120)
    subprocess.run(['cmake','--build',str(build/'signal-build'),'--config','Release'],check=True,timeout=120)
    shutil.copy2(build/'signal-build'/'Release'/'forge-signal.dll',runtime/'forge-signal.dll')
    subprocess.run([sys.executable,'-c','from skellforge.factory_unified_product import emit; import sys; emit(sys.argv[1])',str(build/'unified')],cwd=root,check=True,timeout=30)
    subprocess.run(['cmake','-S',str(build/'unified'),'-B',str(build/'unified-build'),'-A','x64'],check=True,timeout=120)
    subprocess.run(['cmake','--build',str(build/'unified-build'),'--config','Release'],check=True,timeout=120)
    shutil.copy2(build/'unified-build'/'Release'/'forge-unified.dll',runtime/'forge-unified.dll')
    (build/'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.20)\nproject(StudioLauncher LANGUAGES CXX)\nadd_executable(Studio WIN32 launcher.cpp)\ntarget_compile_features(Studio PRIVATE cxx_std_17)\nset_property(TARGET Studio PROPERTY MSVC_RUNTIME_LIBRARY MultiThreaded)\nadd_executable(Setup WIN32 launcher.cpp)\ntarget_compile_features(Setup PRIVATE cxx_std_17)\ntarget_compile_definitions(Setup PRIVATE FORGE_SETUP=1)\nset_property(TARGET Setup PROPERTY MSVC_RUNTIME_LIBRARY MultiThreaded)\n',encoding='utf-8')
    shutil.copy2(root/'tools'/'studio_launcher.cpp',build/'launcher.cpp')
    subprocess.run(['cmake','-S',str(build),'-B',str(build/'build'),'-A','x64'],check=True,timeout=120)
    subprocess.run(['cmake','--build',str(build/'build'),'--config','Release'],check=True,timeout=120)
    exe=out/'SkellForge Studio.exe';shutil.copy2(build/'build'/'Release'/'Studio.exe',exe)
    setup=out/'SkellForge Setup.exe';shutil.copy2(build/'build'/'Release'/'Setup.exe',setup)
    subprocess.run([str(exe),'--smoke'],check=True,timeout=260,cwd=out)
    result=json.loads((out/'smoke-result.json').read_text())
    if result!={'gui':'pass','compiled_dll':'pass','offline_ab':'pass','recall':'pass'}:raise RuntimeError('Incomplete smoke')
    kit_note=' Bundled Instant VST3 export requires no compiler.' if a.instant_kit else ' This package does not include the Instant VST3 kit.'
    (out/'README.txt').write_text('Extract the entire folder. Open SkellForge Setup.exe for per-user installation, or open SkellForge Studio.exe for portable use. Python/Tk and bundled generic, Signal and Unified runtimes included. Instant audition requires no compiler. Advanced generated DLL compilation requires installed Visual Studio C++ build tools and CMake. This is a DEV workbench; Custom native VST3 export needs the pinned SkellNative checkout and local complete Steinberg SDK. UI DESIGN allows bound knob/fader/label layout editing and visual ZIP recall; designed export requires a scope-qualified SKFGUI01 native kit. Expanded kits support generic, qualified Signal versions and Unified graph resources; Grasp Pro retains its original editor. Layout Kit is an offline graph/layout candidate. DSP GRAPH constructs generic and Unified serial drafts and opens catalog presets; structural changes create a new product identity. Live device processing is not yet implemented.\n'+kit_note+'\n',encoding='utf-8')
    entries={x.relative_to(out).as_posix():hashlib.sha256(x.read_bytes()).hexdigest() for x in out.rglob('*') if x.is_file() and '__pycache__' not in x.parts}
    (out/'package-sha256.json').write_text(json.dumps(entries,indent=2),encoding='utf-8')
    subprocess.run([str(setup),'--smoke'],check=True,timeout=260,cwd=out)
    archive=out.parent/'SkellForge-Studio-Windows-x64-DEV.zip'
    with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for name in sorted(entries):z.write(out/name,name)
        z.write(out/'package-sha256.json','package-sha256.json')
    with zipfile.ZipFile(archive) as z:
        if z.testzip() or set(z.namelist())!=set(entries)|{'package-sha256.json'}:raise RuntimeError('Incomplete distribution ZIP')
        if any(hashlib.sha256(z.read(name)).hexdigest()!=digest for name,digest in entries.items()):
            raise RuntimeError('Distribution ZIP hash mismatch')
    print('PASS actual packaged executable, Tk startup, DLL build, offline A/B and recall')
    print('PASS per-user setup, versioned verified copy, shortcut and installed Instant launch without compiler on PATH')
    print('PASS complete distribution ZIP including hidden templates')
if __name__=='__main__':main()
