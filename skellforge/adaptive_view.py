"""Adaptive discovery for authored IIR banks and polynomial waveshapers."""
import json
from . import adaptive_discovery as iir, polynomial_discovery as poly, biquad_discovery as biquad, nonlinear_approx as nonlinear, rational_discovery as rational

def show(parent):
    import tkinter as tk
    from tkinter import ttk,filedialog
    top=tk.Toplevel(parent);top.title('Forge | Adaptive Discovery');top.geometry('840x580');top.minsize(700,490)
    bg='#101514';panel='#19221f';green='#a3ed7b';white='#e5eae5';muted='#a3b0a6';top.configure(bg=bg)
    tk.Label(top,text='PREDICTIVE DISCOVERY  /  R12',bg=bg,fg=green,font=('Segoe UI',15,'bold')).pack(anchor='w',padx=16,pady=(12,2))
    tk.Label(top,text='Exact-real structure • bounded floating-point error • no automatic promotion',bg=bg,fg=muted).pack(anchor='w',padx=16)
    mode=tk.StringVar(value='IIR bank');modes={'IIR bank':{'poles':[.5,.5,.75,.5,-.5,-.5],'gains':[.125,.25,.125,.125,-.125,.25],'amplitude':1.,'budget':1e-9},'Polynomial':{'coefficients':[0,.75,0,-.25,0,.0625,0,-.015625],'amplitude':1.,'budget':1e-10},'Biquad cascade':{'sections':[[.5,0.,-.125,-.75,.125],[.25,.25,0.,-.5,.125]],'amplitude':1.,'budget':1e-8},'Tanh table':{'domain':4.,'budget':1e-5},'Rational tanh':{'function':'tanh','domain':4.,'budget':1e-6},'Rational exp':{'function':'exp-negative','domain':4.,'budget':1e-6}}
    bar=tk.Frame(top,bg=bg);bar.pack(fill='x',padx=16,pady=10)
    style=ttk.Style(top);style.configure('Adaptive.TCombobox',fieldbackground=panel,foreground=white,background=panel);style.map('Adaptive.TCombobox',fieldbackground=[('readonly',panel)],foreground=[('readonly',white)]);box=ttk.Combobox(bar,textvariable=mode,values=tuple(modes),state='readonly',width=18,style='Adaptive.TCombobox');box.pack(side='left')
    config=tk.Text(top,height=6,bg=panel,fg=white,insertbackground=white,font=('Consolas',10),wrap='word');config.pack(fill='x',padx=16)
    style=ttk.Style(top);style.configure('Adaptive.Treeview',background=panel,fieldbackground=panel,foreground=white,rowheight=29);style.configure('Adaptive.Treeview.Heading',background=bg,foreground=white)
    tree=ttk.Treeview(top,columns=('mul','add','states','error','result'),show='tree headings',height=5,style='Adaptive.Treeview');tree.heading('#0',text='Candidate');tree.column('#0',width=150,stretch=True)
    for k,t,w in [('mul','Multiplies',75),('add','Adds',60),('states','States',60),('error','Error bound',125),('result','Certificate',85)]:tree.heading(k,text=t);tree.column(k,width=w,anchor='center',stretch=True)
    tree.pack(fill='both',expand=True,padx=16,pady=(12,0));tree.tag_configure('selected',foreground=green);tree.tag_configure('reject',foreground='#e3ad92')
    info=tk.StringVar();top.result=None
    tk.Label(top,textvariable=info,bg=bg,fg=green,wraplength=650,justify='left',anchor='w').pack(fill='x',padx=16,pady=12)
    def check():
        top.result=None;tree.delete(*tree.get_children())
        try:
            module={'IIR bank':iir,'Polynomial':poly,'Biquad cascade':biquad,'Tanh table':nonlinear,'Rational tanh':rational,'Rational exp':rational}[mode.get()];c=module.contract(**json.loads(config.get('1.0','end')));d=module.discover(c);best=d['selected'];top.result=d
            display=d['candidates']
            if mode.get().startswith('Rational'):
                display=[best]+sorted([r for r in display if r!=best],key=lambda r:(not r['certificate']['accepted'],r['certificate']['multiplications']+r['certificate']['additions']+8*r['certificate']['divisions']))[:14]
            for r in display:
                cert=r['certificate'];sel=r==best;tree.insert('','end',text=((f"degree {r['plan']['degree']} / reduce {r['plan']['reductions']}" if mode.get().startswith('Rational') else r['plan']['name']) if mode.get()!='Tanh table' else str(r['plan']['steps_per_unit'])+' steps/unit')+('  ★' if sel else ''),values=(cert['multiplications'],cert['additions'],cert.get('state_count','—'),f"{cert.get('difference_bound_vs_original',cert['absolute_error_bound']):.3e}",'PASS' if cert['accepted'] else 'REJECT'),tags=('selected' if sel else 'reject' if not cert['accepted'] else '',))
            b=best['certificate'];orig=d['candidates'][0]['certificate'];detail=(f"{b['table_bytes']} bytes  |  {best['plan']['steps_per_unit']} steps/unit" if mode.get()=='Tanh table' else f"{orig['multiplications']} → {b['multiplications']} multiplies/sample");
            if mode.get().startswith('Rational'):detail=f"degree {best['plan']['degree']}, {best['plan']['reductions']} reductions, {b['divisions']} divisions, zero table bytes; {len(d['candidates'])} candidates"
            info.set(f"{best['plan']['name']}  |  {detail}.\n{'Paired bound vs original zero-reset cascade.' if mode.get()=='Biquad cascade' else 'Certified for this authored domain only.'} Actual speed must be measured; no shipping changes.")
        except Exception as exc:info.set('ABSTAINED — '+str(exc))
    def reset(*_):config.delete('1.0','end');config.insert('1.0','{\n'+',\n'.join('  '+json.dumps(k)+': '+json.dumps(v) for k,v in modes[mode.get()].items())+'\n}');check()
    def save():
        check()
        if top.result is None:return
        dest=filedialog.asksaveasfilename(parent=top,defaultextension='.json',filetypes=[('Adaptive contract','*.json')]);
        if dest:
            try:
                with open(dest,'x',encoding='utf-8') as f:json.dump(top.result,f,indent=2);f.write('\n')
                info.set('Saved independently checked ledger.')
            except Exception as exc:info.set('Export refused — '+str(exc))
    box.bind('<<ComboboxSelected>>',reset);tk.Button(bar,text='DISCOVER & CERTIFY',command=check,bg='#26382b',fg=green,relief='flat',padx=12,pady=5).pack(side='left',padx=8);tk.Button(bar,text='EXPORT LEDGER',command=save,bg='#26382b',fg=green,relief='flat',padx=12,pady=5).pack(side='right')
    top.adaptive_mode=mode;top.adaptive_config=config;top.check_adaptive=check;top.reset_adaptive=reset;reset();return top
