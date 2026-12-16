"""Per-user offline Studio installation from the complete distribution.

Verify every manifest entry, keep previous versions, no admin, network,
system PATH changes or automatic plugin installation.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path,PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile

def manifest(source):
    source=Path(source).resolve()
    raw=(source/'package-sha256.json').read_bytes()
    if len(raw)>2_000_000:raise ValueError('Oversized package manifest')
    def unique(pairs):
        result={}
        for k,v in pairs:
            if k in result:raise ValueError('Duplicate manifest path')
            result[k]=v
        return result
    entries=json.loads(raw,object_pairs_hook=unique)
    if not isinstance(entries,dict) or not 1<=len(entries)<=10000:raise ValueError('Invalid package manifest')
    required={'SkellForge Studio.exe','runtime/python.exe','runtime/pythonw.exe','runtime/forge-instant.dll','studio_boot.py'}
    if not required<=entries.keys():raise ValueError('Incomplete Studio package')
    seen=set()
    for name,digest in entries.items():
        parts=name.split('/')
        if not name or len(name)>240 or any(not p or p in ('.','..') or p.endswith((' ','.')) or any(c in p for c in '\\:<>"|?*\x00') for p in parts):
            raise ValueError('Unsafe manifest path')
        key=name.casefold()
        if key in seen or key=='package-sha256.json':raise ValueError('Conflicting manifest path')
        seen.add(key)
        if not isinstance(digest,str) or not re.fullmatch('[a-f0-9]{64}',digest):raise ValueError('Invalid package hash')
    return raw,entries

def check(root,entries):
    root=Path(root).resolve()
    for name,digest in entries.items():
        path=root/PurePosixPath(name)
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError('Missing or unsafe distribution file: '+name)
        if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
            raise ValueError('Distribution file hash mismatch: '+name)

def install_to(source,base):
    source=Path(source).resolve();base=Path(base).resolve()
    raw,entries=manifest(source);check(source,entries)
    version=hashlib.sha256(raw).hexdigest()[:16]
    dest=base/version
    if dest==source or dest.is_relative_to(source):raise ValueError('Install outside the extracted package')
    base.mkdir(parents=True,exist_ok=True)
    if dest.exists():
        if dest.is_symlink() or not dest.is_dir():raise ValueError('Unsafe install destination')
        if (dest/'package-sha256.json').read_bytes()!=raw:raise ValueError('Existing version manifest differs')
        check(dest,entries)
        return dest
    # Stage next to the destination, publish only after every hash matches.
    with tempfile.TemporaryDirectory(prefix='.forge-setup-',dir=base) as tmp:
        stage=Path(tmp)/'studio';stage.mkdir()
        for name in entries:
            target=stage/PurePosixPath(name);target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(source/PurePosixPath(name),target)
        (stage/'package-sha256.json').write_bytes(raw);check(stage,entries)
        if dest.exists():raise FileExistsError(dest)
        stage.rename(dest)
    return dest

def create_shortcut(installed,folder):
    # Use the built-in Windows Shell COM object through Windows PowerShell.
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    path=folder/('SkellForge Studio DEV '+installed.name+'.lnk')
    if path.exists():return path
    ps=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    env=dict(os.environ,FORGE_LINK=str(path),FORGE_EXE=str(installed/'SkellForge Studio.exe'),FORGE_DIR=str(installed))
    command="$ErrorActionPreference='Stop'; $s=New-Object -ComObject WScript.Shell; $l=$s.CreateShortcut($env:FORGE_LINK); $l.TargetPath=$env:FORGE_EXE; $l.WorkingDirectory=$env:FORGE_DIR; $l.Save()"
    subprocess.run([str(ps),'-NoProfile','-NonInteractive','-Command',command],env=env,check=True,timeout=30,creationflags=subprocess.CREATE_NO_WINDOW)
    if not path.is_file():raise RuntimeError('Shortcut was not created')
    return path

def setup(source,smoke=False):
    if sys.platform!='win32':raise RuntimeError('Windows installer only')
    if smoke:
        with tempfile.TemporaryDirectory(prefix='forge-install-test-') as tmp:
            root=Path(tmp);installed=install_to(source,root/'versions')
            if install_to(source,root/'versions')!=installed:raise RuntimeError('Version recall failed')
            create_shortcut(installed,root/'shortcuts')
            # No developer toolchain on PATH during the installed launch.
            env=dict(os.environ,PATH=str(Path(os.environ['SystemRoot'])/'System32'))
            subprocess.run([str(installed/'SkellForge Studio.exe'),'--instant-smoke'],env=env,check=True,timeout=180,cwd=installed)
        return
    import tkinter as tk
    from tkinter import messagebox
    app=tk.Tk();app.withdraw()
    try:
        base=Path(os.environ['LOCALAPPDATA'])/'SkellForge'/'Studio'/'versions'
        if not messagebox.askyesno('Install SkellForge Studio DEV','Install a verified copy for your Windows user?\n\n'+str(base)+'\n\nPrevious versions and existing plugins remain unchanged.',parent=app):return
        installed=install_to(source,base)
        try:
            create_shortcut(installed,Path(os.environ['APPDATA'])/'Microsoft'/'Windows'/'Start Menu'/'Programs'/'SkellForge')
            note='Start Menu shortcut created.'
        except (OSError,RuntimeError,subprocess.SubprocessError) as e:
            note='Installed, but Start Menu shortcut failed: '+str(e)
        if messagebox.askyesno('Studio installed',str(installed)+'\n\n'+note+'\n\nOpen Studio now?',parent=app):
            subprocess.Popen([str(installed/'SkellForge Studio.exe')],cwd=installed)
    except Exception as e:messagebox.showerror('Setup failed',str(e),parent=app)
    finally:app.destroy()
