"""Experimental filter discovery workspace; no imported code executed."""
from . import filter_discovery as fd
import json

def show(parent):
    import tkinter as tk
    from tkinter import filedialog,ttk
    top=tk.Toplevel(parent);top.title('Forge | Computational Discovery');top.geometry('840x610');top.minsize(700,490)
    bg='#101514';panel='#19221f';green='#a3ed7b';white='#e5eae5';muted='#a3b0a6';top.configure(bg=bg)
    tk.Label(top,text='COMPUTATIONAL DISCOVERY  /  FIR V1',bg=bg,fg=green,font=('Segoe UI',15,'bold')).pack(anchor='w',padx=16,pady=(12,2))
    tk.Label(top,text='Fixed coefficients • exact-real transfer • certified absolute numerical error',bg=bg,fg=muted).pack(anchor='w',padx=16)
    tk.Label(top,text='Tap coefficients (JSON array, lag zero first)',bg=bg,fg=white).pack(anchor='w',padx=16,pady=(12,3))
    taps=tk.Text(top,height=3,bg=panel,fg=white,insertbackground=white,font=('Consolas',10),wrap='word');taps.pack(fill='x',padx=16);taps.insert('1.0',json.dumps([.0625,.125,.1875,.25,.1875,.125,.0625]))
    fields=tk.Frame(top,bg=bg);fields.pack(fill='x',padx=16,pady=8);entries={}
    for key,label,value in [('amplitude','Max |input|','1.0'),('budget','Error budget','1e-10')]:
        tk.Label(fields,text=label,bg=bg,fg=white).pack(side='left',padx=(0,6));e=tk.Entry(fields,width=14,bg=panel,fg=white,insertbackground=white);e.insert(0,value);e.pack(side='left',padx=(0,20));entries[key]=e
    bar=tk.Frame(top,bg=bg);bar.pack(fill='x',padx=16,pady=(0,8));status=tk.StringVar(value='Ready — select an error budget and discover candidates.');top.discovery_result=None
    style=ttk.Style(top);style.configure('Discovery.Treeview',background=panel,fieldbackground=panel,foreground=white,rowheight=25);style.configure('Discovery.Treeview.Heading',background=bg,foreground=white)
    tree=ttk.Treeview(top,columns=('mul','add','error','result'),show='tree headings',height=8,style='Discovery.Treeview');tree.heading('#0',text='Candidate');tree.column('#0',width=140,stretch=True)
    for key,title,width in [('mul','Multiplies',85),('add','Adds',65),('error','Error bound',140),('result','Certificate',115)]:tree.heading(key,text=title);tree.column(key,width=width,anchor='center',stretch=True)
    tree.pack(fill='both',expand=True,padx=16);tree.tag_configure('selected',foreground=green);tree.tag_configure('rejected',foreground='#e3ad92')
    tk.Label(top,textvariable=status,bg=bg,fg=green,wraplength=760,justify='left',anchor='w').pack(fill='x',padx=16,pady=10)
    def check():
        top.discovery_result=None;tree.delete(*tree.get_children())
        try:
            c=fd.contract(json.loads(taps.get('1.0','end')),float(entries['amplitude'].get()),float(entries['budget'].get()));d=fd.discover(c);best=d['selected'];fd.verify(c,best['plan'],best['certificate']);top.discovery_result=d
            for row in d['candidates']:
                cert=row['certificate'];selected=row==best;tree.insert('','end',text=row['plan']['name']+('  ★' if selected else ''),values=(cert['multiplications'],cert['additions'],f"{cert['absolute_error_bound']:.3e}",'PASS' if cert['accepted'] else 'REJECT'),tags=('selected' if selected else 'rejected' if not cert['accepted'] else '',))
            status.set(f"Selected {best['plan']['name']} — {best['certificate']['multiplications']} multiplies; {'exact real transfer' if best['certificate']['exact_transfer'] else 'bounded approximation'}. Ranking is a cost hypothesis, not measured performance.")
        except Exception as exc:status.set('ABSTAINED — '+str(exc))
    def export():
        check()
        if top.discovery_result is None:return
        dest=filedialog.asksaveasfilename(parent=top,defaultextension='.json',filetypes=[('Discovery contract','*.json')]);
        if dest:
            try:
                with open(dest,'x',encoding='utf-8') as out:json.dump(top.discovery_result,out,indent=2);out.write('\n')
                status.set('Saved verified candidate ledger.')
            except Exception as exc:status.set('Export refused — '+str(exc))
    tk.Button(bar,text='DISCOVER & CERTIFY',command=check,bg='#26382b',fg=green,relief='flat',padx=12,pady=5).pack(side='left')
    from . import adaptive_view
    tk.Button(bar,text='ADAPTIVE / IIR & NONLINEAR',command=lambda:adaptive_view.show(top),bg='#26382b',fg=green,relief='flat',padx=12,pady=5).pack(side='left',padx=8)
    tk.Button(bar,text='EXPORT LEDGER',command=export,bg='#26382b',fg=green,relief='flat',padx=12,pady=5).pack(side='right')
    top.check_discovery=check;top.discovery_entries=entries;top.discovery_taps=taps;check();return top
