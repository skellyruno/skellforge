"""Actual launch workspace shared through the existing Studio callbacks.

The hero is a decorative, vector-drawn design preview, not an audio meter.
No new project or processing engine is created on startup.
"""
from __future__ import annotations
import math
import tkinter as tk
from tkinter import messagebox

BG='#0b1717'; PANEL='#122523'; LINE='#33534b'; GREEN='#86d6af'; WHITE='#edf4eb'; MUTED='#a8bcb2'; CREAM='#e5e6d7'; DARK='#182d28'

class HomeWorkspace:
    def __init__(self,app,parent):
        self.app=app
        parent.configure(bg=BG)
        main=tk.Frame(parent,bg=BG);main.pack(fill='both',expand=True,padx=24,pady=12)
        self.preview=tk.Canvas(main,bg=BG,highlightthickness=0,height=168)
        self.preview.pack(fill='both',expand=True,pady=(0,5));self.preview.bind('<Configure>',self.draw)
        tk.Label(main,text='Create a plugin',bg=BG,fg=WHITE,font=('Segoe UI',25,'bold')).pack(pady=(2,0))
        tk.Label(main,text='One project. Original DSP. Your own interface.',bg=BG,fg=MUTED,font=('Segoe UI',10)).pack(pady=(0,10))
        cards=tk.Frame(main,bg=BG);cards.pack(fill='x');cards.columnconfigure((0,1),weight=1,uniform='action')
        self.assistant=self.card(cards,0,'Use Build Assistant','Describe a sound or processing chain.\nStart from the existing prompt builder.',self.assist)
        self.manual=self.card(cards,1,'Build Manually','Start a blank graph draft.\nAdd, arrange and bind your own stages.',self.manual_start)
        links=tk.Frame(main,bg=BG);links.pack(pady=(9,7))
        self.import_btn=self.button(links,'Import source / ZIP',self.import_source);self.import_btn.pack(side='left',padx=5)
        self.open_btn=self.button(links,'Open project / shared draft',app.open_project);self.open_btn.pack(side='left',padx=5)
        self.catalog=self.button(links,'Browse catalog',self.browse);self.catalog.pack(side='left',padx=5)
        targets=tk.Frame(main,bg=PANEL,highlightbackground=LINE,highlightthickness=1);targets.pack(fill='x')
        tk.Label(targets,text='EXPORT TARGETS',bg=PANEL,fg=GREEN,font=('Segoe UI',9,'bold')).pack(side='left',padx=10,pady=9)
        self.source=self.button(targets,'Source project',lambda:self.export_action('source'));self.source.pack(side='left',padx=3,pady=6)
        self.vst=self.button(targets,'VST3',lambda:self.export_action('vst3'));self.vst.pack(side='left',padx=3,pady=6)
        self.graph=self.button(targets,'Instant graph',lambda:self.export_action('graph'));self.graph.pack(side='left',padx=3,pady=6)
        tk.Label(targets,text='SKL / builder VST3: not available',bg=PANEL,fg=MUTED,font=('Segoe UI',9)).pack(side='right',padx=10)
        self.state=tk.Label(main,text='',anchor='w',bg=BG,fg=MUTED,font=('Segoe UI',9));self.state.pack(fill='x',pady=(8,0))
        self.sync()
    def button(self,parent,text,fn):
        return tk.Button(parent,text=text,command=fn,bg=PANEL,fg=WHITE,activebackground=LINE,activeforeground=WHITE,relief='flat',bd=0,padx=10,pady=5,font=('Segoe UI',10),cursor='hand2',highlightthickness=1,highlightbackground=LINE)
    def card(self,parent,col,title,description,fn):
        # Real focusable button; all text and surfaces are actionable.
        b=tk.Button(parent,text=title+'\n'+description,command=fn,bg=CREAM,fg=DARK,activebackground='#c6daca',activeforeground=DARK,font=('Segoe UI',11),justify='left',anchor='w',relief='flat',bd=0,padx=17,pady=14,cursor='hand2',highlightthickness=1,highlightbackground=LINE)
        b.grid(row=0,column=col,sticky='ew',padx=(0,6) if col==0 else (6,0));return b
    def draw(self,event=None):
        c=self.preview;c.delete('all');w,h=c.winfo_width(),c.winfo_height()
        if w<10 or h<10:return
        width=min(w-20,560);height=min(h-12,220);x=(w-width)/2;y=(h-height)/2
        # Native vector drawing only; no generated artwork or fake metering.
        c.create_rectangle(x+4,y+5,x+width+4,y+height+5,fill='#06100f',outline='')
        c.create_rectangle(x,y,x+width,y+height,fill='#0c1b19',outline=LINE,width=2)
        c.create_line(x+14,y+2,x+width-14,y+2,fill=GREEN,width=1)
        c.create_text(w/2,y+20,text='S K E L L   /   F O R G E',font=('Segoe UI',13,'bold'),fill=WHITE)
        c.create_text(w/2,y+39,text='DESIGN PREVIEW  /  NO AUDIO',font=('Segoe UI',8),fill=MUTED)
        r=max(13,min(26,(height-76)/3));cy=y+height*.64
        for i,(name,value) in enumerate((('DRIVE',.24),('TONE',.58),('MIX',.82))):
            cx=x+width*(i+1)/4
            c.create_oval(cx-r-6,cy-r-6,cx+r+6,cy+r+6,outline='#29443a',width=3)
            c.create_arc(cx-r-6,cy-r-6,cx+r+6,cy+r+6,start=225,extent=-270*value,style='arc',outline=GREEN,width=3)
            c.create_oval(cx-r,cy-r,cx+r,cy+r,fill='#34443e',outline='#829289',width=1)
            for j in range(12):
                a=math.tau*j/12;c.create_line(cx+math.cos(a)*r*.22,cy+math.sin(a)*r*.22,cx+math.cos(a)*r*.88,cy+math.sin(a)*r*.88,fill='#43574d')
            a=math.radians(135+270*value);c.create_line(cx,cy,cx+math.cos(a)*r*.78,cy+math.sin(a)*r*.78,fill=WHITE,width=2)
            c.create_text(cx,cy+r+13,text=name,font=('Segoe UI',8,'bold'),fill=WHITE)
    def sync(self):
        active=self.app.session is not None
        self.state.configure(text=('Project open  /  '+str(len(self.app.session.values))+' controls' if active else 'No project open')+'   •   Offline development workspace; live DAW connection not established')
        for b in (self.source,self.vst,self.graph):b.configure(state='normal' if active else 'disabled')
    def assist(self):
        if self.app.busy:return
        self.app.tabs.select(self.app.design);self.app.prompt.focus_set();self.app.prompt.selection_range(0,'end')
        self.app.notify('Describe your plugin, then Create. Existing bounded prompt/equation engine; no remote AI request.')
    def manual_start(self):
        if self.app.busy:return
        g=self.app.graph
        if g.graph.nodes and not messagebox.askyesno('New graph draft','Start a blank draft? Your open project stays intact; current uncommitted graph edits will be replaced.',parent=self.app.root):return
        from .studio_visual import Graph
        g.graph=Graph();g.mode.set('Generic');g.configure_stage_buttons();g.refresh()
        self.app.tabs.select(self.app.graph_tab)
        self.app.notify('Blank graph draft. Add stages or switch to Unified; Create Project commits a new identity.')
    def import_source(self):
        if self.app.busy:return
        self.app.tabs.select(self.app.import_tab);self.app.import_workspace.open()
    def browse(self):
        if not self.app.busy:self.app.tabs.select(self.app.graph_tab);self.app.graph.catalog.focus_set()
    def export_action(self,target):
        if self.app.busy or self.app.session is None:return
        self.app.tabs.select(self.app.audio)
        {'source':self.app.export,'vst3':self.app.export_instant_vst3,'graph':self.app.export_instant}[target]()
