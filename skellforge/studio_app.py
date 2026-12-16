"""SkellForge Studio: restored desktop shell with the modern prompt workbench.

Original desktop styling/helpers from feature/local-studio-mvp. Legacy JUCE
designer remains on its original branch; no old-schema project is rewritten.
"""
from __future__ import annotations
import queue
import threading
import sys
import tkinter as tk
import tempfile
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from .studio_workbench import Session,audition,VOCAL_PRODUCT
from .factory_signal_plugin import SignalSession
from .factory_unified_product import Product
from .studio_unified import open_source
from .factory_signal_design import design,EXAMPLE,control_hints

BG = "#090b0b"
PANEL = "#141818"
RAISED = "#202727"
LINE = "#2e3a35"
GREEN = "#90ff44"
WHITE = "#f0f3ef"
MUTED = "#97a6a0"
RED = "#fd6974"


class StudioApp:
    def __init__(self):
        self.root=tk.Tk()
        self.root.title("SkellForge Studio — Native Workbench")
        self.root.geometry("1180x790")
        self.root.minsize(960,680)
        self.root.configure(bg=BG)
        self.session=None
        self.busy=False
        self.events=queue.SimpleQueue()
        self.work=tempfile.TemporaryDirectory(prefix="skellforge-studio-")
        self.serial=0
        self.latest_audio=None
        self._setup_styles()
        self._render_shell()
        self.poll_id=self.root.after(100,self._poll)
        self.root.protocol("WM_DELETE_WINDOW",self._close)

    def _setup_styles(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Dark.TNotebook", background=BG, borderwidth=0, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE)
        style.configure("Dark.TNotebook.Tab", background=RAISED, foreground=MUTED,
                        padding=(10, 9), bordercolor=LINE, lightcolor=LINE, darkcolor=LINE, font=("Segoe UI", 10, "bold"))
        style.map("Dark.TNotebook.Tab", background=[("selected", PANEL)],
                  foreground=[("selected", GREEN)])
        style.configure("Forge.TCombobox", fieldbackground=RAISED, background=RAISED,
                        foreground=WHITE, arrowcolor=GREEN, bordercolor=LINE)
        style.map("Forge.TCombobox",fieldbackground=[("readonly",RAISED)],foreground=[("readonly",WHITE)],selectbackground=[("readonly",RAISED)],selectforeground=[("readonly",WHITE)])
        self.root.option_add("*TCombobox*Listbox.background",RAISED)
        self.root.option_add("*TCombobox*Listbox.foreground",WHITE)
        self.root.option_add("*TCombobox*Listbox.selectBackground","#34512c")
        style.configure("Forge.Vertical.TScrollbar", background=RAISED, troughcolor=BG, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE, arrowcolor=MUTED)
        style.configure("Forge.Horizontal.TScale", background=GREEN, troughcolor=RAISED, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE)

    def label(self, parent, text, *, color=WHITE, size=10, bold=False, **kwargs):
        return tk.Label(parent, text=text, fg=color, bg=parent.cget("bg"),
                        font=("Segoe UI", size, "bold" if bold else "normal"), **kwargs)

    def button(self, parent, text, command, *, color=GREEN, fg=BG, width=None):
        return tk.Button(parent, text=text, command=command, bg=color, fg=fg,
                         activebackground=WHITE, activeforeground=BG, width=width,
                         relief="flat", bd=0, padx=12, pady=8,
                         font=("Segoe UI", 9, "bold"), cursor="hand2")

    def input(self, parent, value="", width=20):
        field = tk.Entry(parent, bg=RAISED, fg=WHITE, insertbackground=GREEN,
                         relief="flat", highlightthickness=1, highlightbackground=LINE,
                         highlightcolor=GREEN, font=("Consolas", 10), width=width)
        field.insert(0, str(value))
        return field


    def _render_shell(self):
        header=tk.Frame(self.root,bg=BG);header.pack(fill="x",padx=20,pady=(14,8))
        self.label(header,"SKELL",size=23,bold=True).pack(side="left")
        self.label(header,"FORGE",color=GREEN,size=23,bold=True).pack(side="left")
        self.label(header,"STUDIO  /  NATIVE WORKBENCH",color=MUTED,size=11,bold=True).pack(side="right")
        bar=tk.Frame(self.root,bg=PANEL);bar.pack(fill="x",padx=20,pady=(0,8))
        self.prompt=self.input(bar,"Build a plugin with EQ, compressor and saturation",width=60)
        self.prompt.pack(side="left",fill="x",expand=True,padx=10,pady=10)
        self.create_btn=self.button(bar,"CREATE",self.create);self.create_btn.pack(side="right",padx=10)
        tools=tk.Frame(self.root,bg=BG);tools.pack(fill="x",padx=20,pady=(0,6))
        self.button(tools,"VOCAL RECIPE",lambda:self.create(True),color=RAISED,fg=GREEN).pack(side="left",padx=(0,6))
        self.button(tools,"DESIGN",self.design_example,color=RAISED,fg=GREEN).pack(side="left",padx=6)
        self.button(tools,"EQUATION",self.equation_example,color=RAISED,fg=GREEN).pack(side="left",padx=6)
        self.button(tools,"OPEN",self.open_project,color=RAISED,fg=WHITE).pack(side="left",padx=6)
        self.label(tools,"OFFLINE  /  NATIVE  /  DEV",color=MUTED,bold=True).pack(side="right",padx=4)
        self.status=self.label(self.root,"Ready  •  no network or automatic installation",color=MUTED,anchor="w")
        self.status.pack(side="bottom",fill="x",padx=22,pady=(5,12))
        self.tabs=ttk.Notebook(self.root,style="Dark.TNotebook");self.tabs.pack(fill="both",expand=True,padx=20,pady=4)
        self.design=tk.Frame(self.tabs,bg=BG);self.build_tab=tk.Frame(self.tabs,bg=BG);self.audio=tk.Frame(self.tabs,bg=BG)
        for tab,title in ((self.design,"DESIGN"),(self.build_tab,"BUILD"),(self.audio,"AUDITION / EXPORT")):
            self.tabs.add(tab,text=title)
        design_bar=tk.Frame(self.design,bg=BG);design_bar.pack(fill="x",padx=8,pady=4)
        self.summary=self.label(design_bar,"Create a project from your prompt.",color=MUTED,size=11)
        self.summary.pack(side="left",padx=6,pady=8)
        self.button(design_bar,"SAVE PROJECT",self.export,color=RAISED,fg=GREEN).pack(side="right",padx=6)
        from .studio_wizard import show_circuit
        self.button(design_bar,"CIRCUIT",lambda:show_circuit(self),color=RAISED,fg=WHITE).pack(side="right",padx=6)
        shell=tk.Frame(self.design,bg=BG);shell.pack(fill="both",expand=True)
        self.canvas=tk.Canvas(shell,bg=BG,highlightthickness=0);self.canvas.pack(side="left",fill="both",expand=True)
        scroll=ttk.Scrollbar(shell,orient="vertical",command=self.canvas.yview,style="Forge.Vertical.TScrollbar");scroll.pack(side="right",fill="y")
        self.canvas.configure(yscrollcommand=scroll.set)
        self.modules=tk.Frame(self.canvas,bg=BG);self.window=self.canvas.create_window(0,0,anchor="nw",window=self.modules)
        self.modules.bind("<Configure>",lambda e:self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>",lambda e:self.canvas.itemconfigure(self.window,width=e.width))
        self.label(self.build_tab,"LOCAL QUALIFICATION",color=GREEN,size=13,bold=True).pack(anchor="w",padx=16,pady=(18,6))
        self.label(self.build_tab,"Instant graphs and original equations export without a compiler. Advanced source builds use installed MSVC/CMake or GCC/Clang.",color=MUTED,size=10,wraplength=900,justify="left").pack(anchor="w",padx=16)
        self.build_btn=self.button(self.build_tab,"BUILD + OPTIMIZE",self.build);self.build_btn.pack(anchor="w",padx=16,pady=12)
        self.log=tk.Text(self.build_tab,bg=PANEL,fg=WHITE,relief="flat",font=("Consolas",10),state="disabled",wrap="word")
        self.log.pack(fill="both",expand=True,padx=16,pady=(0,12))
        self.label(self.audio,"OFFLINE A/B  /  LOCAL AUDIO ONLY",color=GREEN,size=13,bold=True).pack(anchor="w",padx=16,pady=(18,6))
        self.label(self.audio,"Render dry and wet WAV from the bundled Instant engine or a qualified custom build. Controls affect the render; no live DAW playback.",color=MUTED,wraplength=900,justify="left").pack(anchor="w",padx=16)
        actions=tk.Frame(self.audio,bg=BG);actions.pack(fill="x",padx=16,pady=12)
        self.button(actions,"RENDER TEST TONE",lambda:self.render()).pack(side="left",padx=(0,6))
        self.button(actions,"RENDER LOCAL WAV",self.choose_wav,color=RAISED,fg=WHITE).pack(side="left",padx=6)
        self.button(actions,"EXPORT SOURCE / DEV ZIP",self.export,color=RAISED,fg=GREEN).pack(side="left",padx=6)
        self.button(actions,"EXPORT VST3",self.export_instant_vst3,color=GREEN,fg=BG).pack(side="left",padx=6)
        self.button(actions,"COPY VOCAL VST3",self.export_native,color=RAISED,fg=WHITE).pack(side="left",padx=6)
        playback=tk.Frame(self.audio,bg=BG);playback.pack(fill="x",padx=16,pady=(0,8))
        self.button(playback,"PLAY DRY",lambda:self.play("dry"),color=RAISED,fg=WHITE).pack(side="left",padx=(0,6))
        self.button(playback,"PLAY WET",lambda:self.play("wet"),color=RAISED,fg=GREEN).pack(side="left",padx=6)
        self.button(playback,"STOP",self.stop_audio,color=RAISED,fg=WHITE).pack(side="left",padx=6)
        self.button(playback,"EXPORT INSTANT GRAPH",self.export_instant,color=RAISED,fg=GREEN).pack(side="right",padx=6)
        self.button(playback,"ADVANCED NATIVE BUILD",self.build_native,color=RAISED,fg=WHITE).pack(side="right",padx=6)
        self.audio_result=tk.Text(self.audio,bg=PANEL,fg=WHITE,relief="flat",font=("Consolas",10),state="disabled",wrap="word")
        self.audio_result.pack(fill="both",expand=True,padx=16,pady=(0,12))
        from .studio_visual import VisualWorkspace,GraphWorkspace
        self.visual_tab=tk.Frame(self.tabs,bg=BG);self.graph_tab=tk.Frame(self.tabs,bg=BG)
        self.tabs.add(self.visual_tab,text="UI DESIGN");self.tabs.add(self.graph_tab,text="DSP GRAPH")
        self.visual=VisualWorkspace(self,self.visual_tab);self.graph=GraphWorkspace(self,self.graph_tab)
        from .studio_zip_import import ImportWorkspace
        self.import_tab=tk.Frame(self.tabs,bg=BG)
        self.tabs.add(self.import_tab,text="IMPORT / LAB")
        self.import_workspace=ImportWorkspace(self,self.import_tab)
        from .studio_home import HomeWorkspace
        self.home_tab=tk.Frame(self.tabs,bg=BG)
        self.tabs.insert(0,self.home_tab,text="HOME")
        self.home=HomeWorkspace(self,self.home_tab)
        def tab_changed(event=None):
            home=self.tabs.select()==str(self.home_tab)
            if home:
                bar.pack_forget();tools.pack_forget();self.home.sync()
            else:
                if not bar.winfo_manager():bar.pack(fill="x",padx=20,pady=(0,8),before=self.tabs)
                if not tools.winfo_manager():tools.pack(fill="x",padx=20,pady=(0,6),before=self.tabs)
                self.visual.sync(self.session)
        self.tabs.bind("<<NotebookTabChanged>>",tab_changed)
        self.tabs.select(self.home_tab);tab_changed()



    def notify(self,msg,error=False):self.status.configure(text=msg,fg=RED if error else MUTED)
    def write(self,widget,msg):
        widget.configure(state="normal");widget.insert("end",msg+"\n");widget.see("end");widget.configure(state="disabled")
    def design_example(self):
        if self.busy:return
        self.prompt.delete(0,'end');self.prompt.insert(0,EXAMPLE);self.prompt.focus_set()
        self.notify('Describe a supported signal design, then CREATE. No compiler needed.')
    def equation_example(self):
        if self.busy:return
        self.prompt.delete(0,'end');self.prompt.insert(0,'Equation: out = tanh(x*(1+4*p0))*(1-p1)+x*p1')
        self.prompt.focus_set()
        self.notify('Edit the equation, then CREATE. x=input; p0..p3=controls; s0..s3=previous state.')
    def create(self,verified=False):
        if self.busy:return
        try:
            prompt="Build a vocal suite" if verified else self.prompt.get()
            product=VOCAL_PRODUCT if verified else None
            if self.session and not verified and self.session.prompt==prompt:
                self.notify("This prompt is already open; adjust controls or export.");return
            if self.session and not messagebox.askyesno("New project","Replace this in-memory project? Export first to retain it.",parent=self.root):return
            unified=Product.from_description(prompt.split(':',1)[1].strip()) if prompt.lower().startswith('unified:') else None
            if unified and len(unified.graph['stages'])>4:raise ValueError('Unified Studio supports up to four stages')
            plan=design(prompt) if prompt.lower().startswith('design:') else None
            session=unified if unified else plan.session() if plan else SignalSession(prompt.split(':',1)[1].strip()) if prompt.lower().startswith('equation:') else Session(prompt,product)
            self.stop_audio();self.latest_audio=None;self.session=session
            if verified:self.prompt.delete(0,"end");self.prompt.insert(0,prompt)
            self.draw_modules();self.tabs.select(self.design)
            if plan:
                self.write(self.log,"Generated original signal program: "+ " → ".join(plan.stages)+"\n"+plan.source)
                self.notify("Original equations generated. Adjust controls, audition and export.")
            else:self.notify("Project generated. No native build has been claimed.")
        except (ValueError,TypeError,KeyError) as exc:self.notify(str(exc),True)
    def open_project(self):
        if self.busy:return
        path=filedialog.askopenfilename(filetypes=[("Forge project ZIP","*.zip")])
        if not path:return
        try:
            import zipfile
            if Path(path).stat().st_size>21_000_000:raise ValueError('Oversize project archive')
            with zipfile.ZipFile(path) as z:
                visual='visual-layout.json' in z.namelist()
            layout=None
            if visual:
                from .studio_visual import open_visual
                session,layout=open_visual(path)
            else:session=open_source(path)
            if self.session and not messagebox.askyesno("Open project","Replace this in-memory project?",parent=self.root):return
            self.stop_audio();self.latest_audio=None;self.session=session
            self.prompt.delete(0,"end");self.prompt.insert(0,session.prompt)
            self.draw_modules()
            if layout is not None:self.visual.sync(session,layout)
            self.tabs.select(self.visual_tab if layout is not None else self.design)
            self.notify("Project and preset restored. Rebuild to qualify; imported binaries are not loaded.")
        except Exception as exc:self.notify(str(exc),True)
    def adopt_visual_session(self,session):
        if self.busy:return
        if self.session and not messagebox.askyesno("Open project","Replace the in-memory project? Save it first to keep it.",parent=self.root):return
        self.stop_audio();self.latest_audio=None;self.session=session
        self.prompt.delete(0,'end');self.prompt.insert(0,session.prompt)
        self.draw_modules();self.tabs.select(self.design)
        self.notify("Native project opened. Build/optimize, audition or export using the installed kit.")

    def draw_modules(self):
        for child in self.modules.winfo_children():child.destroy()
        for col in range(3):self.modules.columnconfigure(col,weight=0,uniform="",minsize=0)
        m=self.session.manifest
        signal=isinstance(self.session,SignalSession)
        unified=isinstance(self.session,Product)
        self.summary.configure(text=f"{m['program_registers']} instructions / 4 live controls / ORIGINAL SIGNAL" if signal else f"{len(self.session.graph['stages'])} stages / {len(m['parameters'])} controls / {m['latency_samples']} samples latency / UNIFIED" if unified else f"{len(m['chain'])} stages   /   {len(m['parameters'])} live controls   /   {m['variant']}")
        lookup={p['id']:p for p in m['parameters']}
        hints=control_hints(self.session.spec['source']) if signal else {}
        if signal:
            from .studio_visual import signal_hints
            hints.update(signal_hints(self.session))
        used=set(self.session.program[16+i*12+3] for i in range(self.session.program[8]) if self.session.program[16+i*12]==2) if signal else set()
        modules=[{'family':'SIGNAL PROGRAM','source':'original equation','controls':[{'id':p['id'],'label':p['label']} for p in m['parameters']]}] if signal else [{'family':s.kind,'source':s.key,'controls':[{'id':p['id'],'label':'Mix' if p['slot']==4 else 'P'+str(p['slot'])} for p in m['parameters'] if p['stage']==s.key]} for s in self.session.graph['stages']] if unified else m['editor_contract']['module_order']
        for i,module in enumerate(modules):
            panel=tk.Frame(self.modules,bg=PANEL,highlightthickness=1,highlightbackground=LINE)
            panel.grid(row=i//3,column=i%3,columnspan=3 if signal else 1,sticky="nsew",padx=6,pady=5)
            self.modules.columnconfigure(i%3,weight=1,uniform="module")
            head=tk.Frame(panel,bg=RAISED);head.pack(fill="x")
            title={"pitch":"PITCH CORRECTION","bell-eq":"PARAMETRIC EQ"}.get(module["family"],module["family"].upper())
            self.label(head,f"{i+1:02d}  {title}",color=GREEN,bold=True,size=11).pack(side="left",padx=10,pady=8)
            self.label(head,module['source'],color=MUTED,size=9).pack(side="right",padx=10)
            body=tk.Frame(panel,bg=PANEL);body.pack(fill="x",expand=True)
            if signal:
                body.columnconfigure(0,weight=1,uniform="signal");body.columnconfigure(1,weight=1,uniform="signal")
                controls_panel=tk.Frame(body,bg=PANEL);controls_panel.grid(row=0,column=0,sticky="nsew",padx=(0,6),pady=8)
            else:controls_panel=body
            for entry in module['controls']:
                p=lookup[entry['id']]
                line=tk.Frame(controls_panel,bg=PANEL);line.pack(fill="x",padx=12,pady=4)
                hint=hints.get(int(entry['label'][1])) if signal else None
                active=not signal or int(entry['label'][1]) in used
                label=hint[0] if hint else entry['label'] if active else entry['label']+' (unused)'
                self.label(line,label,width=13,anchor="w",color=WHITE if active else MUTED).pack(side="left")
                value=self.label(line,"",color=GREEN,width=10,anchor="e");value.pack(side="right")
                def changed(v,p=p,value=value,hint=hint):
                    n=float(v);self.session.set(p['id'],n)
                    lo,hi=p['minimum'],p['maximum']
                    physical=lo*(hi/lo)**n if p.get('logarithmic',False) else lo+(hi-lo)*n
                    if hint:
                        _,lo,hi,unit=hint;display=f"{lo+(hi-lo)*n:.2f} {unit}"
                    elif p["unit"]=="Hz" and physical>=1000:display=f"{physical/1000:.2f} kHz"
                    elif p["unit"]=="ratio":display=f"{physical*100:.1f}%"
                    else:display=f"{physical:.2f} {p['unit']}"
                    value.configure(text=display)
                scale=ttk.Scale(line,from_=0,to=1,orient="horizontal",style="Forge.Horizontal.TScale")
                n=self.session.values[p['id']];scale.set(n);scale.configure(command=changed);scale.pack(side="left",fill="x",expand=True,padx=4);changed(n)
                def reset(event,scale=scale,p=p,changed=changed):
                    default=p.get("normalized_default",p.get("default"));scale.set(default);changed(default);return "break"
                if active:scale.bind("<Double-Button-1>",reset)
                else:scale.state(["disabled"]);value.configure(text="Reserved",fg=MUTED)
            self.label(panel,"",size=2).pack()
            if signal:
                details=tk.Frame(body,bg=BG);details.grid(row=0,column=1,sticky="nsew",padx=(6,10),pady=8)
                self.label(details,"SIGNAL SOURCE  /  READ ONLY",color=GREEN,bold=True,size=9).pack(anchor="w",padx=10,pady=(8,4))
                source_frame=tk.Frame(details,bg=BG);source_frame.pack(fill="both",expand=True,padx=6)
                source=tk.Text(source_frame,bg=BG,fg=MUTED,relief="flat",height=8,width=28,font=("Consolas",10),wrap="char",padx=10,pady=6)
                scroll=ttk.Scrollbar(source_frame,orient="vertical",command=source.yview,style="Forge.Vertical.TScrollbar");scroll.pack(side="right",fill="y")
                source.configure(yscrollcommand=scroll.set)
                source.insert("1.0",self.session.spec["source"].split("\n# Forge",1)[0]);source.configure(state="disabled");source.pack(side="left",fill="both",expand=True)
                self.label(controls_panel,"Unused slots are reserved for stable native IDs.",color=MUTED,size=9,wraplength=300,justify="left").pack(anchor="w",padx=12,pady=(8,4))
        self.visual.sync(self.session);self.graph.sync(self.session)
    def start(self,kind,work):
        if self.busy:return
        self.busy=True;self.create_btn.configure(state="disabled");self.build_btn.configure(state="disabled")
        self.notify("Local operation active...")
        def run():
            try:self.events.put((kind,work()))
            except Exception as exc:self.events.put(("error",str(exc)))
        threading.Thread(target=run,daemon=True).start()
    def next_path(self,name):
        self.serial+=1;return Path(self.work.name)/(name+"-"+str(self.serial))
    def build(self):
        if not self.session or self.busy:return
        if isinstance(self.session,SignalSession):
            from .factory_signal_ir import compile_signal
            try:raw=compile_signal(self.session.spec['source'],optimize=False)
            except ValueError as exc:self.notify('Baseline exceeds the bounded runtime: '+str(exc),True);return
            from .studio_signal_qualify import qualify_signal
            snapshot=self.session.snapshot()
            self.tabs.select(self.build_tab);self.write(self.log,f"Signal optimization: {raw[8]} → {snapshot.program[8]} instructions. Comparing native audio...")
            self.start('signal-qa',lambda:qualify_signal(snapshot));return
        if isinstance(self.session,Product):self.notify("Unified uses the bundled runtime and Instant VST3 validator; use Audition or Export VST3.");return
        session=self.session;dest=self.next_path("build")
        self.tabs.select(self.build_tab);self.write(self.log,"Compiling reviewed candidates and qualifying audio...")
        self.start("build",lambda:session.build(dest))
    def play(self,which):
        if not self.latest_audio or self.busy:return
        if sys.platform!="win32":
            self.notify("Integrated WAV playback is Windows-only; open the render files locally.",True);return
        import winsound
        try:
            winsound.PlaySound(str(self.latest_audio/(which+".wav")),winsound.SND_FILENAME|winsound.SND_ASYNC|winsound.SND_NODEFAULT)
            self.notify("Playing rendered "+which+" audio (not live processing).")
        except RuntimeError as exc:self.notify(str(exc),True)
    def stop_audio(self):
        if sys.platform=="win32":
            import winsound
            winsound.PlaySound(None,0)
    def choose_wav(self):
        if self.busy or not self.session:return
        name=filedialog.askopenfilename(filetypes=[("PCM WAV","*.wav")])
        if name:self.render(name)
    def render(self,input_file=None):
        if not self.session or self.busy:return
        runtime="forge-unified.dll" if isinstance(self.session,Product) else "forge-signal.dll" if isinstance(self.session,SignalSession) else "forge-instant.dll"
        report=getattr(self.session,"report",None)
        instant=not report and (Path(__file__).resolve().parents[2]/"runtime"/runtime).is_file()
        if not report and not instant:self.notify("Build and qualify this project first, or use the packaged Instant runtime.",True);return
        folder=filedialog.askdirectory(title="Choose a folder for new dry/wet renders")
        if not folder:return
        import uuid
        dest=Path(folder)/("Forge-AB-"+uuid.uuid4().hex[:8]);session=self.session.snapshot() if isinstance(self.session,(Product,SignalSession)) else self.session
        snapshot=dict(session.values)
        self.start("audio",lambda:(dest,audition(session,dest,input_file,values=snapshot,instant=instant)))
    def export(self):
        if not self.session or self.busy:return
        dest=filedialog.asksaveasfilename(defaultextension=".zip",filetypes=[("Forge source ZIP","*.zip")])
        if dest:
            try:self.session.export(dest);self.notify("Exported source, contract and available qualified DEV evidence.")
            except (ValueError,OSError) as exc:self.notify(str(exc),True)
    def export_instant(self):
        if not self.session or self.busy:return
        dest=filedialog.asksaveasfilename(defaultextension='.skellgraph',filetypes=[('Forge Instant graph','*.skellgraph')])
        if dest:
            try:self.session.export_instant(dest);self.notify('Exported compiler-free graph data; not a VST3 bundle.')
            except (ValueError,OSError) as exc:self.notify(str(exc),True)
    def export_instant_vst3(self,designed=False):
        if self.busy or not self.session:return
        from .studio_instant_vst3 import kit_root,graph_contract,export,verify_kit
        from .visual_layout_abi import export_resource
        if not designed and sys.platform!="win32":self.notify("Instant VST3 export requires Windows x64.",True);return
        if not (kit_root()/"native-kit.json").is_file():
            self.notify("This distribution has no qualified Instant VST3 kit. Advanced build remains available.",True);return
        layout=None
        try:
            m,_,pack=graph_contract(self.session)
            if designed:
                from .studio_visual import validate_layout
                self.visual.sync(self.session)
                layout=validate_layout(self.visual.doc,self.session)
                export_resource(layout,m,self.session.spec['product_uuid'],pack,verify_kit(kit_root()))
        except (ValueError,OSError) as exc:self.notify(str(exc),True);return
        if sys.platform!="win32":self.notify("Instant VST3 export requires Windows x64.",True);return
        dest=filedialog.asksaveasfilename(defaultextension=".zip",filetypes=[("Qualified VST3 ZIP","*.zip")])
        if not dest:return
        from .studio_workbench import Session
        snapshot=self.session.snapshot() if isinstance(self.session,(SignalSession,Product)) else Session(self.session.prompt,self.session.spec["product_uuid"])
        for id,value in self.session.values.items():snapshot.set(id,value)
        if designed:
            try:
                sm,_,sp=graph_contract(snapshot)
                export_resource(layout,sm,snapshot.spec["product_uuid"],sp,verify_kit(kit_root()))
            except (ValueError,OSError) as exc:self.notify(str(exc),True);return
        self.tabs.select(self.build_tab)
        self.write(self.log,"Exporting the precompiled native adapter and running the bundled VST3 validator (no compiler)...")
        self.start("native",lambda:export(snapshot,dest,layout=layout))
    def build_native(self):
        if self.busy or not self.session:return
        from .studio_native import compatible,export,NATIVE_REV,SDK_REV
        if sys.platform!="win32":self.notify("Native compilation requires Windows x64.",True);return
        if isinstance(self.session,(SignalSession,Product)):self.notify('Signal and Unified programs use the compiler-free export path.',True);return
        if not compatible(self.session):self.notify("Custom native DEV supports 1–6 original EQ, compressor and saturation stages.",True);return
        native=filedialog.askdirectory(title="Select trusted SkellNative checkout "+NATIVE_REV[:8])
        if not native:return
        sdk=filedialog.askdirectory(title="Select complete local Steinberg SDK "+SDK_REV[:8])
        if not sdk:return
        dest=filedialog.asksaveasfilename(defaultextension=".zip",filetypes=[("Qualified VST3 ZIP","*.zip")])
        if not dest:return
        session=self.session
        # Freeze normalized values at the user's export action.
        from .studio_workbench import Session
        snapshot=Session(session.prompt,session.spec["product_uuid"])
        for id,value in session.values.items():snapshot.set(id,value)
        self.tabs.select(self.build_tab)
        self.write(self.log,"Building native VST3 and running independent validator / loaded-binary checks...")
        self.start("native",lambda:export(snapshot,native,sdk,dest))
    def export_native(self):
        if not self.session or self.busy:return
        if isinstance(self.session,(SignalSession,Product)):self.notify('Use Export VST3 for Signal and Unified projects.',True);return
        source=filedialog.askopenfilename(title="Select exact verified compact Live VST3 ZIP",filetypes=[("VST3 ZIP","*.zip")])
        if not source:return
        dest=filedialog.asksaveasfilename(defaultextension=".zip")
        if dest:
            try:self.session.export_native(source,dest);self.notify("Copied verified native bundle. Current slider settings are not embedded.")
            except (ValueError,OSError) as exc:self.notify(str(exc),True)
    def _poll(self):
        import json
        while not self.events.empty():
            kind,result=self.events.get()
            self.busy=False;self.create_btn.configure(state="normal");self.build_btn.configure(state="normal")
            if kind=="build":
                self.write(self.log,json.dumps(result,indent=2));self.notify("Qualified portable DEV library: "+result['selected'])
            elif kind=="signal-qa":
                self.write(self.log,json.dumps(result,indent=2));self.notify("Signal instruction optimization: native parity passed. Listening not verified.")
            elif kind=="native":
                self.write(self.log,json.dumps(result,indent=2));self.notify("Qualified native DEV bundle exported. Physical FL Studio not tested.")
            elif kind=="audio":
                dest,report=result;self.latest_audio=dest;self.write(self.audio_result,str(dest)+"\n"+json.dumps(report,indent=2))
                self.notify("Dry and wet WAV rendered locally. Open them in your audio player.")
            else:self.write(self.log,"ERROR: "+result);self.notify(result,True)
        self.poll_id=self.root.after(100,self._poll)
    def _close(self):
        if self.busy:self.notify("Finish the local operation before closing.",True);return
        if self.session and not messagebox.askyesno("Close Studio","Close this in-memory project? Export it first to retain changes.",parent=self.root):return
        self.root.after_cancel(self.poll_id);self.stop_audio();self.work.cleanup();self.root.destroy()
    def run(self):self.root.mainloop()

def main():StudioApp().run()
if __name__=="__main__":main()
