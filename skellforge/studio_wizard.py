"""Bounded, native-widget creation flow. Layout labels bind to the real graph.
Appearance is persisted; native export requires the matching qualified kit.
"""
from __future__ import annotations
import math
import tkinter as tk
from tkinter import ttk, messagebox
from .studio_visual import default_layout, validate_layout, labels, active_ids
from .visual_layout_abi import encode_layout
from . import visual_appearance as va
from .studio_workbench import Session
from .factory_signal_plugin import SignalSession
from .factory_signal_design import design
from .factory_unified_product import Product

BG='#0c1515'; PANEL='#172322'; LINE='#3c5149'; GREEN='#9cddae'; WHITE='#f2f2e7'; MUTED='#9faeaa'; GOLD='#d7b77b'
# Original Skelly material exploration. No reference imagery is embedded.
STYLES={name:values[:3] for name,values in va.PRESETS.items()}
FONTS={'Sans':'Segoe UI','Engraved':'Georgia','Mono':'Consolas'}
SHAPES={'Compact':(480,360),'Standard':(760,440),'Wide':(1000,340),'Tall':(480,680)}
EXAMPLES={'Compression + saturation':'Build a plugin with compressor and saturation','Vocal tone':'Build a plugin with bell eq and compressor','Soft clip':'Design: soft clip with drive 3','Hybrid spectral':'Unified: spectral: reduce muddiness; signal: soft clip with drive 2','Equation':'Equation: out=x*p0'}

def title_text(value,required=False):
    if not isinstance(value,str):raise ValueError('Invalid title')
    value=value.strip()
    if (required and not value) or len(value)>48 or any(ord(c)<32 or 0xd800<=ord(c)<=0xdfff for c in value):raise ValueError('Use up to 48 printable characters')
    return value

def compile_idea(idea):
    idea=idea.strip()
    if not idea or len(idea)>4096:raise ValueError('Enter a supported processing description')
    if idea.lower().startswith('unified:'):
        p=Product.from_description(idea.split(':',1)[1].strip())
        if len(p.graph['stages'])>4:raise ValueError('Unified Studio supports up to four stages')
        return p
    if idea.lower().startswith('equation:'):return SignalSession(idea.split(':',1)[1].strip())
    if idea.lower().startswith('design:'):return design(idea).session()
    return Session(idea)

def authored_layout(session,title,subtitle,width,height):
    title=title_text(title,True);subtitle=title_text(subtitle)
    if type(width) is not int or type(height) is not int or not 420<=width<=1200 or not 260<=height<=900:raise ValueError('Canvas range: 420–1200 × 260–900')
    doc=default_layout(session);doc.update(width=width,height=height)
    items=doc['components'];count=len(items);cols=min(6,max(1,min(count,width//100)));rows=max(1,math.ceil(count/cols));top=88 if subtitle else 60
    cellw=(width-24)//cols;cellh=(height-top-12)//rows
    if cellh<64 or cellw<72:raise ValueError('Choose a larger canvas for this many controls')
    for i,c in enumerate(items):
        control_h=min(160,cellh-6)
        c.update(x=12+(i%cols)*cellw,y=top+(i//cols)*cellh+(cellh-control_h)//2,w=cellw-6,h=control_h)
    items.append(dict(id=f'control-{count+1}',kind='label',param=None,text=title,x=12,y=8,w=width-24,h=32))
    if subtitle:items.append(dict(id=f'control-{count+2}',kind='label',param=None,text=subtitle,x=12,y=42,w=width-24,h=26))
    doc=validate_layout(doc,session)
    encode_layout(doc,session.manifest,session.spec['product_uuid'])
    return doc

def circuit_text(session):
    """Explain actual graph contracts, not imagined analog hardware."""
    m=session.manifest;lines=['INPUT  →  '+m['variant'].upper()+'  →  OUTPUT','', 'Product: '+session.spec['product_uuid'],'Latency: '+str(m['latency_samples'])+' samples' if 'latency_samples' in m else 'Latency: consult qualified runtime','']
    if isinstance(session,Product):
        for i,s in enumerate(session.graph['stages'],1):lines.extend([f'{i:02d}  {s.key}  /  {s.kind}',s.source,'Wet/dry mix with prepared latency alignment',''])
    elif isinstance(session,SignalSession):lines.extend(['Original equation / compiled Signal program',session.spec['source'],f"{session.program[8]} instructions; p0–p3 controls; state registers as declared",''])
    else:
        for i,s in enumerate(session.spec['chain'],1):lines.extend([f"{i:02d}  {s['id']}  /  {s['kind']}",f"Backend: {s['source']} / {s.get('candidate','existing component')}",''])
    lines.append('HOST PARAMETER BINDINGS')
    for p in m['parameters']:lines.append(f"{p['id']:10d}  {p['key']}  normalized={session.values[p['id']]:.4f}")
    lines.extend(['','State fingerprint: '+m.get('host_state_fingerprint',m.get('state_fingerprint','unavailable')),'','Logical DSP flow — not an analog electrical schematic.'])
    return '\n'.join(lines)

class CreationWizard:
    def __init__(self,app):
        self.app=app;self.step=0;self.session=None;self.compiled_idea=None;self.layout=None
        self.window=tk.Toplevel(app.root);self.window.title('SkellForge / Create');self.window.configure(bg=BG);self.window.geometry('920x610');self.window.minsize(860,570);self.window.transient(app.root);self.window.grab_set()
        self.title=tk.StringVar(self.window,'SKELL HEAT');self.subtitle=tk.StringVar(self.window,'');self.idea=tk.StringVar(self.window,EXAMPLES['Compression + saturation']);self.font=tk.StringVar(self.window,'Sans');self.style=tk.StringVar(self.window,'Crypt Glass');self.width=tk.StringVar(self.window,'760');self.height=tk.StringVar(self.window,'440')
        self.progress=tk.Label(self.window,bg=BG,fg=GOLD,font=('Segoe UI',10,'bold'),anchor='w');self.progress.pack(fill='x',padx=24,pady=(16,0))
        self.heading=tk.Label(self.window,bg=BG,fg=WHITE,font=('Segoe UI',23,'bold'),anchor='w');self.heading.pack(fill='x',padx=24,pady=(4,12))
        area=tk.Frame(self.window,bg=BG);area.pack(fill='both',expand=True,padx=24)
        area.columnconfigure(0,weight=6);area.columnconfigure(1,weight=5);area.rowconfigure(0,weight=1)
        self.form=tk.Frame(area,bg=BG);self.form.grid(row=0,column=0,sticky='nsew',padx=(0,20));self.preview=tk.Canvas(area,bg=PANEL,highlightthickness=1,highlightbackground=LINE,width=340,height=300);self.preview.grid(row=0,column=1,sticky='nsew');self.preview.bind('<Configure>',lambda e:self.draw())
        self.status=tk.Label(self.window,bg=BG,fg=GOLD,wraplength=820,justify='left',anchor='w');self.status.pack(fill='x',padx=24,pady=4)
        nav=tk.Frame(self.window,bg=BG);nav.pack(fill='x',padx=24,pady=(6,16))
        self.back=self.button(nav,'Back',self.previous);self.back.pack(side='left');self.button(nav,'Cancel',self.window.destroy).pack(side='left',padx=8);self.next=self.button(nav,'Continue',self.advance,True);self.next.pack(side='right')
        for v in (self.title,self.subtitle,self.font,self.style,self.width,self.height):v.trace_add('write',lambda *args:self.draw())
        self.show()
    def label(self,parent,text):return tk.Label(parent,text=text,bg=BG,fg=MUTED,font=('Segoe UI',10),justify='left',anchor='w',wraplength=420)
    def button(self,parent,text,fn,primary=False):return tk.Button(parent,text=text,command=fn,bg=GREEN if primary else PANEL,fg=BG if primary else WHITE,activebackground=LINE,activeforeground=WHITE,relief='flat',bd=0,padx=12,pady=8,font=('Segoe UI',10,'bold'),cursor='hand2')
    def entry(self,label,var):
        self.label(self.form,label).pack(fill='x',pady=(6,4));e=tk.Entry(self.form,textvariable=var,bg='#e7e8dc',fg='#14211c',insertbackground='#14211c',font=('Segoe UI',13),relief='flat');e.pack(fill='x',ipady=7);return e
    def choices(self,parent,items,var,cols=2):
        group=tk.Frame(parent,bg=BG);group.pack(fill='x',pady=8)
        for i,(name,value) in enumerate(items):
            group.columnconfigure(i%cols,weight=1)
            b=tk.Radiobutton(group,text=name,variable=var,value=value,indicatoron=False,bg=PANEL,fg=WHITE,selectcolor=LINE,activebackground=LINE,activeforeground=WHITE,relief='flat',font=('Segoe UI',10),padx=6,pady=10)
            if name in STYLES:
                shade,accent,ink=STYLES[name];b.configure(bg=shade,fg=ink,selectcolor=shade,highlightthickness=2,highlightbackground=accent,highlightcolor=accent)
            b.grid(row=i//cols,column=i%cols,sticky='ew',padx=3,pady=3)
    def show(self):
        for c in self.form.winfo_children():c.destroy()
        self.progress.configure(text=f'{self.step+1:02d} / 04     '+ '━'*(self.step+1)+'─'*(3-self.step));self.heading.configure(text=('Name your instrument','Design the sound','Choose a material direction','Shape and review')[self.step]);self.back.configure(state='normal' if self.step else 'disabled');self.next.configure(text='Create project' if self.step==3 else 'Continue');self.status.configure(text='')
        if self.step==0:
            self.entry('PLUGIN TITLE',self.title).focus_set();self.entry('SUBTITLE  /  OPTIONAL',self.subtitle)
            self.label(self.form,'Title typography — saved in appearance').pack(fill='x',pady=(10,0));self.choices(self.form,[(x,x) for x in FONTS],self.font,3)
            self.label(self.form,'Name and subtitle become editable native layout labels.').pack(fill='x',pady=8)
        elif self.step==1:
            self.entry('PROCESSING DESCRIPTION  /  SUPPORTED LOCAL GRAMMAR',self.idea).focus_set()
            self.label(self.form,'Choose a starting recipe, then edit the exact processing instructions. Unsupported instructions are rejected, not silently ignored.').pack(fill='x',pady=8)
            for name,idea in EXAMPLES.items():self.button(self.form,name,lambda v=idea:self.idea.set(v)).pack(fill='x',pady=2)
        elif self.step==2:
            self.label(self.form,'Choose the saved faceplate material. Export requires a native kit qualified for SKFGUI02 appearance.').pack(fill='x',pady=5)
            self.choices(self.form,[(x,x) for x in STYLES],self.style,2)
        else:
            self.label(self.form,'CANVAS SIZE  /  actual exported layout geometry').pack(fill='x')
            shapes=tk.Frame(self.form,bg=BG);shapes.pack(fill='x',pady=7)
            for i,(name,size) in enumerate(SHAPES.items()):
                shapes.columnconfigure(i%2,weight=1);self.button(shapes,name,lambda s=size:self.set_size(s)).grid(row=i//2,column=i%2,sticky='ew',padx=3,pady=3)
            self.entry('WIDTH  /  PX',self.width);self.entry('HEIGHT  /  PX',self.height)
            self.label(self.form,'After creation: edit every bound component in Design, inspect the actual DSP flow, save the project and use qualified export. Custom image assets are not supported yet. Older native kits require explicit legacy appearance.').pack(fill='x',pady=8)
        self.draw()
    def set_size(self,size):self.width.set(str(size[0]));self.height.set(str(size[1]))
    def previous(self):
        if self.step:self.step-=1;self.show()
    def advance(self):
        try:
            title_text(self.title.get(),True);title_text(self.subtitle.get())
            if self.step==1 and self.compiled_idea!=self.idea.get():
                self.session=compile_idea(self.idea.get());self.compiled_idea=self.idea.get()
            if self.step==3:
                if self.app.busy:raise ValueError('Finish the current Studio operation first')
                if self.session is None or self.compiled_idea!=self.idea.get():raise ValueError('Compile the processing description first')
                doc=va.with_appearance(authored_layout(self.session,self.title.get(),self.subtitle.get(),int(self.width.get()),int(self.height.get())),va.preset(self.style.get(),self.font.get()))
                if self.app.session is not None and not messagebox.askyesno('Create project','Replace the open in-memory project? Save it first to retain it.',parent=self.window):return
                self.app.stop_audio();self.app.latest_audio=None;self.app.session=self.session
                self.app.prompt.delete(0,'end');self.app.prompt.insert(0,self.session.prompt)
                self.app.draw_modules();self.app.visual.sync(self.session,doc);self.app.tabs.select(self.app.visual_tab)
                self.app.notify('Project created. Appearance and graph saved in the editable layout. Styled native export requires a qualified kit.');self.window.destroy();return
            self.step+=1;self.show()
        except (ValueError,TypeError,KeyError,OverflowError) as e:self.status.configure(text=str(e))
    def draw(self):
        c=self.preview
        if not c.winfo_exists():return
        c.delete('all');w,h=c.winfo_width(),c.winfo_height()
        if min(w,h)<30:return
        bg,accent,fg=STYLES[self.style.get()]
        try:pw,ph=int(self.width.get()),int(self.height.get());assert 420<=pw<=1200 and 260<=ph<=900
        except (ValueError,AssertionError):pw,ph=760,440
        scale=min((w-26)/pw,(h-72)/ph);a,b=pw*scale,ph*scale;x=(w-a)/2;y=(h-b)/2-8
        c.create_rectangle(x+3,y+4,x+a+3,y+b+4,fill='#090e0e',outline='');c.create_rectangle(x,y,x+a,y+b,fill=bg,outline=accent,width=2)
        c.create_rectangle(x+5,y+5,x+a-5,y+b-5,outline=accent,width=1)
        for px in (x+10,x+a-10):
            for py in (y+10,y+b-10):
                c.create_oval(px-2,py-2,px+2,py+2,fill=accent,outline='');c.create_line(px-1,py,px+1,py,fill=bg)
        c.create_line(x+20,y+b-8,x+a-20,y+b-8,fill=accent)
        c.create_text(w/2,y+max(10,23*scale),text=self.title.get()[:48],width=max(10,a-16),font=(FONTS[self.font.get()],max(10,int(25*scale)),'bold'),fill=fg)
        if self.subtitle.get():c.create_text(w/2,y+max(25,50*scale),text=self.subtitle.get()[:48],width=max(10,a-16),font=('Segoe UI',max(8,int(12*scale))),fill=fg)
        if self.session is not None and self.compiled_idea==self.idea.get():
            try:doc=authored_layout(self.session,self.title.get(),self.subtitle.get(),pw,ph)
            except ValueError:doc=None
            if doc:
                for item in doc['components']:
                    if item['kind']=='label':continue
                    cx=x+(item['x']+item['w']/2)*scale;cy=y+(item['y']+item['h']*.42)*scale;r=max(5,min(16,item['w']*scale*.22,item['h']*scale*.22));v=self.session.values[item['param']]
                    self.knob(c,cx,cy,r,v,accent,fg);c.create_text(cx,cy+r+9,text=item['text'][:18],font=('Segoe UI',7),fill=fg,width=max(20,item['w']*scale-3))
        else:
            for i in range(3):self.knob(c,x+a*(i+1)/4,y+b*.64,min(15,a*.055),(.24,.58,.82)[i],accent,fg)
        c.create_text(w/2,h-28,text='LIVE DESIGN PREVIEW  /  '+('BOUND GRAPH' if self.session is not None and self.compiled_idea==self.idea.get() else 'DECORATIVE'),fill=MUTED,font=('Segoe UI',9,'bold'))
        c.create_text(w/2,h-12,text=self.style.get()+'  ·  saved appearance',fill=MUTED,font=('Segoe UI',8))
    @staticmethod
    def knob(c,x,y,r,v,accent,fg):
        c.create_oval(x-r-3,y-r-3,x+r+3,y+r+3,outline=accent,width=1);c.create_arc(x-r-3,y-r-3,x+r+3,y+r+3,start=225,extent=-270*v,style='arc',outline=accent,width=3);c.create_oval(x-r,y-r,x+r,y+r,fill='#687773',outline='#9aaba4');c.create_oval(x-r*.85,y-r*.85,x+r*.85,y+r*.85,fill='#53635e',outline='#92a19b');
        for j in range(20):
            theta=math.tau*j/20;shade='#778880' if j%2==0 else '#43534c';c.create_line(x+math.cos(theta)*r*.3,y+math.sin(theta)*r*.3,x+math.cos(theta)*r*.76,y+math.sin(theta)*r*.76,fill=shade)
        a=math.radians(135+270*v);c.create_line(x,y,x+math.cos(a)*r*.8,y+math.sin(a)*r*.8,fill=fg,width=2)

def show_circuit(app):
    if app.session is None:app.notify('Create or open a project first',True);return
    w=tk.Toplevel(app.root);w.title('SkellForge / Circuit Workbench');w.geometry('780x580');w.configure(bg=BG)
    tk.Label(w,text='ACTUAL DSP FLOW  /  CONTRACT INSPECTOR',bg=BG,fg=GREEN,font=('Segoe UI',12,'bold')).pack(anchor='w',padx=12,pady=10)
    actions=tk.Frame(w,bg=BG);actions.pack(fill='x',padx=12,pady=(0,6))
    def edit():
        if app.busy:return
        w.destroy();app.tabs.select(app.graph_tab)
    def equation():
        if app.busy:return
        w.destroy();edit_signal_equation(app)
    tk.Button(actions,text='EDIT CIRCUIT DRAFT',command=edit,bg=GREEN,fg=BG,relief='flat',padx=8,pady=5).pack(side='left')
    if isinstance(app.session,SignalSession):tk.Button(actions,text='EDIT EQUATION',command=equation,bg=PANEL,fg=WHITE,relief='flat',padx=8,pady=5).pack(side='left',padx=6)
    f=tk.Frame(w,bg=BG);f.pack(fill='both',expand=True,padx=12,pady=(0,12));t=tk.Text(f,bg=PANEL,fg=WHITE,wrap='word',font=('Consolas',10),relief='flat');s=ttk.Scrollbar(f,command=t.yview);s.pack(side='right',fill='y');t.configure(yscrollcommand=s.set);t.pack(fill='both',expand=True);t.insert('1.0',circuit_text(app.session));t.configure(state='disabled')


def edit_signal_equation(app):
    """Validate an edited equation as a new product, preserving the original."""
    from tkinter import simpledialog
    old=app.session
    if not isinstance(old,SignalSession) or app.busy:return
    source=simpledialog.askstring('Edit equation / new product','Bounded Signal equation (new identity; old project unchanged)',initialvalue=old.spec['source'].split('\n# Forge',1)[0],parent=app.root)
    if source is None:return
    try:
        candidate=SignalSession(source)
        for old_id,new_id in zip(old.values,candidate.values):candidate.set(new_id,old.values[old_id])
        app.adopt_visual_session(candidate)
    except (ValueError,TypeError,KeyError) as exc:app.notify(str(exc),True)
