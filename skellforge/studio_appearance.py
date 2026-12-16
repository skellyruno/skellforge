"""Real appearance editor for the current visual layout, transactional on apply."""
import tkinter as tk
from tkinter import ttk,colorchooser
from . import visual_appearance as va
from .studio_visual import BG,PANEL,GREEN,WHITE,MUTED

class AppearanceDialog:
    def __init__(self,workspace):
        self.workspace=workspace;self.session=workspace.session;self.original=workspace.doc
        self.window=tk.Toplevel(workspace.app.root);self.window.title('SkellForge / Appearance');self.window.configure(bg=BG);self.window.transient(workspace.app.root);self.window.grab_set()
        self.window.geometry('520x440');self.window.minsize(460,420)
        frame=tk.Frame(self.window,bg=BG);frame.pack(fill='both',expand=True,padx=18,pady=12)
        tk.Label(frame,text='FACEPLATE MATERIAL',bg=BG,fg=GREEN,font=('Segoe UI',15,'bold')).pack(anchor='w')
        self.preset=tk.StringVar(self.window,'Crypt Glass');cb=ttk.Combobox(frame,textvariable=self.preset,values=list(va.PRESETS),state='readonly');cb.pack(fill='x',pady=8);cb.bind('<<ComboboxSelected>>',self.choose_preset)
        theme=workspace.doc.get('appearance',va.preset());self.fields={}
        for key in va.COLORS:
            row=tk.Frame(frame,bg=BG);row.pack(fill='x',pady=3);tk.Label(row,text=key.title(),bg=BG,fg=WHITE,width=13,anchor='w').pack(side='left');v=tk.StringVar(self.window,theme[key]);self.fields[key]=v;tk.Entry(row,textvariable=v).pack(side='left',fill='x',expand=True);tk.Button(row,text='Pick',command=lambda k=key:self.pick(k),bg=PANEL,fg=WHITE).pack(side='right',padx=5)
        for key,items in [('font',va.FONTS),('finish',va.FINISHES)]:
            row=tk.Frame(frame,bg=BG);row.pack(fill='x',pady=3);tk.Label(row,text=key.title(),bg=BG,fg=WHITE,width=13,anchor='w').pack(side='left');v=tk.StringVar(self.window,theme[key]);self.fields[key]=v;ttk.Combobox(row,textvariable=v,values=items,state='readonly').pack(side='left',fill='x',expand=True)
        self.status=tk.Label(frame,bg=BG,fg=MUTED,wraplength=470,justify='left',text='Saved appearance uses SKFGUI02. Older native kits refuse styled exports.');self.status.pack(fill='x',pady=6)
        buttons=tk.Frame(frame,bg=BG);buttons.pack(fill='x',side='bottom')
        for text,cmd in [('Cancel',self.window.destroy),('Legacy appearance',self.legacy),('Apply',self.apply)]:tk.Button(buttons,text=text,command=cmd,bg=GREEN if text=='Apply' else PANEL,fg=BG if text=='Apply' else WHITE,relief='flat',padx=8,pady=6).pack(side='right',padx=3)
    def choose_preset(self,event=None):
        for k,v in va.preset(self.preset.get(),self.fields['font'].get()).items():self.fields[k].set(v)
    def pick(self,k):
        try:_,color=colorchooser.askcolor(self.fields[k].get(),parent=self.window)
        except tk.TclError:self.status.configure(text='Enter a valid colour first');return
        if color:self.fields[k].set(color.lower())
    def commit(self,doc):
        if not self.workspace.guard() or self.workspace.session is not self.session or self.workspace.doc is not self.original:raise ValueError('Project changed; reopen Appearance')
        self.workspace.commit(doc);self.window.destroy()
    def apply(self):
        try:self.commit(va.with_appearance(self.original,{k:v.get().strip() for k,v in self.fields.items()}))
        except ValueError as exc:self.status.configure(text=str(exc))
    def legacy(self):
        try:self.commit(va.without_appearance(self.original))
        except ValueError as exc:self.status.configure(text=str(exc))
