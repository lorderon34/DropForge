"""Native campaign and rewards views of DropForge's already-loaded inventory.

Presentation and local settings only: no authentication, requests, viewer
state, claiming or playback. Missing or invalid model values stay unavailable.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import partial
from math import ceil, isfinite
import tkinter as tk
from tkinter import ttk
from unicodedata import normalize

from PIL.Image import Resampling
from PIL.ImageTk import PhotoImage

from translate import _


EM = "—"
ALL, ACTIVE, UPCOMING, CLOSED, UNKNOWN = "all", "active", "upcoming", "closed", "unknown"
AVAILABLE, PENDING, LOCKED, CLAIMED = "available", "pending", "locked", "claimed"
CAMPAIGN_TABS = (ALL, ACTIVE, UPCOMING, CLOSED)
REWARD_TABS = (ALL, AVAILABLE, PENDING, LOCKED, CLAIMED)
PAGE_SIZE = 18
IMAGE_LIMIT = 96
SORTS = ("priority", "ends", "progress", "name")


def _l(pt, en):
    return pt if _.current == "Português" else en


def _label(key):
    return {
        ALL: _l("Todas", "All"),
        ACTIVE: _l("Ativas", "Active"),
        UPCOMING: _l("Programadas", "Upcoming"),
        CLOSED: _l("Concluídas", "Finished"),
        UNKNOWN: _l("Indisponível", "Unavailable"),
        AVAILABLE: _l("Disponível", "Available"),
        PENDING: _l("Pendente", "Pending"),
        LOCKED: _l("Bloqueado", "Locked"),
        CLAIMED: _l("Resgatado", "Claimed"),
    }[key]


def _safe(obj, name, default=None):
    try:
        return getattr(obj, name, default)
    except (AttributeError, KeyError, TypeError, ValueError, ArithmeticError):
        return default


def _str(obj, default=EM):
    return obj.strip() if isinstance(obj, str) and obj.strip() else default


def _list(obj):
    try:
        return tuple(obj)
    except TypeError:
        return ()


def _num(value, lo=0.0, hi=None):
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return None
    try:
        good = isfinite(value) and value >= lo and (hi is None or value <= hi)
    except OverflowError:
        good = False
    return value if good else None


def _search(value):
    return "".join(c for c in normalize("NFKD", value.casefold()) if not "\u0300" <= c <= "\u036f")


def _matches(query, *values):
    searchable = _search(" ".join(values))
    return all(token in searchable for token in _search(query).split())


def _short(value, maximum):
    return value if len(value) <= maximum else value[:maximum - 1].rstrip() + "…"


def _percent(value):
    return EM if value is None else f"{value:.0%}"


def _duration(value):
    if value is None:
        return EM
    hours, minutes = divmod(int(value), 60)
    return f"{hours:02}:{minutes:02}:00"


def _stamp(value):
    if not isinstance(value, datetime) or value.tzinfo is None:
        return EM
    return value.astimezone().strftime("%d/%m/%Y  %H:%M")


def _window(value):
    return value if isinstance(value, datetime) and value.tzinfo is not None else None


@dataclass(frozen=True)
class Reward:
    key: str
    game: str
    campaign: str
    name: str
    progress: float | None
    state: str
    art: str | None
    native_art: object = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class CampaignRow:
    key: str
    name: str
    game: str
    progress: float | None
    minutes: float | None
    state: str
    status: str
    start: datetime | None
    end: datetime | None
    art: str | None
    priority: int | None
    excluded: bool
    eligible: bool | None
    channels: tuple[str, ...] | None
    rewards: tuple[Reward, ...]
    source: object = field(compare=False, repr=False)
    native_art: object = field(default=None, compare=False, repr=False)


def _reward_row(drop, game, name, key, *, eligible, status, native_art=None):
    art = None
    labels = []
    for benefit in _list(_safe(drop, "benefits", ())):
        label = _str(_safe(benefit, "name"), "")
        if label:
            labels.append(label)
        if art is None:
            art = _str(_safe(benefit, "image_url"), "") or None
    label = ", ".join(labels) or _str(_safe(drop, "name"), _l("Recompensa", "Reward"))
    claimed, ready = _safe(drop, "is_claimed"), _safe(drop, "can_claim")
    prereqs = _safe(drop, "preconditions_met")
    if claimed is True:
        state = CLAIMED
    elif ready is True:
        state = AVAILABLE
    elif prereqs is False or eligible is False or status == "expired":
        state = LOCKED
    elif claimed is False and ready is False:
        state = PENDING
    else:
        state = UNKNOWN
    return Reward(key, game, name, label, _num(_safe(drop, "progress"), hi=1.0), state, art, native_art)


def _cached_native_art(manager, campaign, drop=None):
    get = _safe(manager, "inventory_art")
    if not callable(get):
        return None
    try:
        return get(campaign, drop)
    except (AttributeError, KeyError, TypeError, ValueError, tk.TclError):
        return None


def _snapshot(manager):
    session = _safe(manager, "_twitch")
    settings = _safe(session, "settings")
    priority = {}
    for ix, name in enumerate(_list(_safe(settings, "priority", ())), start=1):
        if isinstance(name, str) and name not in priority:
            priority[name] = ix
    excluded = {name for name in _list(_safe(settings, "exclude", ())) if isinstance(name, str)}
    rows = []
    for ix, campaign in enumerate(_list(_safe(session, "inventory", ()))):
        name = _str(_safe(campaign, "name"), _l("Campanha", "Campaign"))
        game = _str(_safe(_safe(campaign, "game"), "name"), _l("Jogo indisponível", "Game unavailable"))
        key = _str(_safe(campaign, "id"), f"campaign:{id(campaign)}:{ix}")
        eligible = _safe(campaign, "eligible")
        if _safe(campaign, "finished") is True:
            state, status = CLOSED, "completed"
        elif _safe(campaign, "expired") is True:
            state, status = CLOSED, "expired"
        elif _safe(campaign, "upcoming") is True:
            state, status = UPCOMING, UPCOMING
        elif _safe(campaign, "active") is True:
            state, status = ACTIVE, ACTIVE
        else:
            state, status = UNKNOWN, UNKNOWN
        raw_channels = _safe(campaign, "allowed_channels")
        channels = None if raw_channels is None else tuple(
            cname for ch in _list(raw_channels) if (cname := _str(_safe(ch, "name"), ""))
        )
        rewards = tuple(
            _reward_row(drop, game, name, f"{key}:{_safe(drop, 'id', j)}:{j}",
                        eligible=eligible, status=status,
                        native_art=_cached_native_art(manager, campaign, drop))
            for j, drop in enumerate(_list(_safe(campaign, "drops", ())))
        )
        rows.append(CampaignRow(
            key, name, game, _num(_safe(campaign, "progress"), hi=1.0),
            _num(_safe(campaign, "remaining_minutes")), state, status,
            _window(_safe(campaign, "starts_at")), _window(_safe(campaign, "ends_at")),
            _str(_safe(campaign, "image_url"), "") or None, priority.get(game), game in excluded,
            eligible if isinstance(eligible, bool) else None, channels, rewards, campaign, _cached_native_art(manager, campaign),
        ))
    return tuple(rows)


def _status(row):
    if row.status == "expired":
        return _l("Encerrada", "Expired")
    if row.status == "completed":
        return _l("Concluída", "Completed")
    if row.state == ACTIVE:
        return _l("Em andamento", "Active")
    if row.state == UPCOMING:
        return _l("Programada", "Upcoming")
    return _label(UNKNOWN)


def _reward_style(key):
    return {
        CLAIMED: "SuiteGood.TLabel", AVAILABLE: "SuiteGood.TLabel",
        PENDING: "SuiteWarn.TLabel", LOCKED: "SuiteMuted.TLabel",
        UNKNOWN: "SuiteMuted.TLabel",
    }[key]


def _priority(row):
    if row.excluded:
        return _l("Excluído", "Excluded")
    if row.priority is not None:
        return _l(f"Prioridade {row.priority}", f"Priority {row.priority}")
    return _l("Normal", "Normal")


class _Artwork:
    """Bounded cache of Tk previews based only on already-decoded provider art."""

    def __init__(self, root, manager):
        self.root = root
        self.manager = manager
        self.photos = OrderedDict()

    def get(self, url, dimensions, fallback=None):
        return self._get_raster(url, dimensions) or self._get_native(fallback, dimensions)

    def _get_raster(self, url, dimensions):
        if not url:
            return None
        cache = _safe(self.manager, "_cache")
        index, memory = _safe(cache, "_hashes"), _safe(cache, "_images")
        if not isinstance(index, dict) or not isinstance(memory, dict):
            return None
        record = index.get(url)
        if not isinstance(record, dict):
            return None
        identity = record.get("hash")
        raster = memory.get(identity)
        if raster is None:
            return None
        key = identity, dimensions
        try:
            image = self.photos.pop(key, None)
            if image is None:
                thumbnail = raster.copy()
                thumbnail.thumbnail(dimensions, Resampling.LANCZOS)
                image = PhotoImage(thumbnail, master=self.root)
            self.photos[key] = image
            if len(self.photos) > IMAGE_LIMIT:
                self.photos.popitem(last=False)
            return image
        except (AttributeError, OSError, ValueError, TypeError, tk.TclError):
            return None

    def _get_native(self, photo, dimensions):
        if photo is None:
            return None
        try:
            reduction = max(1, ceil(photo.width() / dimensions[0]), ceil(photo.height() / dimensions[1]))
            # Keep the source identity, not just the potentially recycled Tcl name.
            key = "tk", photo, dimensions
            cached = self.photos.pop(key, None)
            if cached is None:
                if reduction <= 1:
                    cached = photo
                else:
                    cached = tk.PhotoImage(master=self.root)
                    cached.tk.call(str(cached), "copy", str(photo), "-subsample", reduction, reduction)
            self.photos[key] = cached
            if len(self.photos) > IMAGE_LIMIT:
                self.photos.popitem(last=False)
            return cached
        except (AttributeError, OSError, ValueError, TypeError, tk.TclError):
            return None


def _cover(parent, art, url, name, dims, fallback=None):
    photo = art.get(url, dims, fallback)
    label = ttk.Label(parent, style="SuiteCardTitle.TLabel", anchor="center",
                      text="" if photo else (name[:2].upper() or "DF"),
                      width=4 if not photo else 0)
    if photo:
        label.configure(image=photo)
        label._photo = photo
    return label


def _txt(parent, text, style="SuiteCardText.TLabel", **kw):
    return ttk.Label(parent, text=text, style=style, **kw)


def _bar(parent, value, *, length=64):
    panel = ttk.Frame(parent, style="SuiteCard.TFrame")
    if value is not None:
        bar = ttk.Progressbar(panel, maximum=100, value=value * 100, length=length,
                              style="Suite.Horizontal.TProgressbar")
        bar.pack(side="left", padx=(0, 7))
    _txt(panel, _percent(value), width=5, anchor="e").pack(side="left")
    return panel


class _Scroll(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, style="Suite.TFrame")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, highlightthickness=0, bd=0, width=1, height=1)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=self._scroll_pos)
        self.body = ttk.Frame(self.canvas, style="Suite.TFrame")
        self.window = self.canvas.create_window(0, 0, anchor="nw", window=self.body)
        self.canvas.bind("<Configure>", self._resize, add="+")
        self.body.bind("<Configure>", self._resize, add="+")
        self.canvas.bind("<<ThemeChanged>>", self._theme, add="+")
        self._theme()
        self.bind_wheel(self.canvas)

    def _scroll_pos(self, first, last):
        self.scrollbar.set(first, last)
        if float(first) <= 0.0 and float(last) >= 1.0:
            self.scrollbar.grid_remove()
        else:
            self.scrollbar.grid()

    def _theme(self, _event=None):
        bg = ttk.Style(self).lookup("Suite.TFrame", "background")
        if bg:
            self.canvas.configure(background=bg)

    def _resize(self, _event=None):
        width = max(1, self.canvas.winfo_width())
        if int(float(self.canvas.itemcget(self.window, "width"))) != width:
            self.canvas.itemconfigure(self.window, width=width)
        self.canvas.configure(scrollregion=self.canvas.bbox("all") or (0, 0, width, 1))

    def bind_wheel(self, widget):
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            widget.bind(event, self._wheel, add="+")
        for child in widget.winfo_children():
            self.bind_wheel(child)

    def _wheel(self, event):
        if event.num in (4, 5):
            movement = -1 if event.num == 4 else 1
        elif event.delta:
            movement = -int(event.delta / 120) or (-1 if event.delta > 0 else 1)
        else:
            return None
        self.canvas.yview_scroll(movement, "units")
        return "break"

    def clear(self, *, reset=False):
        for child in self.body.winfo_children():
            child.destroy()
        if reset:
            self.canvas.yview_moveto(0.0)


class _View:
    def __init__(self, manager, parent, tabs):
        self.manager = manager
        self.parent = parent
        self.frame = ttk.Frame(parent, style="Suite.TFrame")
        self.frame.pack(fill="both", expand=True)
        self.frame.columnconfigure(0, weight=1)
        self.frame.rowconfigure(2, weight=1)
        self.tks = parent.winfo_toplevel()
        self.art = _Artwork(self.tks, manager)
        self._tabs = tabs
        self._tab = ALL
        self._mode = "list"
        self._page = 0
        self._sig = None
        self._timer = None
        self._queued = None
        self._visible = ()
        self._raw_query = tk.StringVar(self.frame)
        self._raw_query.trace_add("write", self._queue_refresh)
        self._nav = {}
        self._scroll = _Scroll(self.frame)
        self._scroll.grid(row=2, column=0, sticky="nsew", pady=(3, 0))
        self._pager = ttk.Frame(self.frame, style="Suite.TFrame")
        self._pager.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self._pager.columnconfigure(0, weight=1)
        self._count = _txt(self._pager, "", "SuiteSub.TLabel")
        self._count.grid(row=0, column=0, sticky="w")
        self._prev = ttk.Button(self._pager, text=_l("Anterior", "Previous"), style="Suite.TButton",
                                command=partial(self._move, -1))
        self._next = ttk.Button(self._pager, text=_l("Próxima", "Next"), style="Suite.TButton",
                                command=partial(self._move, 1))
        self._prev.grid(row=0, column=1, padx=(0, 6))
        self._next.grid(row=0, column=2)
        self.frame.bind("<Map>", self._mapped, add="+")
        self.frame.bind("<Unmap>", self._unmapped, add="+")
        self.frame.bind("<Destroy>", self._unmapped, add="+")

    def _mapped(self, event):
        if event.widget is self.frame:
            self.refresh()
            self._schedule()

    def _schedule(self):
        if self._timer is None:
            self._timer = self.frame.after(1500, self._tick)

    def _tick(self):
        self._timer = None
        if self.frame.winfo_viewable():
            self.refresh()
            self._schedule()

    def _unmapped(self, event):
        if event.widget is self.frame:
            for job in ("_timer", "_queued"):
                value = getattr(self, job)
                if value is not None:
                    self.frame.after_cancel(value)
                    setattr(self, job, None)

    def _queue_refresh(self, *_args):
        self._page = 0
        if self._queued is None:
            self._queued = self.frame.after_idle(self._on_query)

    def _on_query(self):
        self._queued = None
        self._scroll.canvas.yview_moveto(0.0)
        self.refresh()

    def _move(self, offset):
        self._page += offset
        self._scroll.canvas.yview_moveto(0.0)
        self.refresh()

    def _set_filter(self, selection):
        if selection in self._tabs:
            self._tab = selection
            self._page = 0
            self._scroll.canvas.yview_moveto(0.0)
            self.refresh()

    def _head(self, title, description, *, legacy=False):
        head = ttk.Frame(self.frame, style="Suite.TFrame")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        head.columnconfigure(0, weight=1)
        _txt(head, title, "SuiteTitle.TLabel").grid(row=0, column=0, sticky="w")
        _txt(head, description, "SuiteSub.TLabel").grid(row=1, column=0, sticky="w", pady=(3, 0))
        if legacy and callable(_safe(self.manager, "open_legacy_inventory")):
            ttk.Button(head, text=_l("Ferramentas do inventário", "Inventory tools"),
                       command=self.manager.open_legacy_inventory, style="Suite.TButton").grid(
                           row=0, column=1, rowspan=2, sticky="e", padx=(10, 0))
        self._header = head

    def _tools(self, prompt):
        tools = ttk.Frame(self.frame, style="Suite.TFrame")
        tools.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        tools.columnconfigure(0, weight=1)
        nav = ttk.Frame(tools, style="Suite.TFrame")
        nav.grid(row=0, column=0, sticky="w")
        for col, key in enumerate(self._tabs):
            self._nav[key] = ttk.Button(nav, text=_label(key), command=partial(self._set_filter, key),
                                        style="SuiteFilter.TButton")
            self._nav[key].grid(row=0, column=col, padx=(0, 4), sticky="w")
        fields = ttk.Frame(tools, style="Suite.TFrame")
        fields.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        fields.columnconfigure(1, weight=1)
        _txt(fields, prompt, "SuiteSub.TLabel").grid(row=0, column=0, padx=(0, 8), sticky="w")
        self._search = ttk.Entry(fields, textvariable=self._raw_query, width=22)
        self._search.grid(row=0, column=1, sticky="ew")
        self._search.bind("<Escape>", lambda _event: self._raw_query.set("") or "break")
        self._tools_frame = tools
        self._fields = fields

    def focus_search(self):
        self._search.focus_set()
        self._search.selection_range(0, "end")

    def _nav_state(self, counts, labels=None):
        labels = labels or {}
        for key, btn in self._nav.items():
            btn.configure(text=f"{labels.get(key, _label(key))} ({counts.get(key, 0)})",
                          style="SuiteFilterActive.TButton" if self._tab == key else "SuiteFilter.TButton")

    def _window(self, items):
        pages = max(1, ceil(len(items) / PAGE_SIZE))
        self._page = min(max(self._page, 0), pages - 1)
        start = self._page * PAGE_SIZE
        self._prev.state(["!disabled" if self._page else "disabled"])
        self._next.state(["!disabled" if self._page + 1 < pages else "disabled"])
        n = len(items)
        self._count.configure(text=(
            _l(f"{n} resultados · Página {self._page + 1}/{pages}", f"{n} results · Page {self._page + 1}/{pages}")
            if n else _l("Nenhum resultado", "No results")
        ))
        return items[start:start + PAGE_SIZE]

    def _empty(self, title, detail):
        card = ttk.Frame(self._scroll.body, style="SuiteCard.TFrame", padding=(16, 14))
        card.pack(fill="x", pady=(2, 0))
        _txt(card, title, "SuiteCardTitle.TLabel").pack(anchor="w")
        _txt(card, detail).pack(anchor="w", pady=(5, 1))
        self._scroll.bind_wheel(card)


class CampaignsView(_View):
    """Searchable read-only campaign list and details; can save local priorities."""

    def __init__(self, manager, parent):
        super().__init__(manager, parent, CAMPAIGN_TABS)
        self._selected = None
        self._selected_obj = None
        self._details_key = "rewards"
        self._sort = "priority"
        self._head(_l("Campanhas", "Campaigns"),
                   _l("Acompanhe as campanhas carregadas no DropForge.",
                      "Follow campaigns loaded into DropForge."), legacy=True)
        self._tools(_l("Pesquisar campanha", "Search campaigns"))
        _txt(self._fields, _l("Ordenar", "Sort"), "SuiteSub.TLabel").grid(row=0, column=2, padx=(12, 7))
        self._sort_control = ttk.Combobox(self._fields, width=18, state="readonly",
                                          values=(_l("Por prioridade", "By priority"),
                                                  _l("Término primeiro", "Ending first"),
                                                  _l("Maior progresso", "Highest progress"),
                                                  _l("Jogo (A–Z)", "Game (A–Z)")))
        self._sort_control.current(0)
        self._sort_control.grid(row=0, column=3, sticky="e")
        self._sort_control.bind("<<ComboboxSelected>>", self._sort_changed)
        self._detail_title = ttk.Frame(self.frame, style="Suite.TFrame")
        self._detail_title.columnconfigure(1, weight=1)
        ttk.Button(self._detail_title, text=_l("← Campanhas", "← Campaigns"),
                   style="Suite.TButton", command=self._back).grid(row=0, column=0, sticky="w", padx=(0, 12))
        self._detail_name = _txt(self._detail_title, "", "SuiteTitle.TLabel", width=1)
        self._detail_name.grid(row=0, column=1, sticky="ew")
        self._detail_title.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        self._detail_title.grid_remove()
        self._detail_nav = ttk.Frame(self.frame, style="Suite.TFrame")
        self._detail_buttons = {}
        for col, (key, pt, en) in enumerate((
            ("rewards", "Recompensas", "Rewards"), ("channels", "Canais", "Channels"), ("details", "Detalhes", "Details")
        )):
            btn = ttk.Button(self._detail_nav, text=_l(pt, en), style="SuiteFilter.TButton",
                             command=partial(self._detail_tab, key))
            btn.grid(row=0, column=col, padx=(0, 4))
            self._detail_buttons[key] = btn
        self._detail_nav.grid(row=1, column=0, sticky="ew", pady=(0, 7))
        self._detail_nav.grid_remove()
        self._feedback = _txt(self._detail_nav, "", "SuiteMuted.TLabel")
        self._feedback.grid(row=0, column=3, sticky="w", padx=(10, 0))
        self.refresh()

    def _sort_changed(self, _event=None):
        index = self._sort_control.current()
        if 0 <= index < len(SORTS):
            self._sort = SORTS[index]
            self._page = 0
            self.refresh()

    def focus_search(self):
        if self._selected is not None:
            self._back()
        super().focus_search()

    def _toggle_priority(self, row):
        panel = _safe(self.manager, "settings")
        method = _safe(panel, "remove_priority_game" if row.priority is not None else "add_priority_game")
        if row.excluded or not callable(method):
            return
        try:
            result = method(row.game)
        except (OSError, ValueError):
            self._feedback.configure(text=_l("Não foi possível salvar.", "Could not save."))
            return
        if result is False:
            self._feedback.configure(text=_l("Nenhuma mudança foi salva.", "No changes were saved."))
        else:
            self._feedback.configure(text=_l("Prioridades locais atualizadas.", "Local priorities updated."))
        self._sig = None
        self.refresh()

    def _priority_available(self, row):
        panel = _safe(self.manager, "settings")
        return not row.excluded and callable(
            _safe(panel, "remove_priority_game" if row.priority is not None else "add_priority_game")
        )

    def _menu(self, row, widget):
        menu = getattr(widget, "_actions", None)
        if menu is None:
            theme = ttk.Style(widget)
            colors = {
                "background": theme.lookup("SuiteCard.TFrame", "background"),
                "foreground": theme.lookup("SuiteCardText.TLabel", "foreground"),
                "activebackground": theme.lookup("SuiteFilterActive.TButton", "background"),
                "activeforeground": theme.lookup("SuiteFilterActive.TButton", "foreground"),
            }
            menu = tk.Menu(widget, tearoff=False, **{key: value for key, value in colors.items() if value})
            menu.add_command(label=_l("Ver detalhes", "View details"), command=partial(self.show_details, row.source))
            menu.add_command(
                label=(_l("Remover prioridade", "Remove priority") if row.priority is not None else
                       _l("Priorizar jogo", "Prioritize game")),
                state="normal" if self._priority_available(row) else "disabled",
                command=partial(self._toggle_priority, row),
            )
            widget._actions = menu
        try:
            menu.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())
        finally:
            menu.grab_release()

    def show_details(self, campaign):
        if campaign is None:
            self._back()
            return
        self._selected_obj = campaign
        self._selected = _str(_safe(campaign, "id"), "")
        self._details_key = "rewards"
        self._feedback.configure(text="")
        self._header.grid_remove()
        self._tools_frame.grid_remove()
        self._pager.grid_remove()
        self._detail_title.grid()
        self._detail_nav.grid()
        self._scroll.canvas.yview_moveto(0.0)
        self.refresh()

    def _back(self):
        self._selected_obj = None
        self._selected = None
        self._detail_title.grid_remove()
        self._detail_nav.grid_remove()
        self._header.grid()
        self._tools_frame.grid()
        self._pager.grid()
        self._scroll.canvas.yview_moveto(0.0)
        self.refresh()

    def _detail_tab(self, key):
        self._details_key = key
        self._scroll.canvas.yview_moveto(0.0)
        self.refresh()

    def _by(self, row):
        end = row.end or datetime.max.replace(tzinfo=timezone.utc)
        name = (row.game.casefold(), row.name.casefold(), row.key)
        if self._sort == "ends":
            return (end, name)
        if self._sort == "progress":
            return (-(row.progress if row.progress is not None else -1), name)
        if self._sort == "name":
            return name
        return row.excluded, row.priority is None, row.priority or 0, end, name

    def refresh(self):
        rows = _snapshot(self.manager)
        if self._selected is not None:
            row = next((r for r in rows if r.source is self._selected_obj or
                        (self._selected and r.key == self._selected)), None)
            thumbs = tuple(self.art.get(reward.art, (42, 42), reward.native_art)
                           for reward in row.rewards) if row and self._details_key == "rewards" else ()
            sig = ("detail", self._selected, self._details_key, row,
                   self.art.get(row.art, (105, 120), row.native_art) if row else None, thumbs)
            if sig != self._sig:
                self._sig = sig
                self._render_details(row)
            return
        matching = [r for r in rows if _matches(self._raw_query.get(), r.name, r.game,
                                                *(drop.name for drop in r.rewards))]
        counts = {ALL: len(matching)}
        for item in matching:
            counts[item.state] = counts.get(item.state, 0) + 1
        self._nav_state(counts)
        visible = self._window(sorted(
            (r for r in matching if self._tab in (ALL, r.state)), key=self._by
        ))
        self._visible = tuple(visible)
        sig = ("list", self._tab, self._raw_query.get(), self._page, self._visible, bool(rows),
               tuple(self.art.get(row.art, (35, 39), row.native_art) for row in visible))
        if sig == self._sig:
            return
        self._sig = sig
        self._scroll.clear()
        if not visible:
            self._empty(
                _l("Nada neste filtro", "Nothing in this filter") if rows else
                _l("Inventário ainda indisponível", "Inventory not yet available"),
                _l("Altere a busca ou o filtro.", "Change the search or filter.") if rows else
                _l("As campanhas aparecem depois que o inventário é carregado.",
                   "Campaigns appear once the inventory loads."),
            )
            return
        titles = ttk.Frame(self._scroll.body, style="Suite.TFrame", padding=(12, 2, 8, 4))
        titles.pack(fill="x", pady=(2, 3))
        titles.columnconfigure(0, weight=1)
        for col, (pt, en, width) in enumerate((
            ("Jogo / campanha", "Game / campaign", 1),
            ("Progresso", "Progress", 14),
            ("Tempo restante", "Time remaining", 15),
            ("Situação", "Status", 16),
            ("Ações", "Actions", 15),
        )):
            _txt(titles, _l(pt, en), "SuiteSub.TLabel", width=width).grid(row=0, column=col, sticky="ew")
        self._scroll.bind_wheel(titles)
        for row in visible:
            self._row(row)
        self._scroll._resize()

    def _row(self, row):
        card = ttk.Frame(self._scroll.body, style="SuiteCard.TFrame", padding=(11, 7))
        card.pack(fill="x", pady=(0, 6))
        card.columnconfigure(1, weight=1)
        _cover(card, self.art, row.art, row.game, (35, 39), row.native_art).grid(row=0, column=0, rowspan=2, padx=(0, 10))
        _txt(card, _short(row.game, 38), "SuiteCardTitle.TLabel", width=1).grid(row=0, column=1, sticky="ew")
        _txt(card, _short(row.name, 52), width=1).grid(row=1, column=1, sticky="ew")
        _bar(card, row.progress).grid(row=0, column=2, rowspan=2, padx=(9, 8))
        _txt(card, _duration(row.minutes), width=10, anchor="center").grid(row=0, column=3, rowspan=2)
        state_style = ("SuiteGood.TLabel" if row.status in (ACTIVE, "completed") else
                       "SuiteWarn.TLabel" if row.status == UPCOMING else "SuiteMuted.TLabel")
        _txt(card, _status(row), state_style, width=15, anchor="w").grid(row=0, column=4, sticky="w", padx=(5, 0))
        _txt(card, _priority(row), width=15, anchor="w").grid(row=1, column=4, sticky="w", padx=(5, 0))
        detail = ttk.Button(card, text=_l("Detalhes", "Details"), command=partial(self.show_details, row.source),
                            style="Suite.TButton")
        detail.grid(row=0, column=5, rowspan=2, padx=(8, 3))
        menu = ttk.Button(card, text="⋯", style="Suite.TButton", width=3)
        menu.configure(command=partial(self._menu, row, menu))
        menu.grid(row=0, column=6, rowspan=2)
        self._scroll.bind_wheel(card)

    def _render_details(self, row):
        self._scroll.clear()
        for key, button in self._detail_buttons.items():
            button.configure(style="SuiteFilterActive.TButton" if self._details_key == key else "SuiteFilter.TButton")
        self._detail_name.configure(text=row.game if row else _l("Campanha", "Campaign"))
        if row is None:
            self._empty(_l("Campanha não carregada", "Campaign not loaded"),
                        _l("Ela não está disponível no inventário atual.", "It is not in the current inventory."))
            return
        hero = ttk.Frame(self._scroll.body, style="SuiteCard.TFrame", padding=(16, 11))
        hero.pack(fill="x", pady=(0, 10))
        hero.columnconfigure(1, weight=1)
        _cover(hero, self.art, row.art, row.game, (105, 120), row.native_art).grid(row=0, column=0, rowspan=4, padx=(0, 15))
        _txt(hero, _short(row.name, 80), "SuiteCardTitle.TLabel", width=1).grid(row=0, column=1, sticky="ew")
        _txt(hero, f"{_status(row)}  ·  {_priority(row)}", width=1).grid(row=1, column=1, sticky="ew", pady=(6, 3))
        _bar(hero, row.progress, length=150).grid(row=2, column=1, sticky="w")
        claimed = sum(reward.state == CLAIMED for reward in row.rewards)
        _txt(hero, _l(f"Tempo restante: {_duration(row.minutes)}   ·   Recompensas: {claimed}/{len(row.rewards)}",
                      f"Time remaining: {_duration(row.minutes)}   ·   Rewards: {claimed}/{len(row.rewards)}")).grid(
                          row=3, column=1, sticky="w", pady=(7, 0))
        priority = ttk.Button(hero, text=(_l("Remover prioridade", "Remove priority") if row.priority else
                                          _l("Priorizar jogo", "Prioritize game")),
                              command=partial(self._toggle_priority, row), style="Suite.TButton")
        priority.grid(row=0, column=2, rowspan=4, sticky="e", padx=(8, 0))
        if not self._priority_available(row):
            priority.state(["disabled"])
        self._scroll.bind_wheel(hero)
        if self._details_key == "rewards":
            if not row.rewards:
                self._empty(_l("Sem recompensas carregadas", "No rewards loaded"),
                            _l("As recompensas aparecerão aqui quando disponíveis.", "Rewards appear here when available."))
            for reward in row.rewards:
                _reward_line(self._scroll, self.art, reward)
        elif self._details_key == "channels":
            if row.channels is None:
                self._empty(_l("Canais indisponíveis", "Channels unavailable"),
                            _l("O inventário não informou canais para esta campanha.",
                               "The inventory did not provide channels for this campaign."))
            elif not row.channels:
                self._empty(_l("Sem restrição de canais informada", "No channel restrictions reported"),
                            _l("Consulte a campanha oficial para ver os canais participantes.",
                               "Check the official campaign for participating channels."))
            else:
                listing = ttk.Frame(self._scroll.body, style="SuiteCard.TFrame", padding=12)
                listing.pack(fill="x")
                for channel in row.channels:
                    _txt(listing, _short(channel, 60)).pack(fill="x", pady=3)
                self._scroll.bind_wheel(listing)
        else:
            info = ttk.Frame(self._scroll.body, style="SuiteCard.TFrame", padding=12)
            info.pack(fill="x")
            eligible = _l("Elegível", "Eligible") if row.eligible is True else (
                _l("Vínculo ou elegibilidade pendente", "Link or eligibility pending")
                if row.eligible is False else EM
            )
            for label, value in (
                (_l("Início", "Start"), _stamp(row.start)), (_l("Encerramento", "End"), _stamp(row.end)),
                (_l("Elegibilidade", "Eligibility"), eligible),
            ):
                line = ttk.Frame(info, style="SuiteCard.TFrame")
                line.pack(fill="x", pady=5)
                _txt(line, label, "SuiteCardTitle.TLabel", width=20).pack(side="left")
                _txt(line, value).pack(side="left")
            self._scroll.bind_wheel(info)
        self._scroll._resize()


def _reward_line(scroll, artwork, reward):
    card = ttk.Frame(scroll.body, style="SuiteCard.TFrame", padding=(11, 7))
    card.pack(fill="x", pady=(0, 6))
    card.columnconfigure(1, weight=1)
    _cover(card, artwork, reward.art, reward.game, (42, 42), reward.native_art).grid(row=0, column=0, rowspan=2, padx=(0, 10))
    _txt(card, _short(reward.name, 62), "SuiteCardTitle.TLabel", width=1).grid(row=0, column=1, sticky="ew")
    _txt(card, _short(reward.game, 54), width=1).grid(row=1, column=1, sticky="ew")
    _bar(card, reward.progress).grid(row=0, column=2, rowspan=2, padx=(7, 11))
    _txt(card, _label(reward.state), _reward_style(reward.state), width=13).grid(
        row=0, column=3, rowspan=2, sticky="e")
    scroll.bind_wheel(card)


class RewardsView(_View):
    """List or grid of already-loaded rewards, with status and search filters."""

    def __init__(self, manager, parent):
        super().__init__(manager, parent, REWARD_TABS)
        self._mode = "grid"
        self._head(_l("Inventário", "Inventory"),
                   _l("Explore as recompensas e acompanhe o estado de cada uma.",
                      "Explore your rewards and see the status of each one."), legacy=True)
        self._tools(_l("Pesquisar recompensa", "Search rewards"))
        self._mode_btn = ttk.Button(self._fields, style="Suite.TButton",
                                    text=_l("Exibir lista", "List view"),
                                    command=self._switch_mode)
        self._mode_btn.grid(row=0, column=2, padx=(9, 0), sticky="e")
        self.refresh()

    def _switch_mode(self):
        self._mode = "list" if self._mode == "grid" else "grid"
        self._mode_btn.configure(text=(
            _l("Exibir lista", "List view") if self._mode == "grid" else _l("Exibir grade", "Grid view")
        ))
        self._scroll.canvas.yview_moveto(0.0)
        self.refresh()

    def refresh(self):
        rows = _snapshot(self.manager)
        all_rewards = [reward for row in rows for reward in row.rewards]
        matching = [reward for reward in all_rewards
                    if _matches(self._raw_query.get(), reward.name, reward.game, reward.campaign)]
        counts = {ALL: len(matching)}
        for reward in matching:
            counts[reward.state] = counts.get(reward.state, 0) + 1
        self._nav_state(counts, {ALL: _l("Todos", "All"), AVAILABLE: _l("Disponíveis", "Available"),
                                PENDING: _l("Pendentes", "Pending"), LOCKED: _l("Bloqueados", "Locked"),
                                CLAIMED: _l("Resgatados", "Claimed")})
        visible = self._window([reward for reward in matching if self._tab in (ALL, reward.state)])
        self._visible = tuple(visible)
        dimensions = (72, 66) if self._mode == "grid" else (42, 42)
        sig = (self._mode, self._tab, self._raw_query.get(), self._page, self._visible, bool(all_rewards),
               tuple(self.art.get(r.art, dimensions,r.native_art) for r in visible))
        if sig == self._sig:
            return
        self._sig = sig
        self._scroll.clear()
        if not visible:
            self._empty(_l("Nenhuma recompensa neste filtro", "No rewards in this filter") if all_rewards else
                        _l("Recompensas indisponíveis", "Rewards unavailable"),
                        _l("Altere a busca ou o filtro.", "Change the search or filter.") if all_rewards else
                        _l("As recompensas aparecem quando o inventário é carregado.",
                           "Rewards appear once the inventory loads."))
            return
        if self._mode == "list":
            for reward in visible:
                _reward_line(self._scroll, self.art, reward)
        else:
            shelf = ttk.Frame(self._scroll.body, style="Suite.TFrame")
            shelf.pack(fill="x")
            for col in range(3):
                shelf.columnconfigure(col, weight=1, uniform="reward")
            for index, reward in enumerate(visible):
                self._tile(shelf, index, reward)
            self._scroll.bind_wheel(shelf)
        self._scroll._resize()

    def _tile(self, shelf, i, reward):
        card = ttk.Frame(shelf, style="SuiteCard.TFrame", padding=(9, 11))
        card.grid(row=i // 3, column=i % 3, padx=(0, 8 if i % 3 < 2 else 0), pady=(0, 8), sticky="nsew")
        artwork = ttk.Frame(card, style="SuiteCard.TFrame", height=70)
        artwork.pack(fill="x", pady=(0, 8))
        artwork.pack_propagate(False)
        _cover(artwork, self.art, reward.art, reward.game, (72, 66), reward.native_art).pack(expand=True)
        _txt(card, _short(reward.name, 34), "SuiteCardTitle.TLabel", width=1, anchor="center").pack(fill="x")
        _txt(card, _short(reward.game, 34), width=1, anchor="center").pack(fill="x", pady=(3, 6))
        _bar(card, reward.progress, length=82).pack()
        _txt(card, _label(reward.state), _reward_style(reward.state), anchor="center").pack(
            fill="x", pady=(6, 1))
