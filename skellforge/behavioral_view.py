"""Explicit domain entry and independently checked behavioral report."""
from . import behavioral_ir as bi, shared_contract as sc

def show(parent,path,doc,g):
    import tkinter as tk
    from tkinter import filedialog
    import json
    top=tk.Toplevel(parent);top.title('Forge | Behavioral Intelligence');top.geometry('940x620');top.minsize(760,460)
    bg='#101514';panel='#19221f';green='#a3ed7b';white='#e5eae5';muted='#a3b0a6';top.configure(bg=bg)
    tk.Label(top,text='BEHAVIORAL INTELLIGENCE  /  V1',bg=bg,fg=green,font=('Segoe UI',15,'bold')).pack(anchor='w',padx=16,pady=(12,2))
    tk.Label(top,text='Declare a sample domain; infer a sufficient state invariant or enter one manually. No imported-DSP equivalence.',bg=bg,fg=muted,wraplength=740,justify='left').pack(anchor='w',padx=16)
    form=tk.Frame(top,bg=bg);form.pack(fill='x',padx=16,pady=10)
    entries={}
    def fields(key,label,lo,hi,row):
        tk.Label(form,text=label,bg=bg,fg=white).grid(row=row,column=0,sticky='w',pady=2)
        entries[key]=[]
        for col,value in enumerate((lo,hi),1):
            e=tk.Entry(form,width=15,bg=panel,fg=white,insertbackground=white);e.insert(0,str(value));e.grid(row=row,column=col,padx=5,pady=2);entries[key].append(e)
    fields('sample','Sample input',-1,1,0);fields('output','Output bound',-100,100,1)
    tk.Label(top,text='State bounds (JSON object; review before checking)',bg=bg,fg=muted).pack(anchor='w',padx=16)
    state_frame=tk.Frame(top,bg=panel);state_frame.pack(fill='x',padx=16,pady=4)
    state=tk.Text(state_frame,height=5,bg=panel,fg=white,insertbackground=white,font=('Consolas',10),wrap='none');scroll=tk.Scrollbar(state_frame,command=state.yview);state.configure(yscrollcommand=scroll.set);scroll.pack(side='right',fill='y');state.pack(side='left',fill='both',expand=True)
    rows=[f'  {json.dumps(k)}: {json.dumps([min(-100,v),max(100,v)])}' for k,v in sorted(g['states'].items())]
    state.insert('1.0','{\n'+',\n'.join(rows)+'\n}')
    bar=tk.Frame(top,bg=bg);bar.pack(fill='x',padx=16,pady=6)
    result=tk.Text(top,bg=panel,fg=white,font=('Consolas',10),wrap='word',state='disabled');result.pack(fill='both',expand=True,padx=16,pady=(0,12))
    top.behavior_result=None
    def write(text):result.configure(state='normal');result.delete('1.0','end');result.insert('1.0',text);result.configure(state='disabled')
    def check():
        top.behavior_result=None
        try:
            domain={k:[float(e.get()) for e in es] for k,es in entries.items()};domain['states']=json.loads(state.get('1.0','end'));out,cert=bi.optimize(g,doc,path,domain);bi.verify(g,out,cert,doc,path);top.behavior_result=(out,cert)
            ev=cert['candidate_bounds']['evidence'];lines=['ACCEPTED — independent ordered semantic check','',f"Arithmetic per sample: {cert['arithmetic_before']} → {cert['arithmetic_after']}",f"Original parameter ABI: {', '.join(cert['parameter_order']) or '(none)'}",f"State bytes: {8*len(cert['state_order'])}",'',f"Proven output interval: {ev['output']}",'Next-state intervals:']
            lines += [f'  {k}: {v}' for k,v in ev['next_state'].items()];lines += ['', 'Guarantee: finite output and inductive state bounds within the declared domain.', 'Not a stability, timing, or imported-plugin sound certification.'];write('\n'.join(lines))
        except Exception as exc:write('ABSTAINED — '+str(exc))
    def export():
        check()
        if top.behavior_result is None:return
        dest=filedialog.asksaveasfilename(parent=top,defaultextension='.json',filetypes=[('Behavior bundle','*.json')])
        if dest:
            try:
                out,cert=top.behavior_result;sc.write(dest,{'original':g,'optimized':out,'certificate':cert})
            except Exception as exc:write('Export rejected: '+str(exc))
    def auto():
        from . import domain_runtime as dr
        top.behavior_result=None
        try:
            inferred=dr.infer(g,doc,path,[float(e.get()) for e in entries['sample']]);domain=inferred['certificate']['domain']
            for e,v in zip(entries['output'],domain['output']):e.delete(0,'end');e.insert(0,str(v))
            state.delete('1.0','end');state.insert('1.0','{\n'+',\n'.join('  '+json.dumps(k)+': '+json.dumps(v) for k,v in sorted(domain['states'].items()))+'\n}');check()
            if top.behavior_result is not None:
                result.configure(state='normal');result.insert('1.0',f"Inferred invariant in {inferred['attempts']} candidate boxes.\n\n");result.configure(state='disabled')
        except Exception as exc:write('ABSTAINED — '+str(exc))
    def export_rune():
        import zipfile,hashlib
        from . import rune_graph
        check()
        if top.behavior_result is None:return
        try:
            out,cert=top.behavior_result;recipe,adapter,meta=rune_graph.lower(g,out,cert,doc,path)
            dest=filedialog.asksaveasfilename(parent=top,defaultextension='.zip',filetypes=[('Checked Rune source kit','*.zip')])
            if not dest:return
            data={'Graph.rune.skell':recipe.encode(),'Graph.cpp':adapter.encode(),'metadata.json':json.dumps(meta,indent=2).encode(),'certificate.json':json.dumps(cert,indent=2).encode(),'original.json':json.dumps(g,indent=2).encode(),'optimized.json':json.dumps(out,indent=2).encode()}
            report={'status':'source only; actual compiler required; not a VST3','files':{k:hashlib.sha256(v).hexdigest() for k,v in data.items()}}
            with zipfile.ZipFile(dest,'x',zipfile.ZIP_DEFLATED) as z:
                for k,v in data.items():z.writestr(k,v)
                z.writestr('qualification.json',json.dumps(report,indent=2))
            with zipfile.ZipFile(dest) as z:
                if z.testzip() or any(z.read(k)!=v for k,v in data.items()):raise ValueError('Source kit verification failed')
            write('Checked Rune source kit exported. Compile with pinned SkellLang --no-opt and strict FP. Not a VST3 or shipping ABI.')
        except Exception as exc:write('Export rejected: '+str(exc))
    tk.Button(bar,text='AUTO DOMAIN',command=auto,bg='#26382b',fg=green,relief='flat',padx=8,pady=5).pack(side='left',padx=(0,6))
    tk.Button(bar,text='CHECK & OPTIMIZE' ,command=check,bg='#26382b',fg=green,relief='flat',padx=12,pady=5).pack(side='left')
    from . import discovery_view
    tk.Button(bar,text='FILTER DISCOVERY',command=lambda:discovery_view.show(top),bg='#26382b',fg=green,relief='flat',padx=12,pady=5).pack(side='left',padx=8)
    tk.Button(bar,text='RUNE SOURCE KIT',command=export_rune,bg='#26382b',fg=green,relief='flat',padx=8,pady=5).pack(side='right',padx=4)
    tk.Button(bar,text='EXPORT VERIFIED BUNDLE',command=export,bg='#26382b',fg=green,relief='flat',padx=12,pady=5).pack(side='right')
    top.infer_behavior=auto;top.export_rune=export_rune;top.check_behavior=check;top.behavior_entries=entries;top.behavior_state=state;write('Ready — review the suggested bounds and explicitly check them.');return top
