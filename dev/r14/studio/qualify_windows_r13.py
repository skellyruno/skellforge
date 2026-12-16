"""Opt-in Windows qualification on the extracted package. No permanent install or DAW launch.
Run bundled runtime/python.exe qualify_windows_r13.py NEW_REPORT.json.
"""
import argparse,hashlib,json,os,subprocess,sys,tempfile,time,zipfile
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('report',type=Path);a=p.parse_args()
 if sys.platform!='win32':raise SystemExit('Requires a visible Windows desktop and bundled Windows runtime')
 dest=a.report.resolve()
 if dest.exists() or dest.is_relative_to(ROOT):raise SystemExit('Choose a new report outside the extracted package')
 sys.path.insert(0,str(ROOT/'app'))
 from skellforge.studio_install import manifest,check,install_to,create_shortcut
 from skellforge.studio_workbench import Session
 from skellforge.studio_visual import default_layout
 from skellforge.studio_instant_vst3 import graph_contract,verify_kit,kit_root
 from skellforge.visual_candidate import export_candidate
 from skellforge.visual_layout_abi import export_resource
 from skellforge.tk_asset_preview import prepare,show
 report={'schema':1,'package_manifest_sha256':None,'checks':[],'physical_fl_studio':'NOT_RUN','designed_vst3':'NOT_RUN','release_qualified':False}
 def test(name,fn):
  start=time.monotonic()
  try:fn();status='PASS';error=None
  except Exception as e:status='FAIL';error=str(e)[:12000]
  report['checks'].append({'name':name,'status':status,'seconds':time.monotonic()-start,'error':error});print(name,status,error or '',flush=True)
 def integrity():
  raw,entries=manifest(ROOT);check(ROOT,entries);report['package_manifest_sha256']=hashlib.sha256(raw).hexdigest()
 test('package integrity',integrity)
 if report['checks'][-1]['status']=='PASS':
  def smoke():
   # Existing ordinary Instant build/validator/audition smoke, actual Windows executables.
   env=dict(os.environ,PATH=str(Path(os.environ['SystemRoot'])/'System32'))
   r=subprocess.run([str(ROOT/'SkellForge Studio.exe'),'--instant-smoke'],cwd=ROOT,env=env,timeout=1200,check=False)
   if r.returncode:raise RuntimeError('Instant smoke exit '+str(r.returncode))
  def stage():
   raw,entries=manifest(ROOT)
   with tempfile.TemporaryDirectory() as t:
    b=Path(t);installed=install_to(ROOT,b/'versions');check(installed,entries)
    if install_to(ROOT,b/'versions')!=installed:raise RuntimeError('Version recall')
    create_shortcut(installed,b/'shortcuts')
  def layout():
   s=Session('Build a plugin with EQ');doc=default_layout(s);doc['components'][0]['x']+=2;m,_,pack=graph_contract(s);kit=verify_kit(kit_root());before=s.preset()
   with tempfile.TemporaryDirectory() as t:
    z=Path(t)/'layout.zip';result=export_candidate(s,doc,z)
    with zipfile.ZipFile(z) as f:
     if f.testzip() or f.read('instant.skellgraph')!=pack or f.read('studio.forgepreset')!=before:raise RuntimeError('Graph changed')
    if result['validator']!='NOT_RUN':raise RuntimeError('Mislabelled candidate')
   if 'visual_layout_abi' in kit:raise RuntimeError('Unexpected adapter capability; independent qualification needed')
   try:export_resource(doc,m,s.spec['product_uuid'],pack,kit)
   except ValueError as e:
    if 'does not support designed layouts' not in str(e):raise
   else:raise RuntimeError('Old kit accepted designed export')
  def offline():
   import tkinter as tk
   root=tk.Tk();root.withdraw()
   try:
    with patch.dict(sys.modules,{'PIL':None}):data=prepare(ROOT/'qa/asset_demo.zip');top=show(root,data);top.update();assert len(top.preview_report['controls'])==12;top.destroy()
   finally:root.destroy()
  test('temporary installer staging and shortcut',stage);test('visual layout kit and legacy guard',layout);test('no-Pillow Tk render',offline);test('ordinary Instant Windows launch, audio, validator',smoke)
 with dest.open('x',encoding='utf-8') as f:json.dump(report,f,indent=2)
 return 0 if all(r['status']=='PASS' for r in report['checks']) else 1
if __name__=='__main__':raise SystemExit(main())
