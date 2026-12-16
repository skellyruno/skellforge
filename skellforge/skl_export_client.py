"""SkellForge CLI boundary to an explicitly trusted, clean, pinned SKL checkout.
No dependency download, project-driven code loading, automatic installation or release.
"""
import json, pathlib, re, subprocess, sys

def export_gain(root, revision, manifest, destination):
    root=pathlib.Path(root).resolve();manifest=pathlib.Path(manifest).resolve();destination=pathlib.Path(destination).absolute()
    if not re.fullmatch(r'[0-9a-f]{40}',revision):raise ValueError('full trusted SKL commit pin required')
    if not manifest.is_file() or destination.exists() or destination.is_symlink():raise ValueError('existing manifest and new destination required')
    def git(*args):return subprocess.check_output(['git','-C',str(root),*args],text=True,timeout=15).strip()
    if git('rev-parse','HEAD')!=revision or git('status','--porcelain','--untracked-files=no'):
        raise ValueError('SKL checkout does not match the clean pinned revision')
    script=root/'integration/unified_export/export.py'
    if not script.is_file() or script.is_symlink():raise ValueError('trusted checkout lacks the unified exporter')
    subprocess.run([sys.executable,str(script),str(manifest),str(destination)],cwd=root,check=True,timeout=240)
    with (destination/'qualification.json').open('rb') as f:raw=f.read(262145)
    if len(raw)>262144:raise ValueError('oversized qualification receipt')
    receipt=json.loads(raw)
    if receipt.get('schema')!='skl.unified.gain.dev.v1' or receipt.get('formats')!=['skl','vst3','clap'] or receipt.get('production_approved') is not False or receipt.get('physical_daw_tested') is not False or receipt.get('realtime_certified') is not False:
        raise ValueError('unexpected qualification receipt')
    return receipt
