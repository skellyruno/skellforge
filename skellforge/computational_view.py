"""Read-only graph inspection and certified optimization in the Forge workspace."""
from . import computational_ir as ci,shared_contract as sc

def show(parent,path,doc,graph):
    import tkinter as tk
    from tkinter import filedialog,ttk
    original=ci.validate(graph,doc,path);optimized,cert=ci.optimize(graph,doc,path);ci.verify(original,optimized,cert,doc,path)
    top=tk.Toplevel(parent);top.title('Forge | Unified Computation');top.geometry('940x630');top.minsize(760,490);bg='#101514';panel='#19221f';green='#a3ed7b';white='#e5eae5';muted='#a3b0a6';top.configure(bg=bg)
    tk.Label(top,text='UNIFIED COMPUTATION  /  GRAPH V1',bg=bg,fg=green,font=('Segoe UI',15,'bold')).pack(anchor='w',padx=16,pady=(12,2))
    tk.Label(top,text='Explicit authored graph • binary64 • simultaneous state updates • not recovered original DSP',bg=bg,fg=muted).pack(anchor='w',padx=16)
    bar=tk.Frame(top,bg=bg);bar.pack(fill='x',padx=16,pady=12)
    mode=tk.StringVar(value='Original');status=tk.StringVar();top.graph_mode=mode;top.graph_certificate=cert
    canvas_frame=tk.Frame(top,bg=bg);canvas_frame.pack(fill='both',expand=True,padx=16)
    canvas=tk.Canvas(canvas_frame,bg=panel,highlightthickness=0);ys=ttk.Scrollbar(canvas_frame,orient='vertical',command=canvas.yview);xs=ttk.Scrollbar(canvas_frame,orient='horizontal',command=canvas.xview);canvas.configure(xscrollcommand=xs.set,yscrollcommand=ys.set);ys.pack(side='right',fill='y');xs.pack(side='bottom',fill='x');canvas.pack(fill='both',expand=True)
    def draw(*_):
        g=optimized if mode.get()=='Optimized' else original;canvas.delete('all');depth={};levels={};pos={}
        for n in g['nodes']:
            d=1+max((depth[x] for x in n.get('args',[])),default=-1);depth[n['id']]=d;row=levels.get(d,0);levels[d]=row+1;pos[n['id']]=(26+150*d,25+66*row)
        # Route long edges through a clear lane below intermediate node boxes.
        floor=25+66*max(levels.values());lane_count=0
        for n in g['nodes']:
            x,y=pos[n['id']]
            for j,a in enumerate(n.get('args',[])):
                ax,ay=pos[a];ty=y+17+j*15
                if depth[n['id']]-depth[a]>1:
                    lane=floor+8+lane_count*12;lane_count+=1
                    points=(ax+122,ay+26,ax+133,ay+26,ax+133,lane,x-9,lane,x-9,ty,x,ty)
                else:points=(ax+122,ay+26,x-13,ty,x,ty)
                canvas.create_line(*points,fill='#728c7c',width=1.5,arrow='last')
        for n in g['nodes']:
            x,y=pos[n['id']];op=n['op'];accent=green if n['id']==g['output'] else ('#deb785' if op=='state' else '#86b7d8' if op in ci.OPS else '#829e8b')
            canvas.create_rectangle(x,y,x+122,y+52,fill='#23312a',outline=accent,width=1.5)
            canvas.create_text(x+8,y+15,text=n['id'][:16],anchor='w',fill=white,font=('Segoe UI',10,'bold'))
            detail=op+(' '+str(n.get('ref',n.get('value',''))) if op in ('state','parameter','const') else '')
            canvas.create_text(x+8,y+36,text=detail[:22],anchor='w',fill=accent,font=('Consolas',9))
        bottom=floor+12*lane_count+16;canvas.create_text(26,bottom,text='OUTPUT: '+g['output']+'   |   NEXT STATE: '+', '.join(k+' ← '+v for k,v in sorted(g['updates'].items())),anchor='w',fill=green,font=('Consolas',10));canvas.configure(scrollregion=(0,0,max(850,176+150*max(depth.values())),bottom+45));status.set(f"{len(g['nodes'])} nodes   •   {sum(n['op'] in ci.OPS for n in g['nodes'])} arithmetic operations/sample   •   {len(g['states'])*8} state bytes   |   Certificate replay verified")
    for label in ('Original','Optimized'):tk.Radiobutton(bar,text=label,variable=mode,value=label,command=draw,bg=bg,fg=white,selectcolor=panel,activebackground=bg,activeforeground=green).pack(side='left',padx=(0,12))
    def export():
        dest=filedialog.asksaveasfilename(parent=top,defaultextension='.json',filetypes=[('Graph and certificate','*.json')]);
        if dest:
            try:ci.verify(original,optimized,cert,doc,path);sc.write(dest,{'original':original,'optimized':optimized,'certificate':cert});status.set('Saved graph + replayable certificate')
            except Exception as exc:status.set('Rejected: '+str(exc))
    tk.Button(bar,text='EXPORT CERTIFICATE',command=export,bg='#26382b',fg=green,relief='flat',padx=12,pady=5).pack(side='right')
    from . import behavioral_view
    tk.Button(bar,text='BEHAVIOR',command=lambda:behavioral_view.show(top,path,doc,original),bg='#26382b',fg=green,relief='flat',padx=12,pady=5).pack(side='right',padx=8)
    tk.Label(top,textvariable=status,bg=bg,fg=green,wraplength=880,justify='left').pack(anchor='w',padx=16,pady=10)
    top.redraw_graph=draw;draw();return top
