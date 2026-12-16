"""Native-project visual workspaces.

The interaction pattern (component list, scaled canvas, bounded drag,
properties inspector, serial stage editing) is recovered from the
feature/local-studio-mvp Studio. Layout metadata is a separate, validated
design document: native designed export is gated by qualified kit and graph family.
Parameter edits bind to actual current session IDs and exportable state.
"""
from __future__ import annotations
import copy,json,math,re,tempfile,zipfile
from pathlib import Path
import tkinter as tk
from tkinter import ttk,filedialog,messagebox,simpledialog
from .studio_workbench import Session
from .visual_layout_abi import contract_fingerprint
from . import visual_appearance as appearance
from .factory_signal_plugin import SignalSession
from .factory_unified_product import Product
from .studio_unified import UnifiedGraph,open_source
from .factory_plugin_catalog import CATALOG,DISPLAY,preset_bank,session as catalog_session
from .factory_live_prompt import DEFAULT_ORIGINAL
from .factory_signal_design import control_hints

BG='#090b0b';PANEL='#141818';RAISED='#202727';LINE='#2e3a35';GREEN='#90ff44';WHITE='#f0f3ef';MUTED='#97a6a0'
KINDS=('knob','fader','label')
STAGES=('bell-eq','compressor','saturation')
MAX_LAYOUT=65536

def catalog_key(session):
    if not isinstance(session,SignalSession):return None
    for key,d in CATALOG.items():
        if session.spec['product_uuid']==d['uuid'] and session.spec['source']==d['source'] and session.spec['defaults']==list(d['defaults']):
            return key
    return None

def active_ids(session):
    if not isinstance(session,SignalSession):return list(session.values)
    used={session.program[16+i*12+3] for i in range(session.program[8]) if session.program[16+i*12]==2}
    return [id for i,id in enumerate(session.values) if i in used]

def labels(session):
    key=catalog_key(session)
    hints=control_hints(session.spec['source']) if isinstance(session,SignalSession) else {}
    return {p['id']:(CATALOG[key]['labels'][i] if key else hints[i][0] if i in hints else p.get('label',p['key'].split('--')[-1].title()))
            for i,p in enumerate(session.manifest['parameters'])}

def signal_hints(session):
    key=catalog_key(session)
    return {i:(CATALOG[key]['labels'][i],lo,hi,unit) for i,(unit,lo,hi) in enumerate(DISPLAY[key])} if key else {}

def validate_layout(doc,session):
    if not isinstance(doc,dict) or type(doc.get('schema')) is not int or doc['schema'] not in (1,2):raise ValueError('Unsupported visual layout')
    styled=doc['schema']==2
    if set(doc)!=({'schema','fingerprint','width','height','components'}|({'appearance'} if styled else set())):raise ValueError('Invalid visual layout fields')
    if styled:appearance.validate(doc['appearance'])
    if doc['fingerprint']!=contract_fingerprint(session.manifest):raise ValueError('Layout belongs to a different parameter contract')
    w,h=doc['width'],doc['height']
    if type(w)!=int or type(h)!=int or not 240<=w<=2048 or not 160<=h<=2048:raise ValueError('Invalid canvas size')
    items=doc['components']
    if not isinstance(items,list) or len(items)>64:raise ValueError('Too many components')
    seen=set()
    for c in items:
        if not isinstance(c,dict) or set(c)!={'id','kind','param','text','x','y','w','h'}:raise ValueError('Invalid component fields')
        if not isinstance(c['id'],str) or not re.fullmatch(r'control-[1-9][0-9]{0,5}',c['id']) or c['id'] in seen:raise ValueError('Invalid component ID')
        seen.add(c['id'])
        if c['kind'] not in KINDS or not isinstance(c['text'],str) or len(c['text'])>48 or any(ord(v)<32 or 0xd800<=ord(v)<=0xdfff for v in c['text']):raise ValueError('Invalid component appearance')
        if c['kind']=='label':
            if c['param'] is not None:raise ValueError('Text has no DSP binding')
        elif type(c['param'])!=int or c['param'] not in session.values:raise ValueError('Unknown DSP parameter binding')
        x,y,a,b=(c[k] for k in ('x','y','w','h'))
        if any(type(v)!=int for v in (x,y,a,b)) or min(x,y)<0 or min(a,b)<24 or x+a>w or y+b>h:
            raise ValueError('Component outside canvas')
    return copy.deepcopy(doc)

def default_layout(session):
    named={id:name for id,name in labels(session).items() if id in active_ids(session)};count=len(named);cols=min(4,max(1,count))
    w=max(420,cols*116+24);h=max(260,64+((count+cols-1)//cols)*108)
    items=[{'id':'control-'+str(i+1),'kind':'knob','param':id,'text':name[:48],'x':12+(i%cols)*116,
            'y':44+(i//cols)*108,'w':108,'h':100} for i,(id,name) in enumerate(named.items())]
    return validate_layout({'schema':1,'fingerprint':contract_fingerprint(session.manifest),'width':w,'height':h,'components':items},session)

def add_component(doc,session,kind):
    """Allocate a non-overlapping position, growing canvas height if needed."""
    if kind not in KINDS:raise ValueError('Unknown component')
    doc=validate_layout(doc,session)
    items=doc['components']
    ids={c['id'] for c in items};i=1
    while 'control-'+str(i) in ids:i+=1
    active=active_ids(session)
    if kind!='label' and not active:raise ValueError('No used DSP controls in this program')
    param=None if kind=='label' else active[0]
    w,h=100,96
    # Keep the header clear. Prefer a complete empty grid cell, then
    # extend the canvas rather than placing on top of existing controls.
    def free(x,y):
        return all(x+w+6<=c['x'] or c['x']+c['w']+6<=x or y+h+6<=c['y'] or c['y']+c['h']+6<=y for c in items)
    pos=next(((x,y) for y in range(44,doc['height']-h+1,108) for x in range(12,doc['width']-w+1,116) if free(x,y)),None)
    if pos is None:
        y=max(44,max((c['y']+c['h']+8 for c in items),default=44))
        doc['height']=max(doc['height'],y+h+12)
        pos=(12,y)
    c={'id':'control-'+str(i),'kind':kind,'param':param,'text':'Text' if param is None else labels(session)[param][:48],
       'x':pos[0],'y':pos[1],'w':w,'h':h}
    items.append(c)
    return validate_layout(doc,session),c['id']

def save_visual(session,doc,destination):
    doc=validate_layout(doc,session);dest=Path(destination)
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)/'project.zip';session.export(p)
        data=p.read_bytes()
        if len(data)>20_000_000:raise ValueError('Oversize project')
        layout=json.dumps(doc,sort_keys=True,allow_nan=False).encode()
        if len(layout)>MAX_LAYOUT:raise ValueError('Oversize layout')
        with zipfile.ZipFile(dest,'x',zipfile.ZIP_DEFLATED) as z:
            z.writestr('project.zip',data);z.writestr('visual-layout.json',layout)
    return dest

def open_visual(path):
    path=Path(path)
    if path.stat().st_size>21_000_000:raise ValueError('Oversize visual project')
    with zipfile.ZipFile(path) as z:
        if sorted(z.namelist())!=['project.zip','visual-layout.json']:raise ValueError('Unexpected visual project entries')
        if z.getinfo('project.zip').file_size>20_000_000 or z.getinfo('visual-layout.json').file_size>MAX_LAYOUT:raise ValueError('Oversize visual project field')
        data=z.read('project.zip');layout=json.loads(z.read('visual-layout.json'))
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)/'project.zip';p.write_bytes(data)
        session=open_source(p)
    return session,validate_layout(layout,session)

class Graph:
    """Editable serial draft. A graph change creates a new project identity."""
    def __init__(self,session=None):
        self.original=session
        self.nodes=[]
        if isinstance(session,Session) and all(n['source']=='original-live' and n['kind'] in STAGES and n['candidate']==DEFAULT_ORIGINAL[n['kind']] for n in session.spec['chain']) and len(session.spec['chain'])<=6:
            self.nodes=copy.deepcopy(session.spec['chain'])
        self.serial=0
        self.used={n['id'] for n in self.nodes}
    def add(self,kind):
        if kind not in STAGES or len(self.nodes)>=6:raise ValueError('Choose 1–6 supported serial stages')
        while True:
            self.serial+=1;id='node-'+str(self.serial)
            if id not in self.used:break
        self.used.add(id);self.nodes.append({'id':id,'kind':kind,'source':'original-live','candidate':DEFAULT_ORIGINAL[kind],'values':{}})
    def move(self,index,direction):
        other=index+direction
        if not 0<=index<len(self.nodes) or not 0<=other<len(self.nodes):return index
        self.nodes[index],self.nodes[other]=self.nodes[other],self.nodes[index];return other
    def remove(self,index):
        if not 0<=index<len(self.nodes):raise ValueError('Select a stage')
        self.nodes.pop(index)
    def prompt(self):
        if not 1<=len(self.nodes)<=6:raise ValueError('Add at least one supported stage')
        parts=[]
        for n in self.nodes:
            vals=', '.join(k+' '+format(v,'.15f').rstrip('0').rstrip('.') for k,v in n['values'].items())
            parts.append(n['id']+' = '+n['kind']+(' ('+vals+')' if vals else ''))
        return 'Build a plugin: '+'; '.join(parts)
    def create(self):
        session=Session(self.prompt())
        # Copy parameter values only for matching original stage+parameter
        # keys. New UUID and native identity: never overwrite an old DAW state.
        if isinstance(self.original,Session):
            old={p['key']:self.original.values[p['id']] for p in self.original.manifest['parameters']}
            kinds={n['id']:n['kind'] for n in self.original.spec['chain']}
            preserved={n['id'] for n in self.nodes if kinds.get(n['id'])==n['kind']}
            for p in session.manifest['parameters']:
                if p['key'].split('--')[0] in preserved and p['key'] in old:session.set(p['id'],old[p['key']])
        return session

class VisualWorkspace:
    def __init__(self,app,parent):
        self.app=app;self.doc=None;self.selected=None;self.drag=None;self.undo_stack=[];self.redo_stack=[]
        self.session=None;self.preview_mode=False
        top=tk.Frame(parent,bg=BG);top.pack(fill='x',pady=6)
        for name,fn in [('SAVE VISUAL PROJECT',self.save),('LAYOUT KIT',self.export_candidate),('DESIGNED VST3',lambda:app.export_instant_vst3(designed=True)),('UNDO',self.undo),('REDO',self.redo),('APPEARANCE',self.edit_appearance),('PREVIEW',self.toggle_preview)]:
            app.button(top,name,fn,color=RAISED,fg=GREEN).pack(side='left',padx=4)
        app.label(parent,'DESIGNED VST3: kit-qualified graphs. LAYOUT KIT: graph + layout, no binary.',color=MUTED,size=9).pack(anchor='w',padx=5,pady=(0,4))
        shell=tk.Frame(parent,bg=BG);shell.pack(fill='both',expand=True)
        left=tk.Frame(shell,bg=PANEL);left.pack(side='left',fill='y',padx=(0,6))
        app.label(left,'COMPONENTS',color=GREEN,bold=True).pack(anchor='w',padx=8,pady=2)
        component_list=tk.Frame(left,bg=PANEL);component_list.pack(fill='both',expand=True,padx=5)
        self.list=tk.Listbox(component_list,bg=PANEL,fg=WHITE,selectbackground='#34512c',selectforeground=WHITE,relief='flat',exportselection=False,width=18,height=4,highlightthickness=0)
        scrollbar=ttk.Scrollbar(component_list,orient='vertical',command=self.list.yview,style='Forge.Vertical.TScrollbar');scrollbar.pack(side='right',fill='y')
        self.list.configure(yscrollcommand=scrollbar.set);self.list.pack(side='left',fill='both',expand=True)
        self.list.bind('<<ListboxSelect>>',self.list_select)
        for kind in KINDS:
            btn=app.button(left,'+ '+kind.upper(),lambda k=kind:self.add(k),color=RAISED,fg=WHITE);btn.configure(pady=3);btn.pack(fill='x',padx=5,pady=2)
        btn=app.button(left,'REMOVE',self.remove,color=RAISED,fg=WHITE);btn.configure(pady=3);btn.pack(fill='x',padx=5,pady=(2,4))
        right=tk.Frame(shell,bg=PANEL);right.pack(side='right',fill='y',padx=(6,0))
        app.label(right,'INSPECTOR',color=GREEN,bold=True).pack(anchor='w',padx=9,pady=4)
        self.fields={}
        for key in ('x','y','w','h','text'):
            row=tk.Frame(right,bg=PANEL);row.pack(fill='x',padx=8,pady=1)
            app.label(row,key.upper(),color=MUTED,width=5,anchor='w').pack(side='left')
            e=app.input(row,width=13);e.pack(side='left',fill='x',expand=True);self.fields[key]=e
        app.label(right,'DSP BINDING',color=MUTED,size=9).pack(anchor='w',padx=8,pady=(3,1))
        self.binding=ttk.Combobox(right,width=20,state='readonly',style='Forge.TCombobox');self.binding.pack(fill='x',padx=8)
        app.label(right,'NORMALIZED VALUE 0–1',color=MUTED,size=9).pack(anchor='w',padx=8,pady=(3,1))
        self.value=app.input(right,width=15);self.value.pack(fill='x',padx=8)
        row=tk.Frame(right,bg=PANEL);row.pack(fill='x',padx=8,pady=1)
        for title,fn in [('TYPE',self.change_kind),('BACK',lambda:self.layer(-1)),('FRONT',lambda:self.layer(1))]:
            b=app.button(row,title,fn,color=RAISED,fg=WHITE);b.configure(pady=2,padx=3);b.pack(side='left',expand=True,fill='x',padx=1)
        self.binding.bind('<<ComboboxSelected>>',self.binding_changed)
        btn=app.button(right,'APPLY',self.apply);btn.configure(pady=3);btn.pack(fill='x',padx=8,pady=3)
        app.label(right,'CANVAS WIDTH / HEIGHT',color=MUTED,size=9).pack(anchor='w',padx=8)
        row=tk.Frame(right,bg=PANEL);row.pack(fill='x',padx=8,pady=2)
        self.width=app.input(row,width=4);self.width.pack(side='left',padx=(0,3))
        self.height=app.input(row,width=4);self.height.pack(side='left',padx=(0,3))
        btn=app.button(row,'RESIZE',self.resize,color=RAISED,fg=WHITE);btn.configure(pady=2,padx=3);btn.pack(side='left')
        self.canvas=tk.Canvas(shell,bg='#101313',highlightthickness=1,highlightbackground=LINE)
        self.canvas.pack(side='left',fill='both',expand=True)
        self.canvas.bind('<Configure>',lambda e:self.draw())
        self.canvas.bind('<Button-1>',self.down);self.canvas.bind('<B1-Motion>',self.move);self.canvas.bind('<ButtonRelease-1>',self.up)
    def export_candidate(self):
        if not self.guard():return
        from .visual_candidate import export_candidate
        dest=filedialog.asksaveasfilename(defaultextension='.zip',filetypes=[('Designed layout candidate','*.zip')])
        if dest:
            try:export_candidate(self.session,self.doc,dest);self.app.notify('Layout resource + graph exported. No VST3 or native qualification.')
            except (ValueError,OSError,RuntimeError) as exc:self.app.notify(str(exc),True)
    def sync(self,session,layout=None):
        if session is not self.session or layout is not None:
            self.session=session;self.doc=validate_layout(layout,session) if layout is not None else default_layout(session) if session else None
            self.selected=self.doc['components'][0]['id'] if self.doc and self.doc['components'] else None
            self.drag=None;self.preview_mode=False;self.undo_stack=[];self.redo_stack=[]
            self.refresh()
        else:self.draw()
    def guard(self):return self.doc is not None and not self.app.busy
    def snapshot(self):
        self.undo_stack=(self.undo_stack+[copy.deepcopy(self.doc)])[-32:];self.redo_stack=[]
    def commit(self,doc):
        doc=validate_layout(doc,self.session);self.snapshot();self.doc=doc;self.refresh()
    def undo(self):
        if self.guard() and self.undo_stack:
            self.redo_stack.append(self.doc);self.doc=self.undo_stack.pop();self.refresh()
    def redo(self):
        if self.guard() and self.redo_stack:
            self.undo_stack.append(self.doc);self.doc=self.redo_stack.pop();self.refresh()
    def item(self):return next((c for c in self.doc['components'] if c['id']==self.selected),None) if self.doc else None
    def put(self,e,value):
        e.delete(0,'end');e.insert(0,str(value))
    def refresh(self):
        self.list.delete(0,'end')
        if self.doc:
            self.put(self.width,self.doc['width']);self.put(self.height,self.doc['height'])
            for i,c in enumerate(self.doc['components']):
                self.list.insert('end',c['text'] or c['kind'])
                if c['id']==self.selected:self.list.selection_set(i);self.list.see(i)
        if not self.item():self.selected=None
        self.inspect();self.draw()
    def inspect(self):
        c=self.item()
        for k,e in self.fields.items():self.put(e,c[k] if c else '')
        self.ids=active_ids(self.session) if self.session else []
        names=labels(self.session) if self.session else {}
        self.binding['values']=[str(id)+' : '+names[id] for id in self.ids]
        if c and c['param'] in self.ids:
            self.binding.current(self.ids.index(c['param']));self.put(self.value,self.session.values[c['param']])
        else:self.binding.set('');self.put(self.value,'')
    def binding_changed(self,event=None):
        i=self.binding.current()
        if 0<=i<len(self.ids):self.put(self.value,self.session.values[self.ids[i]])
    def list_select(self,event=None):
        i=self.list.curselection()
        if self.doc and i:self.selected=self.doc['components'][i[0]]['id'];self.inspect();self.draw()
    def geometry(self):
        w,h=max(self.canvas.winfo_width(),1),max(self.canvas.winfo_height(),1)
        s=max(.05,min((w-20)/self.doc['width'],(h-20)/self.doc['height']))
        return (w-self.doc['width']*s)/2,(h-self.doc['height']*s)/2,s
    def draw(self):
        cv=self.canvas;cv.delete('all')
        if not self.doc:
            cv.create_text(cv.winfo_width()/2,cv.winfo_height()/2,text='CREATE OR OPEN A PROJECT',fill=MUTED);return
        ox,oy,s=self.geometry();w,h=self.doc['width'],self.doc['height']
        theme=self.doc.get('appearance')
        bg,accent,ink,surface=(theme[k] for k in appearance.COLORS) if theme else ('#121817',GREEN,WHITE,RAISED)
        font={'Sans':'Segoe UI','Engraved':'Georgia','Mono':'Consolas'}[theme['font']] if theme else 'Segoe UI'
        cv.create_rectangle(ox,oy,ox+w*s,oy+h*s,fill=bg,outline=accent if theme else LINE,width=2)
        if theme:
            inset=max(2,round(5*s));cv.create_rectangle(ox+inset,oy+inset,ox+w*s-inset,oy+h*s-inset,outline=surface)
            if theme['finish']=='Metal':
                for i in range(1,5):cv.create_line(ox+inset,oy+i*inset,ox+w*s-inset,oy+i*inset,fill=surface)
            elif theme['finish']=='Glass':cv.create_line(ox+inset,oy+2*inset,ox+w*s-inset,oy+2*inset,fill=accent)
            for px in (ox+9*s,ox+(w-9)*s):
                for py in (oy+9*s,oy+(h-9)*s):cv.create_oval(px-2*s,py-2*s,px+2*s,py+2*s,fill=surface,outline=accent)
        elif not any(c['kind']=='label' for c in self.doc['components']):
            cv.create_text(ox+10*s,oy+18*s,text='SKELLFORGE  /  DESIGN',fill=GREEN,anchor='w',font=('Segoe UI',max(8,int(12*s)),'bold'))
        used=set(active_ids(self.session))
        for c in self.doc['components']:
            x,y=ox+c['x']*s,oy+c['y']*s;a,b=c['w']*s,c['h']*s
            v=self.session.values.get(c['param'],0.)
            reserved=c['param'] is not None and c['param'] not in used
            if c['kind']=='knob':
                d=min(a,b)*.55;cx=x+a/2;cy=y+b*.43
                if theme:
                    r=d/2+max(2,3*s);cv.create_arc(cx-r,cy-r,cx+r,cy+r,start=225,extent=-270*v,style='arc',outline=accent,width=max(1,int(3*s)))
                cv.create_oval(cx-d/2,cy-d/2,cx+d/2,cy+d/2,fill=surface,outline=accent,width=2)
                if theme:
                    # Deterministic concentric metal shading, independent of bitmap assets.
                    rgb=[int(surface[k:k+2],16) for k in (1,3,5)]
                    for j in range(1,8):
                        r=d*.5*(1-j*.075);light=(4-j)*9;shade='#'+''.join(f'{max(0,min(255,q+light)):02x}' for q in rgb)
                        cv.create_oval(cx-r,cy-r,cx+r,cy+r,fill=shade,outline='')
                theta=math.radians(225-270*v);cv.create_line(cx,cy,cx+math.cos(theta)*d*.42,cy-math.sin(theta)*d*.42,fill=accent,width=2)
            elif c['kind']=='fader':
                cx=x+a/2;y0=y+b*.18;y1=y+b*.7;cv.create_line(cx,y0,cx,y1,fill=surface if theme else MUTED,width=3)
                p=y1-v*(y1-y0);cv.create_rectangle(cx-a*.18,p-3,cx+a*.18,p+3,fill=accent,outline='')
            size=max(7,min(18 if c['kind']=='label' else 12,int(b/(2 if c['kind']=='label' else 7))))
            cv.create_text(x+a/2,y+(b*.5 if c['kind']=='label' else b*(.80 if theme and b>=60 else .86)),text=c['text']+(' (reserved)' if reserved else ''),width=max(1,a-4),fill=ink if theme or not reserved else MUTED,font=(font,-size,'bold' if c['kind']=='label' else 'normal'))
            if theme and c['kind']!='label' and b>=60:
                cv.create_text(x+a/2,y+b*.98,text=f'{v*100:.0f}%',anchor='s',fill=ink,font=(font,-max(7,min(10,int(b/12)))))
            if c['id']==self.selected and not self.preview_mode:cv.create_rectangle(x,y,x+a,y+b,outline=accent,width=2,dash=(4,3))
    def edit_appearance(self):
        if not self.guard():return
        from .studio_appearance import AppearanceDialog
        AppearanceDialog(self)
    def toggle_preview(self):
        if not self.guard():return
        self.preview_mode=not self.preview_mode;self.drag=None;self.draw()
        self.app.notify('Preview: drag bound controls to change normalized DSP values (offline audition). ' if self.preview_mode else 'Design: drag components to change geometry.')
    def change_kind(self):
        if not self.guard() or not self.item() or self.item()['kind']=='label':return
        d=copy.deepcopy(self.doc);c=next(c for c in d['components'] if c['id']==self.selected);c['kind']='fader' if c['kind']=='knob' else 'knob';self.commit(d)
    def layer(self,direction):
        if not self.guard() or not self.item():return
        d=copy.deepcopy(self.doc);items=d['components'];i=next(i for i,c in enumerate(items) if c['id']==self.selected);j=i+direction
        if 0<=j<len(items):items[i],items[j]=items[j],items[i];self.commit(d)
    def down(self,e):
        if not self.guard():return
        ox,oy,s=self.geometry()
        for c in reversed(self.doc['components']):
            if ox+c['x']*s<=e.x<=ox+(c['x']+c['w'])*s and oy+c['y']*s<=e.y<=oy+(c['y']+c['h'])*s:
                self.selected=c['id']
                if self.preview_mode:
                    if c['param'] in active_ids(self.session):self.drag=('value',e.y,c['param'],self.session.values[c['param']])
                else:self.drag=(e.x,e.y,c['x'],c['y'],copy.deepcopy(self.doc))
                self.refresh();return
    def move(self,e):
        if not self.guard() or not self.drag:return
        if self.drag[0]=='value':
            _,y,param,v=self.drag;self.session.set(param,max(0.,min(1.,v+(y-e.y)/160.)));self.app.latest_audio=None;self.inspect();self.draw();return
        ex,ey,x,y,_=self.drag;_,_,s=self.geometry();c=self.item()
        if not c:return
        c['x']=max(0,min(self.doc['width']-c['w'],round(x+(e.x-ex)/s)))
        c['y']=max(0,min(self.doc['height']-c['h'],round(y+(e.y-ey)/s)))
        self.draw()
    def up(self,e=None):
        if self.drag and self.drag[0]=='value':
            self.drag=None;self.app.draw_modules();self.refresh();return
        if self.drag:
            old=self.drag[4];self.drag=None
            if old!=self.doc:self.undo_stack=(self.undo_stack+[old])[-32:];self.redo_stack=[]
            self.refresh()
    def add(self,kind):
        if not self.guard():return
        try:
            doc,id=add_component(self.doc,self.session,kind);self.commit(doc);self.selected=id;self.refresh()
        except ValueError as exc:self.app.notify(str(exc),True)
    def remove(self):
        if not self.guard() or not self.item():return
        doc=copy.deepcopy(self.doc);doc['components']=[c for c in doc['components'] if c['id']!=self.selected];self.commit(doc)
    def resize(self):
        if not self.guard():return
        try:
            doc=copy.deepcopy(self.doc);doc['width']=int(self.width.get());doc['height']=int(self.height.get());self.commit(doc)
        except ValueError as exc:self.app.notify(str(exc),True)
    def apply(self):
        if not self.guard() or not self.item():return
        try:
            doc=copy.deepcopy(self.doc);c=next(v for v in doc['components'] if v['id']==self.selected)
            c.update({k:int(self.fields[k].get()) for k in ('x','y','w','h')});c['text']=self.fields['text'].get()
            value=None
            if c['kind']!='label':
                index=self.binding.current()
                if not 0<=index<len(self.ids):raise ValueError('Select a real DSP parameter')
                old_label=labels(self.session).get(c['param'])
                c['param']=self.ids[index];value=float(self.value.get())
                if c['text']==old_label:c['text']=labels(self.session)[c['param']][:48]
                if not math.isfinite(value) or not 0<=value<=1:raise ValueError('Value must be 0–1')
            self.commit(doc)
            if value is not None:
                self.session.set(c['param'],value);self.app.latest_audio=None;self.app.draw_modules();self.inspect();self.draw()
            self.app.notify('Layout updated; bound values affect native DSP. Designed export requires a qualified kit.')
        except (ValueError,IndexError) as exc:self.app.notify(str(exc),True)
    def save(self):
        if not self.guard():return
        p=filedialog.asksaveasfilename(defaultextension='.zip',filetypes=[('Forge visual project ZIP','*.zip')])
        if p:
            try:save_visual(self.session,self.doc,p);self.app.notify('Saved editable visual project and actual parameter state.')
            except (ValueError,OSError) as exc:self.app.notify(str(exc),True)

class GraphWorkspace:
    def __init__(self,app,parent):
        self.app=app;self.session=None;self.graph=Graph();self.drag_index=None;self.node_rects=[]
        top=tk.Frame(parent,bg=PANEL);top.pack(fill='x',pady=6)
        app.label(top,'QUALIFIED CATALOG',color=GREEN,bold=True).pack(side='left',padx=8)
        self.catalog=ttk.Combobox(top,values=list(CATALOG),state='readonly',width=13,style='Forge.TCombobox');self.catalog.current(0);self.catalog.pack(side='left',padx=4,pady=6)
        self.preset=ttk.Combobox(top,state='readonly',width=19,style='Forge.TCombobox');self.preset.pack(side='left',padx=4)
        self.catalog.bind('<<ComboboxSelected>>',lambda e:self.presets());self.presets()
        app.button(top,'OPEN CATALOG',self.load_catalog).pack(side='left',padx=4)
        app.label(parent,'SERIAL DSP  /  IN → STAGES → OUT  /  changes create a new identity',color=MUTED,size=10).pack(anchor='w',padx=8,pady=6)
        bar=tk.Frame(parent,bg=BG);bar.pack(fill='x',pady=4)
        self.stage_bar=tk.Frame(bar,bg=BG);self.stage_bar.pack(side='left')
        self.mode=ttk.Combobox(self.stage_bar,values=('Generic','Unified'),state='readonly',width=8,style='Forge.TCombobox');self.mode.current(0);self.mode.pack(side='left',padx=2)
        self.mode.bind('<<ComboboxSelected>>',self.change_mode)
        self.stage_buttons=tk.Frame(self.stage_bar,bg=BG);self.stage_buttons.pack(side='left')
        self.configure_stage_buttons()
        for name,fn in [('UP',lambda:self.move(-1)),('DOWN',lambda:self.move(1)),('REMOVE',self.remove)]:
            app.button(bar,name,fn,color=RAISED,fg=WHITE).pack(side='left',padx=3)
        app.button(bar,'CREATE PROJECT',self.create).pack(side='right',padx=4)
        body=tk.Frame(parent,bg=BG);body.pack(fill='both',expand=True)
        self.list=tk.Listbox(body,bg=PANEL,fg=WHITE,selectbackground='#34512c',selectforeground=WHITE,exportselection=False,width=24,highlightthickness=0)
        self.list.pack(side='left',fill='y',padx=(0,6));self.list.bind('<<ListboxSelect>>',lambda e:self.draw())
        self.canvas=tk.Canvas(body,bg='#101313',highlightthickness=0);self.canvas.pack(fill='both',expand=True)
        self.canvas.bind('<Configure>',lambda e:self.draw())
        self.canvas.bind('<Button-1>',self.down);self.canvas.bind('<ButtonRelease-1>',self.up)
        self.refresh()
    def sync(self,session):
        if session is not self.session:
            self.session=session;self.graph=UnifiedGraph(session) if isinstance(session,Product) else Graph(session)
            self.mode.set('Unified' if isinstance(self.graph,UnifiedGraph) else 'Generic');self.configure_stage_buttons();self.refresh()
    def change_mode(self,event=None):
        old='Unified' if isinstance(self.graph,UnifiedGraph) else 'Generic'
        if self.app.busy or self.mode.get()==old:self.mode.set(old);return
        if self.graph.nodes and not messagebox.askyesno('Change draft type','Discard the current graph draft? The open project remains unchanged.',parent=self.app.root):self.mode.set(old);return
        self.graph=UnifiedGraph(self.session) if self.mode.get()=='Unified' else Graph(self.session)
        self.configure_stage_buttons();self.refresh()
    def configure_stage_buttons(self):
        for child in self.stage_buttons.winfo_children():child.destroy()
        kinds=('signal','spectral') if self.mode.get()=='Unified' else STAGES
        for kind in kinds:self.app.button(self.stage_buttons,'+ '+kind.upper(),lambda k=kind:self.add(k),color=RAISED,fg=WHITE).pack(side='left',padx=2)
        if self.mode.get()=='Unified':self.app.button(self.stage_buttons,'EDIT',self.edit_stage,color=RAISED,fg=WHITE).pack(side='left',padx=2)
    def edit_stage(self):
        if self.app.busy or not isinstance(self.graph,UnifiedGraph) or not self.list.curselection():return
        i=self.list.curselection()[0];stage=self.graph.nodes[i]
        clause=simpledialog.askstring('Edit stage','Replace '+stage.key+' ('+stage.kind+') with one explicit signal: or spectral: design clause. Unchanged stages retain their values.',initialvalue=stage.kind+': ',parent=self.app.root)
        if clause is not None:
            try:self.graph.edit(i,clause);self.refresh(i)
            except ValueError as exc:self.app.notify(str(exc),True)
    def kind(self,node):return node.kind if isinstance(self.graph,UnifiedGraph) else node['kind']
    def node_label(self,node):return node.key+' / '+node.kind.upper() if isinstance(self.graph,UnifiedGraph) else self.kind(node).upper()
    def presets(self):
        self.preset['values']=list(preset_bank(self.catalog.get()));self.preset.current(0)
    def refresh(self,index=None):
        self.list.delete(0,'end')
        for i,n in enumerate(self.graph.nodes):self.list.insert('end',f'{i+1:02d}  {self.node_label(n)}')
        if index is not None and 0<=index<len(self.graph.nodes):self.list.selection_set(index)
        self.draw()
    def draw(self):
        cv=self.canvas;cv.delete('all')
        w,h=max(1,cv.winfo_width()),max(1,cv.winfo_height());nodes=['INPUT']+[self.node_label(n) for n in self.graph.nodes]+['OUTPUT']
        step=min(56,max(20,(h-20)/len(nodes)));boxw=min(250,max(50,w-20));x=w/2;start=(h-step*len(nodes))/2
        self.node_rects=[]
        for i,n in enumerate(nodes):
            y=start+i*step;selected=self.list.curselection()==(i-1,)
            if 0<i<len(nodes)-1:self.node_rects.append((x-boxw/2,y,x+boxw/2,y+step-10))
            if i:cv.create_line(x,y-10,x,y,fill=MUTED,arrow='last')
            cv.create_rectangle(x-boxw/2,y,x+boxw/2,y+step-10,fill=RAISED,outline=GREEN if selected else LINE)
            cv.create_text(x,y+(step-10)/2,text=n,fill=GREEN if selected else WHITE,font=('Segoe UI',10,'bold'))
    def hit(self,e):
        return next((i for i,(x,y,a,b) in enumerate(self.node_rects) if x<=e.x<=a and y<=e.y<=b),None)
    def down(self,e):
        if self.app.busy:return
        i=self.hit(e);self.drag_index=i
        if i is not None:self.refresh(i)
    def up(self,e):
        i=self.drag_index;self.drag_index=None
        if self.app.busy or i is None:return
        j=self.hit(e)
        if j is not None and i!=j:
            self.graph.nodes.insert(j,self.graph.nodes.pop(i));self.refresh(j)
    def add(self,kind):
        if self.app.busy:return
        try:self.graph.add(kind);self.refresh(len(self.graph.nodes)-1)
        except ValueError as exc:self.app.notify(str(exc),True)
    def move(self,d):
        if self.app.busy:return
        i=self.list.curselection()
        if i:self.refresh(self.graph.move(i[0],d))
    def remove(self):
        if self.app.busy:return
        i=self.list.curselection()
        if i:self.graph.remove(i[0]);self.refresh(min(i[0],len(self.graph.nodes)-1))
    def create(self):
        if self.app.busy:return
        try:self.app.adopt_visual_session(self.graph.create())
        except (ValueError,KeyError) as exc:self.app.notify(str(exc),True)
    def load_catalog(self):
        if self.app.busy:return
        try:
            key=self.catalog.get();session=catalog_session(key)
            for id,value in zip(session.values,preset_bank(key)[self.preset.get()]):session.set(id,value)
            self.app.adopt_visual_session(session)
        except (ValueError,KeyError) as exc:self.app.notify(str(exc),True)
