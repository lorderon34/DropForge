"""DropForge dashboard. Presentation only; no network or persistent state."""

from __future__ import annotations

from math import isfinite
from time import monotonic
import tkinter as tk
from tkinter import font, ttk

from translate import _
from dropforge_design import NIGHT, DAY
from dropforge_artwork import ArtTiles


DARK = dict(bg=NIGHT["bg"], surface=NIGHT["card"], border=NIGHT["edge"], hero="#262034",
            violet=NIGHT["violet"], text=NIGHT["fg"], muted=NIGHT["muted"], blue="#8DC5FA",
            mint=NIGHT["green"], gold=NIGHT["yellow"], track=NIGHT["track"], pill="#203A32")
LIGHT = dict(bg=DAY["bg"], surface=DAY["card"], border=DAY["edge"], hero="#EEE3FC",
             violet=DAY["link"], text=DAY["fg"], muted=DAY["muted"], blue="#205B93",
             mint=DAY["green"], gold=DAY["yellow"], track=DAY["track"], pill="#E1F3E9")

COPY = {
    "title": ("Visão geral", "Overview"),
    "subtitle": ("Campanhas, recompensas e sua sessão Twitch em um só lugar.",
                 "Campaigns, rewards and your Twitch session in one place."),
    "active": ("Campanhas ativas", "Active campaigns"),
    "available": ("Drops resgatáveis", "Claimable Drops"),
    "collected": ("Resgates registrados", "Recorded claims"),
    "session": ("Tempo no app", "App session"),
    "featured": ("CAMPANHA EM DESTAQUE", "FEATURED CAMPAIGN"),
    "tracking": ("CAMPANHA ACOMPANHADA", "TRACKED CAMPAIGN"),
    "suggested": ("CAMPANHA SUGERIDA", "SUGGESTED CAMPAIGN"),
    "no_campaign": ("Sem campanha em destaque", "No featured campaign"),
    "waiting": ("O destaque aparece quando o inventário é carregado.",
                "A campaign appears here once the inventory loads."),
    "remaining": ("Restam {time}", "{time} remaining"),
    "view_campaign": ("Ver campanha", "View campaign"),
    "view_all": ("Ver todas →", "View all →"),
    "no_active": ("Nenhuma campanha ativa carregada.", "No active campaigns loaded."),
    "actions": ("Ações rápidas", "Quick actions"),
    "activity": ("Monitoramento", "Monitoring"),
    "manage_campaigns": ("Gerenciar campanhas", "Manage campaigns"),
    "account": ("Status da conta", "Account status"),
    "connected": ("Conectada", "Connected"),
    "disconnected": ("Desconectada", "Disconnected"),
    "account_status": ("Sessão Twitch conectada", "Twitch session connected"),
    "account_empty": ("Nenhuma sessão Twitch conectada", "No Twitch session connected"),
    "manage_account": ("Gerenciar conta", "Manage account"),
    "diagnostics": ("Diagnóstico", "Diagnostics"),
    "minimize": ("Minimizar para a bandeja", "Minimize to tray"),
    "local": ("DropForge para Windows", "DropForge for Windows"),
    "game": ("Campanha", "Campaign"),
    "progress": ("Progresso", "Progress"),
    "time": ("Tempo restante", "Time remaining"),
    "linked": ("Ativa", "Active"),
    "unlinked": ("Vincular", "Link account"),
    "campaign_count": ("{count} campanhas carregadas", "{count} loaded campaigns"),
}


def overview_text(key):
    return COPY[key][0 if _.current == "Português" else 1]


def time_label(seconds):
    seconds = max(0, int(seconds))
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}"


def progress_value(obj):
    progress = getattr(obj, "progress", None)
    if not isinstance(progress, (int, float)) or not isfinite(progress) or not 0 <= progress <= 1:
        return None
    return progress


def remaining_text(obj):
    minutes = getattr(obj, "remaining_minutes", None)
    if not isinstance(minutes, (int, float)) or not isfinite(minutes) or minutes < 0:
        return "—"
    return time_label(minutes * 60)


def _rounded(canvas, width, height, fill, outline):
    r = min(13, width // 2, height // 2)
    x, y = width - 1, height - 1
    points = (r, 0, x-r, 0, x, 0, x, r, x, y-r, x, y,
              x-r, y, r, y, 0, y, 0, y-r, 0, r, 0, 0, r, 0)
    canvas.create_polygon(points, fill=fill, outline=outline, smooth=True, splinesteps=16)


class Card(ttk.Frame):
    def __init__(self, parent, kind="surface", padding=(15, 12)):
        super().__init__(parent, style="Overview.TFrame")
        self.kind = kind
        self.palette = DARK
        self.art = tk.Canvas(self, bd=0, highlightthickness=0, background=DARK["bg"])
        self.art.place(x=0, y=0, relwidth=1, relheight=1)
        self.art.bind("<Configure>", self.paint)
        self.body = ttk.Frame(self, style=f"Overview{kind}.TFrame", padding=padding)
        self.body.pack(fill="both", expand=True, padx=9, pady=9)

    def paint(self, _event=None):
        self.art.delete("all")
        self.art.configure(background=self.palette["bg"])
        _rounded(self.art, self.winfo_width(), self.winfo_height(),
                 self.palette[self.kind], self.palette["border"])


class Glyph(tk.Canvas):
    def __init__(self, parent, kind, size=30):
        super().__init__(parent, width=size, height=size, borderwidth=0, highlightthickness=0)
        self.kind = kind
        self.size = size

    def paint(self, background, color):
        self.delete("all")
        self.configure(background=background)
        n = self.size / 28
        cv = lambda coords: [int(c*n) for c in coords]
        line = lambda *p: self.create_line(*cv(p), fill=color, width=2, capstyle="round", joinstyle="round")
        oval = lambda *p: self.create_oval(*cv(p), outline=color, width=2)
        box = lambda *p: self.create_rectangle(*cv(p), outline=color, width=2)
        if self.kind == "gift":
            box(4,10,24,24)
            line(3,14,25,14)
            line(14,11,14,24)
            line(14,10,8,9,7,6,10,4,14,10,18,4,21,6,20,9,14,10)
        elif self.kind == "calendar":
            box(4,6,24,24)
            line(4,11,24,11)
            line(9,4,9,8)
            line(19,4,19,8)
            line(9,17,13,21,19,15)
        elif self.kind == "check":
            oval(3,3,25,25)
            line(8,14,12,18,20,10)
        elif self.kind == "clock":
            oval(3,3,25,25)
            line(14,7,14,14,19,17)
        elif self.kind == "bolt":
            line(16,3,5,16,13,16,11,25,23,12,15,12,16,3)
        elif self.kind == "account":
            oval(9,3,19,13)
            self.create_arc(*cv((4,15,24,30)), start=0, extent=180, style="arc", outline=color, width=2)
            line(4,23,24,23)
        else:
            line(4,14,14,6,24,14,14,22,4,14)
            line(7,19,14,25,21,19)


class Overview:
    """Read-only overview connected to the existing GUI actions."""

    def __init__(self, manager, parent, *, version, open_activity):
        self.manager = manager
        self.parent = parent
        self.palette = DARK
        self._start = monotonic()
        self._timer = None
        self._hero_campaign = None
        self._hero_source = None
        self._hero_photo = None
        self._paint_key = None
        self._tiles = ArtTiles(parent)
        self._row_thumbs = []
        self._row_sources = []
        self._cards = []
        self._icons = []
        self._fonts = {}
        self._actions = {}
        self._rows = []
        self._snapshot = None

        parent.columnconfigure(0, weight=7, uniform="overview")
        parent.columnconfigure(1, weight=4, uniform="overview")
        parent.rowconfigure(3, weight=1)
        head = ttk.Frame(parent, style="Overview.TFrame")
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(5, 13))
        head.columnconfigure(0, weight=1)
        self._label(head, "title", overview_text("title"), "bg").grid(row=0, column=0, sticky="w")
        self._label(head, "muted", overview_text("subtitle"), "bg").grid(row=1, column=0, sticky="w", pady=(3, 0))
        self.session_status = self._label(head, "muted", "", "pill", padding=(12,7))
        self.session_status.grid(row=0, column=1, rowspan=2, sticky="e")

        facts = ttk.Frame(parent, style="Overview.TFrame")
        facts.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 11))
        self._values = {}
        for col, (key, glyph, tone) in enumerate((
            ("active", "gift", "violet"), ("available", "calendar", "blue"),
            ("collected", "check", "mint"), ("session", "clock", "gold"),
        )):
            facts.columnconfigure(col, weight=1, uniform="metrics")
            tile = self._card(facts, padding=(5, 3))
            tile.grid(row=0, column=col, sticky="nsew", padx=(0, 9 if col < 3 else 0))
            self._icon(tile.body, glyph, tone).grid(row=0, column=0, rowspan=2, padx=(0, 9), sticky="w")
            self._label(tile.body, "small", overview_text(key)).grid(row=0, column=1, sticky="w")
            self._values[key] = self._label(tile.body, "number", "—")
            self._values[key].grid(row=1, column=1, sticky="w", pady=(2, 0))

        self._hero = self._card(parent, "hero", (9, 8))
        self._hero.grid(row=2, column=0, sticky="nsew", padx=(0, 12), pady=(0, 11))
        h = self._hero.body
        h.columnconfigure(0, weight=1)
        h.rowconfigure(4, weight=1)
        self.hero_label = self._label(h, "overline", overview_text("featured"), "hero")
        self.hero_label.grid(row=0, column=0, sticky="w")
        identity = ttk.Frame(h, style="Overviewhero.TFrame")
        identity.grid(row=1,column=0,rowspan=2,sticky="ew",pady=(5,10))
        identity.columnconfigure(1,weight=1)
        self.hero_thumb = self._label(identity, "small", "", "hero")
        self.hero_thumb.grid(row=0,column=0,rowspan=2,sticky="w",padx=(0,8))
        self.hero_thumb.grid_remove()
        self.hero_game = self._label(identity, "hero_title", "", "hero", width=1)
        self.hero_game.grid(row=0, column=1, sticky="ew")
        self.hero_desc = self._label(identity, "muted", "", "hero", width=1)
        self.hero_desc.grid(row=1, column=1, sticky="ew", pady=(2, 0))
        meters = ttk.Frame(h, style="Overviewhero.TFrame")
        meters.grid(row=3, column=0, sticky="ew")
        meters.columnconfigure(0, weight=1)
        self.hero_progress = ttk.Progressbar(meters, style="Overview.Horizontal.TProgressbar")
        self.hero_progress.grid(row=0, column=0, sticky="ew", padx=(0, 9))
        self.hero_percent = self._label(meters, "strong", "—", "hero", width=5)
        self.hero_percent.grid(row=0, column=1, sticky="e")
        self.hero_time = self._label(h, "small", "—", "hero")
        self.hero_time.grid(row=4, column=0, sticky="nw", pady=(8, 7))
        self._button(h, "view_campaign", self._open_featured, primary=True).grid(row=5, column=0, sticky="w")
        self._hero_art = tk.Canvas(h, width=146, height=145, bd=0, highlightthickness=0,
                                   takefocus=False)
        self._hero_art.grid(row=0, column=1, rowspan=6, padx=(6, 0), sticky="nse")
        self._hero_art.bind("<Configure>", self._paint_art)
        h.bind("<Configure>", self._fit_art_column, add="+")

        actions = self._card(parent, padding=(8, 4))
        actions.grid(row=2, column=1, sticky="nsew", pady=(0, 11))
        self._card_heading(actions.body, "actions", "bolt")
        self._button(actions.body, "manage_campaigns", self._open_inventory, primary=True).grid(row=1,column=0,columnspan=2,sticky="ew",pady=(6,3))
        self._button(actions.body, "activity", open_activity).grid(row=2,column=0,columnspan=2,sticky="ew",pady=3)
        self._button(actions.body, "diagnostics", manager.show_diagnostics).grid(row=3,column=0,columnspan=2,sticky="ew",pady=3)
        self._button(actions.body, "minimize", manager._minimize_for_close).grid(row=4,column=0,columnspan=2,sticky="ew",pady=(3,2))

        listing = self._card(parent, padding=(8, 5))
        listing.grid(row=3, column=0, sticky="nsew", padx=(0,12), pady=(0,9))
        l = listing.body
        self._card_heading(l, "active", "layers")
        self._button(l, "view_all", self._open_inventory).grid(row=0,column=2,sticky="e")
        self._list = ttk.Frame(l, style="Overviewsurface.TFrame")
        self._list.grid(row=1,column=0,columnspan=3,sticky="nsew",pady=(7,0))
        self._list.columnconfigure(0,weight=1)
        self._list.columnconfigure(1,weight=0)
        self._list.columnconfigure(2,weight=0)
        self.empty_list = self._label(self._list, "muted", overview_text("no_active"))
        self.empty_list.grid(row=1,column=0,columnspan=3,sticky="w",pady=8)
        for col, key in enumerate(("game","progress","time")):
            self._label(self._list, "small", overview_text(key)).grid(row=0,column=col,sticky="w",padx=(0,8))
        for i in range(1,4):
            names = ttk.Frame(self._list,style="Overviewsurface.TFrame")
            names.columnconfigure(1,weight=1)
            names.grid(row=i,column=0,sticky="ew",padx=(0,8),pady=(3,5))
            thumb = self._label(names, "small", "", width=3, anchor="center")
            thumb.grid(row=0,column=0,rowspan=2,sticky="w",padx=(0,6))
            self._row_thumbs.append(thumb)
            name = self._label(names, "strong", "", width=1)
            name.grid(row=0,column=1,sticky="ew")
            desc = self._label(names, "small", "", width=1)
            desc.grid(row=1,column=1,sticky="ew",pady=(1,0))
            meter = ttk.Frame(self._list,style="Overviewsurface.TFrame")
            meter.grid(row=i,column=1,sticky="w",padx=(0,8),pady=4)
            bar = ttk.Progressbar(meter,length=62,style="Overview.Horizontal.TProgressbar")
            bar.pack(side="left",padx=(0,6))
            value = self._label(meter, "small", "—", width=5)
            value.pack(side="left")
            time = self._label(self._list,"small","—")
            time.grid(row=i,column=2,sticky="w",pady=4)
            badge = self._label(self._list, "small", "—", padding=(6,3))
            badge.grid(row=i,column=3,sticky="e",padx=(4,0))
            self._rows.append((names,name,desc,meter,bar,value,time,badge))

        account = self._card(parent, padding=(8, 6))
        account.grid(row=3, column=1, sticky="new", pady=(0,9))
        self._card_heading(account.body,"account","account")
        self.account_status = self._label(account.body,"strong","")
        self.account_status.grid(row=1,column=0,columnspan=2,sticky="w",pady=(8,2))
        self.account_detail = self._label(account.body,"muted","")
        self.account_detail.grid(row=2,column=0,columnspan=2,sticky="w",pady=(0,9))
        self._button(account.body,"manage_account",self._open_account).grid(row=3,column=0,columnspan=2,sticky="ew")

        footer = ttk.Frame(parent, style="Overview.TFrame")
        footer.grid(row=4,column=0,columnspan=2,sticky="ew")
        footer.columnconfigure(0,weight=1)
        self.footer = self._label(footer,"small",overview_text("local"),"bg")
        self.footer.grid(row=0,column=0,sticky="w")
        self._label(footer,"small",version,"bg").grid(row=0,column=1,sticky="e")
        parent.bind("<Map>", self._map, add="+")
        parent.bind("<Unmap>", self._unmap, add="+")
        parent.bind("<Destroy>", self._unmap, add="+")
        self._sync()

    def _label(self, parent, role, text, kind="surface", **kwargs):
        return ttk.Label(parent,text=text,style=f"Overview{kind}{role}.TLabel",**kwargs)

    def _card(self,parent,kind="surface",padding=(8,5)):
        card=Card(parent,kind,padding)
        self._cards.append(card)
        return card

    def _icon(self,parent,name,tone):
        icon=Glyph(parent,name)
        self._icons.append((icon,tone))
        return icon

    def _card_heading(self,parent,key,glyph):
        parent.columnconfigure(1,weight=1)
        self._icon(parent,glyph,"violet").grid(row=0,column=0,sticky="w",padx=(0,8))
        self._label(parent,"heading",overview_text(key)).grid(row=0,column=1,sticky="w")

    def _button(self,parent,key,command,primary=False):
        button=ttk.Button(parent,text=overview_text(key),command=command,
                          style="OverviewPrimary.TButton" if primary else "Overview.TButton")
        self._actions[key]=button
        return button

    def _open_inventory(self):
        self.manager.open_campaigns()

    def _open_featured(self):
        if self._hero_campaign is not None:
            self.manager.open_campaign_details(self._hero_campaign)

    def _open_account(self):
        self.manager.open_account()

    def _map(self,event):
        if event.widget is self.parent and self._timer is None:
            self._tick()

    def _unmap(self,event):
        if event.widget is self.parent and self._timer is not None:
            self.parent.after_cancel(self._timer)
            self._timer=None

    def _tick(self):
        self._timer=None
        if self.parent.winfo_viewable():
            self._sync()
            self._timer=self.parent.after(1000,self._tick)

    @staticmethod
    def _set(widget,text):
        if widget.cget("text") != text:
            widget.configure(text=text)

    def _sync(self):
        connected = self.manager.login._account_connected
        inventory = tuple(getattr(self.manager._twitch,"inventory",()) or ())
        active = tuple(c for c in inventory if getattr(c,"active",False) and not getattr(c,"finished",False))
        reward = self.manager.progress._drop
        self._hero_campaign = reward.campaign if reward is not None else (active[0] if active else None)
        hero = self._hero_campaign
        # Campaign display and counts are derived from loaded state, never sample defaults.
        # Progress and remaining time refer to the same object.
        current = reward if reward is not None else hero
        source = self.manager.inventory_art
        self._hero_source = source(hero) if hero is not None else None
        self._row_sources = [(c.game.name,source(c)) for c in active[:3]]
        self._set(self._values["session"],time_label(monotonic()-self._start))
        ready = sum(bool(getattr(d,"can_claim",False)) for c in inventory for d in getattr(c,"drops",())) if inventory else None
        records = getattr(self.manager.history._store,"records",())
        records = records if isinstance(records,(list,tuple)) else ()
        rows = tuple((c.game.name,c.name,progress_value(c),remaining_text(c),bool(c.eligible)) for c in active[:3])
        snap = (connected,len(inventory),len(active),ready,len(records),getattr(hero,"game",None),
                getattr(hero,"name",None),progress_value(current),remaining_text(current),rows,
                reward is not None, self._hero_source,
                tuple((id(c),str(art) if art is not None else None)
                      for c,(_,art) in zip(active,self._row_sources)))
        if snap == self._snapshot:
            return
        self._snapshot = snap
        self._paint_art()
        self._paint_thumbnails()
        self._set(self.hero_label, overview_text("tracking" if reward is not None else
                                                "suggested" if hero is not None else "featured"))
        self._set(self.footer, overview_text("campaign_count").format(count=len(inventory))
                  if inventory else overview_text("local"))
        self._set(self._values["active"],str(len(active)) if inventory else "—")
        self._set(self._values["available"],str(ready) if ready is not None else "—")
        self._set(self._values["collected"],str(len(records)))
        self._set(self.account_status,overview_text("connected" if connected else "disconnected"))
        self.account_status.configure(style=f"Overviewsurface{'good' if connected else 'strong'}.TLabel")
        self._set(self.account_detail,overview_text("account_status" if connected else "account_empty"))
        self._set(self.session_status,"●  "+overview_text("connected" if connected else "disconnected"))
        self.session_status.configure(style="Overviewpillgood.TLabel" if connected else "Overviewsurfacesmall.TLabel")
        self._set(self.hero_game,hero.game.name if hero is not None else overview_text("no_campaign"))
        self._set(self.hero_desc,hero.name if hero is not None else overview_text("waiting"))
        progress = progress_value(current)
        self.hero_progress.configure(value=0 if progress is None else progress*100)
        self._set(self.hero_percent,"—" if progress is None else f"{progress:.0%}")
        remaining=remaining_text(current)
        self._set(self.hero_time,overview_text("remaining").format(time=remaining) if remaining!="—" else "—")
        self._actions["view_campaign"].state(["!disabled" if hero is not None else "disabled"])
        if active:
            self.empty_list.grid_remove()
        else:
            self.empty_list.grid()
        for i,(names,name,desc,meter,bar,value,time,badge) in enumerate(self._rows):
            if i >= len(rows):
                for widget in (names,meter,time,badge):
                    widget.grid_remove()
                continue
            for widget in (names,meter,time,badge):
                widget.grid()
            game,campaign,progress,remaining,eligible = rows[i]
            self._set(name,game)
            self._set(desc,campaign)
            self._set(value,"—" if progress is None else f"{progress:.0%}")
            bar.configure(value=0 if progress is None else progress*100)
            self._set(time,remaining)
            self._set(badge,overview_text("linked" if eligible else "unlinked"))
            badge.configure(style="Overviewpillbadge.TLabel" if eligible else "Overviewsurfacesmall.TLabel")

    def _fit_art_column(self,event):
        width=max(118,min(238,round(event.width*.36)))
        if int(self._hero_art.cget("width")) != width:
            self._hero_art.configure(width=width)

    @staticmethod
    def _put_thumb(widget,image,text):
        widget.configure(image=image if image is not None else "",text="" if image is not None else text)
        widget.art_image=image

    def _paint_thumbnails(self):
        p=self.palette
        icon=self._tiles.get(self._hero_source,"thumb",(40,40),p["hero"],p["border"])
        self._put_thumb(self.hero_thumb,icon,"")
        if icon is None:
            self.hero_thumb.grid_remove()
        else:
            self.hero_thumb.grid()
        for i,widget in enumerate(self._row_thumbs):
            if i<len(self._row_sources):
                game,art=self._row_sources[i]
                icon=self._tiles.get(art,"thumb",(27,27),p["surface"],p["border"])
                self._put_thumb(widget,icon,game[:1].upper())
            else:
                self._put_thumb(widget,None,"")

    def _paint_art(self,_event=None):
        c=self._hero_art
        p=self.palette
        w,h=c.winfo_width(), c.winfo_height()
        if w<2 or h<2:
            return
        art=self._hero_source
        key=(str(art) if art is not None else None,w,h,p["hero"])
        if key==self._paint_key:
            return
        self._paint_key=key
        c.configure(background=p["hero"])
        c.delete("all")
        self._hero_photo=self._tiles.get(art,"banner",(w,h),p["hero"])
        if self._hero_photo is not None:
            c.create_image(0,0,anchor="nw",image=self._hero_photo)
            return
        c.create_oval(16,7,137,128,outline=p["border"],width=2)
        c.create_oval(31,22,122,113,outline=p["track"],width=1)
        c.create_oval(49,39,105,95,fill=p["surface"],outline=p["track"],width=2)
        c.create_polygon(77,40,99,66,77,94,55,66,fill=p["violet"],outline=p["text"],width=1)
        c.create_polygon(77,40,77,70,55,66,fill=p["hero"],outline=p["text"])
        c.create_polygon(77,70,99,66,77,94,fill=p["border"],outline=p["text"])
        for x,y,r,k in ((37,26,3,"blue"),(113,108,4,"violet"),(122,31,2,"gold"),(30,105,2,"mint")):
            c.create_oval(x-r,y-r,x+r,y+r,fill=p[k],outline="")
        c.move("all",round(w/2-77),round(h/2-67))

    def apply_theme(self,dark):
        self.palette=p=DARK if dark else LIGHT
        s=self.manager._style
        for group in ("bg","surface","hero","pill"):
            s.configure(f"Overview{group}.TFrame",background=p[group])
        s.configure("Overview.TFrame",background=p["bg"])
        roles={"title":(25,"bold","text"),"hero_title":(19,"bold","text"),
               "heading":(12,"bold","text"),"number":(19,"bold","text"),
               "strong":(10,"bold","text"),"muted":(10,"normal","muted"),
               "small":(9,"normal","muted"),"overline":(8,"bold","violet"),
               "good":(10,"bold","mint"),"badge":(8,"bold","mint")}
        for role,(size,weight,color) in roles.items():
            if role not in self._fonts:
                self._fonts[role]=font.nametofont("TkDefaultFont").copy()
                self._fonts[role].configure(size=size,weight=weight)
            for group in ("bg","surface","hero","pill"):
                s.configure(f"Overview{group}{role}.TLabel",
                            background=p[group],foreground=p[color],font=self._fonts[role])
        # Native Windows visual styles ignore background colors on some elements.
        # Borrow just the colored surfaces from clam; leave other tabs native.
        elements = (
            ("Overview.Button.border", "Button.border"),
            ("Overview.Horizontal.Progressbar.trough", "Horizontal.Progressbar.trough"),
            ("Overview.Horizontal.Progressbar.pbar", "Horizontal.Progressbar.pbar"),
        )
        for target, source in elements:
            if target not in s.element_names():
                s.element_create(target, "from", "clam", source)
        s.layout("OverviewPrimary.TButton", [
            ("Overview.Button.border", {"sticky": "nswe", "children": [
                ("Button.focus", {"sticky": "nswe", "children": [
                    ("Button.padding", {"sticky": "nswe", "children": [
                        ("Button.label", {"sticky": "nswe"}),
                    ]}),
                ]}),
            ]}),
        ])
        s.layout("Overview.Horizontal.TProgressbar", [
            ("Overview.Horizontal.Progressbar.trough", {"sticky": "nswe", "children": [
                ("Overview.Horizontal.Progressbar.pbar", {"side": "left", "sticky": "ns"}),
            ]}),
        ])
        s.configure("Overview.Horizontal.TProgressbar",background=p["violet"],
                    troughcolor=p["track"],bordercolor=p["track"],thickness=9,
                    lightcolor=p["violet"],darkcolor=p["violet"])
        s.configure("Overview.TButton",background=p["surface"],foreground=p["text"],
                    bordercolor=p["border"],lightcolor=p["border"],darkcolor=p["border"],
                    padding=(9,5),focuscolor=p["violet"])
        s.configure("OverviewPrimary.TButton",background=NIGHT["purple"] if dark else DAY["purple"],foreground="#ffffff",
                    bordercolor="#946dd1",lightcolor="#946dd1",darkcolor="#946dd1",
                    padding=(9,5),focuscolor="#ffffff")
        s.map("Overview.TButton",background=[("active",p["hero"])],
              foreground=[("disabled",p["muted"]),("!disabled",p["text"])])
        s.map("OverviewPrimary.TButton",background=[("disabled",p["surface"]),("active","#744bb2")],
              foreground=[("disabled",p["muted"]),("!disabled","#ffffff")])
        for card in self._cards:
            card.palette=p
            card.paint()
        for icon,tone in self._icons:
            icon.paint(p["surface"],p[tone])
        self._paint_art()
        self._paint_thumbnails()
