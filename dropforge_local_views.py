"""Read-only process metrics and local game-profile list. No engine controls."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from time import monotonic, process_time
import os
import sys
import tkinter as tk
from tkinter import ttk

from dropforge_design import suite_locale

def _text(pt,en):
    return suite_locale(pt,en)

def own_rss_bytes():
    """Return this process's Windows working set, not system RAM or a guess."""
    if sys.platform!="win32":
        return None
    class Memory(ctypes.Structure):
        _fields_=[("cb",wintypes.DWORD),("faults",wintypes.DWORD)]+[
            (field,ctypes.c_size_t) for field in
            ("peak_ws","ws","peak_paged","paged","peak_nonpaged","nonpaged","pagefile","peak_pagefile")
        ]
    try:
        kernel=ctypes.WinDLL("kernel32",use_last_error=True)
        get_current=kernel.GetCurrentProcess
        get_current.argtypes=[]
        get_current.restype=wintypes.HANDLE
        get_memory=kernel.K32GetProcessMemoryInfo
        get_memory.argtypes=[wintypes.HANDLE,ctypes.POINTER(Memory),wintypes.DWORD]
        get_memory.restype=wintypes.BOOL
        value=Memory()
        value.cb=ctypes.sizeof(value)
        if get_memory(get_current(),ctypes.byref(value),value.cb):
            return value.ws
    except (AttributeError,OSError):
        return None
    return None

def app_cpu(previous,current,logical_cpus):
    interval=current[0]-previous[0]
    used=current[1]-previous[1]
    if interval<=0 or used<0 or not logical_cpus or logical_cpus<1:
        return None
    return min(100.0,100.0*used/interval/logical_cpus)

def elapsed_label(seconds):
    mins,secs=divmod(max(0,int(seconds)),60)
    hrs,mins=divmod(mins,60)
    return f"{hrs:02}:{mins:02}:{secs:02}"

class MonitorHeader:
    """Metrics for the local process; the original real console stays below."""
    def __init__(self,manager,parent):
        self.manager=manager
        self.parent=parent
        self.start_time=monotonic()
        self._previous=None
        self._timer=None
        self._values={}
        self._compact=None
        self._parts=[]
        parent.columnconfigure(0,weight=1)
        ttk.Label(parent,text=_text("Monitoramento","Monitoring"),style="SuiteTitle.TLabel").grid(row=0,column=0,sticky="w")
        self.subtitle=tk.StringVar(parent,value=_text("Sessão, canais e uso do processo.",
                                                      "Session, channels and process usage."))
        ttk.Label(parent,textvariable=self.subtitle,width=1,style="SuiteSub.TLabel").grid(
            row=1,column=0,sticky="ew",pady=(2,6))
        ttk.Button(parent,text="Mini HUD",style="SuitePrimary.TButton",command=manager.show_hud).grid(row=0,column=1,rowspan=2,sticky="e")
        cards=ttk.Frame(parent,style="Suite.TFrame")
        cards.grid(row=2,column=0,columnspan=2,sticky="ew")
        for i,(key,label) in enumerate((
            ("session",_text("Sessão local","Local session")),
            ("channels",_text("Canais em lista","Listed channels")),
            ("cpu",_text("CPU do app","App CPU")),
            ("memory",_text("RAM do app","App RAM")),
        )):
            cards.columnconfigure(i,weight=1,uniform="monitor")
            cell=ttk.Frame(cards,padding=(12,8),style="SuiteCard.TFrame")
            cell.grid(row=0,column=i,sticky="nsew",padx=(0,8 if i<3 else 0))
            caption=ttk.Label(cell,text=label,style="SuiteMuted.TLabel")
            value=tk.StringVar(cell,value="—")
            detail=ttk.Label(cell,textvariable=value,style="SuiteMetric.TLabel")
            caption.grid(row=0,column=0,sticky="w")
            detail.grid(row=1,column=0,sticky="w")
            self._parts.append((cell,caption,detail))
            self._values[key]=value
        parent.master.bind("<Configure>",self._layout,add="+")
        parent.bind("<Map>",self._map,add="+")
        parent.bind("<Unmap>",self._unmap,add="+")
        parent.bind("<Destroy>",self._unmap,add="+")
    def _layout(self,event=None):
        if event is not None and event.widget is not self.parent.master:
            return
        compact=self.parent.master.winfo_height()<750
        if compact==self._compact:
            return
        self._compact=compact
        original_status=self.manager.status.frame
        if compact:
            original_status.grid_remove()
        else:
            original_status.grid()
        for cell,caption,detail in self._parts:
            cell.configure(padding=(8,4) if compact else (12,8))
            detail.configure(style="SuiteCardTitle.TLabel" if compact else "SuiteMetric.TLabel")
            detail.grid(row=0,column=1,sticky="e",padx=(5,0)) if compact else detail.grid(row=1,column=0,sticky="w")
            cell.columnconfigure(0,weight=1)

    def _map(self,event):
        if event.widget is self.parent and self._timer is None:
            self._timer=self.parent.after_idle(self._tick)
    def _unmap(self,event):
        if event.widget is self.parent and self._timer is not None:
            self.parent.after_cancel(self._timer)
            self._timer=None
            self._previous=None
    def _tick(self):
        self._timer=None
        if not self.parent.winfo_viewable():
            return
        self._layout()
        status=" ".join(self.manager.status._text.split())
        self.subtitle.set(status[:105] if status else _text("Sessão, canais e uso do processo.",
                                                            "Session, channels and process usage."))
        now=(monotonic(),process_time())
        cpu=app_cpu(self._previous,now,os.cpu_count()) if self._previous else None
        self._previous=now
        rss=own_rss_bytes()
        self._values["session"].set(elapsed_label(now[0]-self.start_time))
        self._values["channels"].set(str(len(self.manager.channels._table.get_children())))
        self._values["cpu"].set("—" if cpu is None else f"{cpu:.1f}%")
        self._values["memory"].set("—" if rss is None else f"{rss/1024**2:.0f} MiB")
        self._timer=self.parent.after(2000,self._tick)

class ProjectsView:
    """Expose actual local game profiles as presets, not Twitch campaigns."""
    def __init__(self,manager,parent):
        self.manager=manager
        self.parent=parent
        self.items={}
        parent.columnconfigure(0,weight=1)
        parent.rowconfigure(3,weight=1)
        ttk.Label(parent,text=_text("Projetos locais","Local projects"),style="SuiteTitle.TLabel").grid(row=0,column=0,sticky="w")
        ttk.Label(parent,text=_text("Perfis de jogos salvos no DropForge. Eles não criam campanhas na Twitch.",
                                     "Game profiles saved in DropForge. They do not create Twitch campaigns."),
                  style="SuiteSub.TLabel").grid(row=1,column=0,columnspan=2,sticky="w",pady=(3,15))
        ttk.Button(parent,text=_text("Gerenciar perfis","Manage profiles"),style="SuitePrimary.TButton",
                   command=manager.open_games).grid(row=0,column=1,sticky="e")
        panel=ttk.Frame(parent,padding=12,style="SuiteCard.TFrame")
        panel.grid(row=3,column=0,columnspan=2,sticky="nsew")
        panel.rowconfigure(0,weight=1)
        panel.columnconfigure(0,weight=1)
        self.table=ttk.Treeview(panel,columns=("name","priority","excluded"),show="headings",
                                style="Suite.Treeview",selectmode="browse")
        self.table.grid(row=0,column=0,sticky="nsew")
        scroll=ttk.Scrollbar(panel,orient="vertical",command=self.table.yview)
        scroll.grid(row=0,column=1,sticky="ns")
        self.table.configure(yscrollcommand=scroll.set)
        for c,t,w in (("name",_text("Perfil","Profile"),240),("priority",_text("Jogos prioritários","Priority games"),145),("excluded",_text("Excluídos","Excluded"),120)):
            self.table.heading(c,text=t,anchor="w")
            self.table.column(c,width=w,anchor="w",minwidth=80)
        self.status=tk.StringVar(panel)
        ttk.Label(panel,textvariable=self.status,style="SuiteMuted.TLabel").grid(row=1,column=0,sticky="w",pady=(9,0))
        ttk.Button(panel,text=_text("Editar no painel de jogos","Edit in game settings"),style="Suite.TButton",
                   command=self.open_item).grid(row=1,column=1,sticky="e",pady=(9,0),padx=(8,0))
        self.table.bind("<Double-1>",lambda _event:self.open_item())
        self.table.bind("<Return>",lambda _event:self.open_item())
        parent.bind("<Map>",lambda e:self.refresh() if e.widget is parent else None,add="+")
    def refresh(self):
        profiles=getattr(self.manager.settings._profile_store,"profiles",())
        profiles=profiles if isinstance(profiles,(tuple,list)) else ()
        self.table.delete(*self.table.get_children())
        self.items.clear()
        for profile in profiles:
            item=self.table.insert("", "end",values=(profile.name,len(profile.priority),len(profile.excluded)))
            self.items[item]=profile
        self.status.set(_text("Nenhum perfil salvo. Crie um em Jogos.","No profile saved. Create one in Games.") if not profiles
                        else _text(f"{len(profiles)} perfis locais",f"{len(profiles)} local profiles"))
    def open_item(self):
        item=next(iter(self.table.selection()),None)
        profile=self.items.get(item)
        self.manager.open_games()
        if profile is not None:
            self.manager.settings._profile_name.set(profile.name)
