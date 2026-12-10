from __future__ import annotations

import os
import re
import sys
import shlex
import ctypes
import asyncio
import logging
import plistlib
import tkinter as tk
from pathlib import Path
from collections import Counter
from collections import abc
from textwrap import dedent
from math import log10, ceil
from dataclasses import dataclass
from tkinter.font import Font, nametofont
from functools import partial, cached_property
from time import monotonic
from datetime import datetime, timedelta, timezone
from unicodedata import combining, normalize
from tkinter import Tk, ttk, StringVar, DoubleVar, IntVar, filedialog, messagebox, simpledialog
from typing import Any, Union, Tuple, TypedDict, NoReturn, Generic, TYPE_CHECKING
from typing_extensions import NotRequired

import pystray
from yarl import URL
from PIL.ImageTk import PhotoImage
from PIL import Image as Image_module

if sys.platform == "win32":
    import win32api
    import win32con
    import win32gui
    from pystray._util import win32 as tray_win32

if sys.platform == "darwin":
    import AppKit

import dropforge_update
from dropforge_overview import Overview, overview_text
from dropforge_design import DAY, NIGHT, configure_suite, navigation_icon, suite_locale
from dropforge_local_views import MonitorHeader, ProjectsView
from account_profiles import AccountProfilesError, get_account_profiles
import youtube_account
from version import __version__
from translate import _
from cache import ImageCache
from campaign_agenda import (
    CampaignAgendaEvent,
    build_campaign_agenda,
    serialize_campaign_calendar,
)
from campaign_search import campaign_matches_search, passes_game_filter
from claim_history import ClaimHistoryStore, ClaimRecord
from game_profiles import GameProfilesStore, ProfileLimitError, apply_game_profile
from deadline_radar import (
    DeadlineCandidate,
    SessionRecommendation,
    rank_deadline_candidates,
    rank_for_session,
)
from diagnostics import diagnose_campaigns
from priority_actions import add_game_to_priority, remove_game_from_priority
from preferred_streamer import (
    MAX_PREFERRED_STREAMERS, get_preferred_streamers, normalize_preferred_streamer,
)
from exceptions import MinerException, ExitRequest
from utils import resource_path, set_root_icon, webopen, task_wrapper, Game, _T
from window_state import WindowGeometry, parse_window_geometry, window_geometry_is_visible
from constants import (
    APP_NAME,
    MAX_INT,
    SELF_PATH,
    IS_PACKAGED,
    SCRIPTS_PATH,
    WINDOW_TITLE,
    LOGGING_LEVELS,
    MAX_WEBSOCKETS,
    WS_TOPICS_LIMIT,
    OUTPUT_FORMATTER,
    URLType,
    State,
    PriorityMode,
)
if sys.platform == "win32":
    from registry import RegistryKey, ValueType, ValueNotFound


if TYPE_CHECKING:
    from twitch import Twitch
    from channel import Channel
    from settings import CloseBehavior, Settings
    from inventory import DropsCampaign, TimedDrop


logger = logging.getLogger("TwitchDrops")
TK_PADDING = Union[int, Tuple[int, int], Tuple[int, int, int], Tuple[int, int, int, int]]
DIGITS = ceil(log10(WS_TOPICS_LIMIT))


######################
# GUI ELEMENTS START #
######################


class _TKOutputHandler(logging.Handler):
    def __init__(self, output: GUIManager):
        super().__init__()
        self._output = output

    def emit(self, record):
        self._output.print(self.format(record))


class PlaceholderEntry(ttk.Entry):
    def __init__(
        self,
        master: ttk.Widget,
        *args: Any,
        placeholder: str,
        prefill: str = '',
        placeholdercolor: str = "grey60",
        **kwargs: Any,
    ):
        super().__init__(master, *args, **kwargs)
        self._prefill: str = prefill
        self._show: str = kwargs.get("show", '')
        self._text_color: str = kwargs.get("foreground", '')
        self._ph_color: str = placeholdercolor
        self._ph_text: str = placeholder
        self.bind("<FocusIn>", self._focus_in)
        self.bind("<FocusOut>", self._focus_out)
        if isinstance(self, ttk.Combobox):
            # only bind this for comboboxes
            self.bind("<<ComboboxSelected>>", self._combobox_select)
        self._ph: bool = False
        self._insert_placeholder()

    def _insert_placeholder(self) -> None:
        """
        If we're empty, insert a placeholder, set placeholder text color and make sure it's shown.
        If we're not empty, leave the box as is.
        """
        if not super().get():
            self._ph = True
            super().config(foreground=self._ph_color, show='')
            super().insert("end", self._ph_text)

    def _remove_placeholder(self) -> None:
        """
        If we've had a placeholder, clear the box and set normal text colour and show.
        """
        if self._ph:
            self._ph = False
            super().delete(0, "end")
            super().config(foreground=self._text_color, show=self._show)
            if self._prefill:
                super().insert("end", self._prefill)

    def set_placeholder_color(self, color: str) -> None:
        self._ph_color = color
        if self._ph:
            super().configure(foreground=color)

    def _focus_in(self, event: tk.Event[PlaceholderEntry]) -> None:
        self._remove_placeholder()

    def _focus_out(self, event: tk.Event[PlaceholderEntry]) -> None:
        self._insert_placeholder()

    def _combobox_select(self, event: tk.Event[PlaceholderEntry]):
        # combobox clears and inserts the selected value internally, bypassing the insert method.
        # disable the placeholder flag and set the color here, so _focus_in doesn't clear the entry
        self._ph = False
        super().config(foreground=self._text_color, show=self._show)

    def _store_option(
        self, options: dict[str, object], name: str, attr: str, *, remove: bool = False
    ) -> None:
        if name in options:
            if remove:
                value = options.pop(name)
            else:
                value = options[name]
            setattr(self, attr, value)

    def configure(self, *args: Any, **kwargs: Any) -> Any:
        options: dict[str, Any] = {}
        if args and args[0] is not None:
            options.update(args[0])
        if kwargs:
            options.update(kwargs)
        self._store_option(options, "show", "_show")
        self._store_option(options, "foreground", "_text_color")
        self._store_option(options, "placeholder", "_ph_text", remove=True)
        self._store_option(options, "prefill", "_prefill", remove=True)
        self._store_option(options, "placeholdercolor", "_ph_color", remove=True)
        return super().configure(**kwargs)

    def config(self, *args: Any, **kwargs: Any) -> Any:
        # because 'config = configure' makes mypy complain
        self.configure(*args, **kwargs)

    def get(self) -> str:
        if self._ph:
            return ''
        return super().get()

    def insert(self, index: str | int, content: str) -> None:
        # when inserting into the entry externally, disable the placeholder flag
        if not content:
            # if an empty string was passed in
            return
        self._remove_placeholder()
        super().insert(index, content)

    def delete(self, first: str | int, last: str | int | None = None) -> None:
        super().delete(first, last)
        self._insert_placeholder()

    def clear(self) -> None:
        self.delete(0, "end")

    def replace(self, content: str) -> None:
        super().delete(0, "end")
        self.insert("end", content)


class PlaceholderCombobox(PlaceholderEntry, ttk.Combobox):
    pass


class PaddedListbox(tk.Listbox):
    def __init__(self, master: ttk.Widget, *args, padding: TK_PADDING = (0, 0, 0, 0), **kwargs):
        # we place the listbox inside a frame with the same background
        # this means we need to forward the 'grid' method to the frame, not the listbox
        self._frame = tk.Frame(master)
        self._frame.rowconfigure(0, weight=1)
        self._frame.columnconfigure(0, weight=1)
        super().__init__(self._frame)
        # mimic default listbox style with sunken relief and borderwidth of 1
        if "relief" not in kwargs:
            kwargs["relief"] = "sunken"
        if "borderwidth" not in kwargs:
            kwargs["borderwidth"] = 1
        self.configure(*args, padding=padding, **kwargs)

    def grid(self, *args, **kwargs):
        return self._frame.grid(*args, **kwargs)

    def grid_remove(self) -> None:
        return self._frame.grid_remove()

    def grid_info(self) -> tk._GridInfo:
        return self._frame.grid_info()

    def grid_forget(self) -> None:
        return self._frame.grid_forget()

    def configure(self, *args: Any, **kwargs: Any) -> Any:
        options: dict[str, Any] = {}
        if args and args[0] is not None:
            options.update(args[0])
        if kwargs:
            options.update(kwargs)
        # NOTE on processed options:
        # • relief is applied to the frame only
        # • background is copied, so that both listbox and frame change color
        # • borderwidth is applied to the frame only
        # bg is folded into background for easier processing
        if "bg" in options:
            options["background"] = options.pop("bg")
        frame_options = {}
        if "relief" in options:
            frame_options["relief"] = options.pop("relief")
        if "background" in options:
            frame_options["background"] = options["background"]  # copy
        if "borderwidth" in options:
            frame_options["borderwidth"] = options.pop("borderwidth")
        self._frame.configure(frame_options)
        # update padding
        if "padding" in options:
            padding: TK_PADDING = options.pop("padding")
            padx1: tk._ScreenUnits
            padx2: tk._ScreenUnits
            pady1: tk._ScreenUnits
            pady2: tk._ScreenUnits
            if not isinstance(padding, tuple) or len(padding) == 1:
                if isinstance(padding, tuple):
                    padding = padding[0]
                padx1 = padx2 = pady1 = pady2 = padding
            elif len(padding) == 2:
                padx1 = padx2 = padding[0]
                pady1 = pady2 = padding[1]
            elif len(padding) == 3:
                padx1, padx2 = padding[0], padding[1]
                pady1 = pady2 = padding[2]
            else:
                padx1, padx2, pady1, pady2 = padding
            super().grid(column=0, row=0, padx=(padx1, padx2), pady=(pady1, pady2), sticky="nsew")
        else:
            super().grid(column=0, row=0, sticky="nsew")
        # listbox uses flat relief to blend in with the inside of the frame
        options["relief"] = "flat"
        return super().configure(options)

    def config(self, *args: Any, **kwargs: Any) -> Any:
        # because 'config = configure' makes mypy complain
        self.configure(*args, **kwargs)

    def configure_theme(self, *, bg: str, fg: str, sel_bg: str, sel_fg: str):
        # Apply basic colors for dark/light mode
        self._frame.configure(background=bg)
        super().config(bg=bg, fg=fg, selectbackground=sel_bg, selectforeground=sel_fg)


class MouseOverLabel(ttk.Label):
    def __init__(self, *args, alt_text: str = '', reverse: bool = False, **kwargs) -> None:
        self._org_text: str = ''
        self._alt_text: str = ''
        self._alt_reverse: bool = reverse
        self._bind_enter: str | None = None
        self._bind_leave: str | None = None
        super().__init__(*args, **kwargs)
        self.configure(text=kwargs.get("text", ''), alt_text=alt_text, reverse=reverse)

    def _set_org(self, event: tk.Event[MouseOverLabel]):
        super().config(text=self._org_text)

    def _set_alt(self, event: tk.Event[MouseOverLabel]):
        super().config(text=self._alt_text)

    def configure(self, *args: Any, **kwargs: Any) -> Any:
        options: dict[str, Any] = {}
        if args and args[0] is not None:
            options.update(args[0])
        if kwargs:
            options.update(kwargs)
        applicable_options: set[str] = set((
            "text",
            "reverse",
            "alt_text",
        ))
        if applicable_options.intersection(options.keys()):
            # we need to pop some options, because they can't be passed down to the label,
            # as that will result in an error later down the line
            events_change: bool = False
            if "text" in options:
                if bool(self._org_text) != bool(options["text"]):
                    events_change = True
                self._org_text = options["text"]
            if "alt_text" in options:
                if bool(self._alt_text) != bool(options["alt_text"]):
                    events_change = True
                self._alt_text = options.pop("alt_text")
            if "reverse" in options:
                if bool(self._alt_reverse) != bool(options["reverse"]):
                    events_change = True
                self._alt_reverse = options.pop("reverse")
            if self._org_text and not self._alt_text:
                options["text"] = self._org_text
            elif (not self._org_text or self._alt_reverse) and self._alt_text:
                options["text"] = self._alt_text
            if events_change:
                if self._bind_enter is not None:
                    self.unbind(self._bind_enter)
                    self._bind_enter = None
                if self._bind_leave is not None:
                    self.unbind(self._bind_leave)
                    self._bind_leave = None
                if self._org_text and self._alt_text:
                    if self._alt_reverse:
                        self._bind_enter = self.bind("<Enter>", self._set_org)
                        self._bind_leave = self.bind("<Leave>", self._set_alt)
                    else:
                        self._bind_enter = self.bind("<Enter>", self._set_alt)
                        self._bind_leave = self.bind("<Leave>", self._set_org)
        return super().configure(options)

    def config(self, *args: Any, **kwargs: Any) -> Any:
        # because 'config = configure' makes mypy complain
        self.configure(*args, **kwargs)


class LinkLabel(ttk.Label):
    def __init__(self, *args, link: str, **kwargs) -> None:
        self._link: str = link
        # style provides font and foreground color
        if "style" not in kwargs:
            kwargs["style"] = "Link.TLabel"
        elif not kwargs["style"]:
            super().__init__(*args, **kwargs)
            return
        if "cursor" not in kwargs:
            kwargs["cursor"] = "hand2"
        if "padding" not in kwargs:
            # W, N, E, S
            kwargs["padding"] = (0, 2, 0, 2)
        super().__init__(*args, **kwargs)
        self.bind("<ButtonRelease-1>", lambda e: webopen(self._link))


class SelectMenu(tk.Menubutton, Generic[_T]):
    def __init__(
        self,
        master: tk.Misc,
        *args: Any,
        tearoff: bool = False,
        options: dict[str, _T],
        command: abc.Callable[[_T], Any] | None = None,
        default: str | None = None,
        relief: tk._Relief = "solid",
        background: str = "white",
        **kwargs: Any,
    ):
        width = max((len(k) for k in options.keys()), default=20)
        super().__init__(
            master, *args, background=background, relief=relief, width=width, **kwargs
        )
        self._menu_options: dict[str, _T] = options
        self._command = command
        self.menu = tk.Menu(self, tearoff=tearoff)
        self.config(menu=self.menu)
        for name in options.keys():
            self.menu.add_command(label=name, command=partial(self._select, name))
        if default is not None and default in self._menu_options:
            self.config(text=default)

    def _select(self, option: str) -> None:
        self.config(text=option)
        if self._command is not None:
            self._command(self._menu_options[option])

    def get(self) -> _T:
        return self._menu_options[self.cget("text")]


class SelectCombobox(ttk.Combobox):
    def __init__(
        self,
        master: tk.Misc,
        *args,
        width_offset: int = 0,
        width: int | None = None,
        textvariable: tk.StringVar,
        values: list[str] | tuple[str, ...],
        command: abc.Callable[[tk.Event[SelectCombobox]], None] | None = None,
        **kwargs,
    ) -> None:
        if width is None:
            font = Font(master, ttk.Style().lookup("TCombobox", "font"))
            # font.measure returns width in pixels, using '0' as the average character,
            # which is 6 pixels wide. We can convert it to width in characters by dividing.
            width = max(font.measure(v) // 6 + 1 for v in values)
        width += width_offset
        super().__init__(
            master,
            *args,
            width=width,
            values=values,
            state="readonly",
            exportselection=False,
            textvariable=textvariable,
            **kwargs,
        )
        if command is not None:
            self.bind("<<ComboboxSelected>>", command)


###########################################
# GUI ELEMENTS END / GUI DEFINITION START #
###########################################


class StatusBar:
    def __init__(self, manager: GUIManager, master: ttk.Widget):
        self._manager = manager
        self._text = ""
        self.frame = frame = ttk.Frame(master, style="Topbar.TFrame", padding=(10, 5))
        frame.grid(column=0, row=0, columnspan=3, sticky="ew", pady=(0, 12))
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text=_("gui", "status", "name").upper(), style="Overline.TLabel").grid(
            column=0, row=0, sticky="w"
        )
        self._label = ttk.Label(frame, anchor="e", style="LiveStatus.TLabel")
        self._label.grid(column=2, row=0, sticky="e", padx=(0, 12))
        ttk.Button(
            frame,
            text=_("gui", "status", "diagnostics"),
            command=manager.show_diagnostics,
        ).grid(column=3, row=0, sticky="e")
        ttk.Button(
            frame,
            text=_("gui", "hud", "button"),
            command=manager.show_hud,
            style="Primary.TButton",
        ).grid(column=4, row=0, sticky="e", padx=(8, 0))

    def update(self, text: str):
        self._text = text
        self._label.config(text=text)
        self._manager.update_hud_status(text)

    def clear(self):
        self.update("")


class MiniHUD:
    """Compact always-on-top campaign companion for checking progress in-game."""

    WIDTH = 370

    def __init__(self, manager: GUIManager):
        self._manager = manager
        self.window = window = tk.Toplevel(manager._root)
        window.withdraw()
        window.title("DropForge Mini HUD")
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        window.resizable(False, False)
        window.configure(background=manager._style.lookup("HUD.TFrame", "background"))
        left, top, right, bottom = self._work_area(manager._root)
        scale = float(window.tk.call("tk", "scaling")) * 0.75
        self._width = min(round(self.WIDTH * scale), right - left - 16)
        self._compact = False
        self._has_drop = False
        self._drag_offset: tuple[int, int] | None = None

        self._status = StringVar(window, value=_("gui", "hud", "waiting"))
        self._game = StringVar(window, value="...")
        self._campaign = StringVar(window, value="...")
        self._reward = StringVar(window, value=_("gui", "hud", "no_drop"))
        self._percentage = StringVar(window, value="--%")
        self._remaining = StringVar(window, value="—")
        self._progress = DoubleVar(window, value=0.0)
        self._campaign_progress = DoubleVar(window, value=0.0)
        self._campaign_summary = StringVar(window, value="—")

        shell = ttk.Frame(window, style="HUD.TFrame", padding=1)
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(0, weight=1)

        header = ttk.Frame(shell, style="HUDHeader.TFrame", padding=(12, 5))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(2, weight=1)
        self._live = ttk.Label(header, text="●", style="HUDIdle.TLabel")
        self._live.grid(row=0, column=0, sticky="w", padx=(0, 7))
        title = ttk.Label(
            header,
            text=_("gui", "hud", "title"),
            style="HUDTitle.TLabel",
        )
        title.grid(row=0, column=1, sticky="w")
        self._status_label = CampaignProgress._name_label(header, self._status, "HUDIdle.TLabel")
        self._status_label.configure(anchor="e")
        self._status_label.grid(row=0, column=2, sticky="ew", padx=(8, 9))
        ttk.Button(
            header,
            text="×",
            width=2,
            command=manager.close_hud,
            style="HUDClose.TButton",
        ).grid(row=0, column=3, sticky="e")

        content = ttk.Frame(shell, style="HUDContent.TFrame", padding=(12, 9))
        content.grid(row=1, column=0, sticky="ew")
        content.columnconfigure(0, weight=1)
        CampaignProgress._name_label(content, self._game, "HUDGame.TLabel").grid(
            row=0, column=0, sticky="ew"
        )
        self._reward_label = CampaignProgress._name_label(content, self._reward, "HUDReward.TLabel")
        self._reward_label.grid(row=1, column=0, sticky="ew", pady=(3, 0))
        ttk.Label(content, text=_("gui", "hud", "remaining"), style="HUDMuted.TLabel").grid(
            row=0, column=1, sticky="e", padx=(12, 0)
        )
        ttk.Label(content, textvariable=self._remaining, style="HUDTimer.TLabel").grid(
            row=1, column=1, sticky="e", padx=(12, 0), pady=(3, 0)
        )
        ttk.Progressbar(
            content,
            mode="determinate",
            maximum=1,
            variable=self._progress,
            style="HUD.Horizontal.TProgressbar",
        ).grid(row=2, column=0, sticky="ew", pady=(8, 0))
        ttk.Label(content, textvariable=self._percentage, style="HUDPercent.TLabel").grid(
            row=2, column=1, sticky="e", padx=(12, 0), pady=(8, 0)
        )

        self._details = details = ttk.Frame(content, style="HUDContent.TFrame")
        details.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        details.columnconfigure(0, weight=1)
        ttk.Separator(details).grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 7))
        ttk.Label(details, text=_("gui", "hud", "campaign"), style="HUDMuted.TLabel").grid(
            row=1, column=0, sticky="w"
        )
        ttk.Label(details, textvariable=self._campaign_summary, style="HUDMuted.TLabel").grid(
            row=1, column=1, sticky="e", padx=(8, 0)
        )
        CampaignProgress._name_label(details, self._campaign, "HUDGame.TLabel").grid(
            row=2, column=0, columnspan=2, sticky="ew", pady=(2, 5)
        )
        self._cover_image = None
        self._cover_key = None
        self._cover = ttk.Label(details, style="HUDGame.TLabel")
        self._cover.grid(row=1, column=2, rowspan=3, sticky="e", padx=(9,0))
        self._cover.grid_remove()
        ttk.Progressbar(
            details,
            mode="determinate",
            maximum=1,
            variable=self._campaign_progress,
            style="Campaign.Horizontal.TProgressbar",
        ).grid(row=3, column=0, columnspan=2, sticky="ew")

        footer = ttk.Frame(shell, style="HUDHeader.TFrame", padding=(12, 5))
        footer.grid(row=2, column=0, sticky="ew")
        footer.columnconfigure(0, weight=1)
        self._details_button = ttk.Button(
            footer,
            text=_("gui", "hud", "compact"),
            command=self._toggle_compact,
            style="HUDClose.TButton",
        )
        self._details_button.grid(row=0, column=0, sticky="w")
        ttk.Button(
            footer,
            text=_("gui", "hud", "open"),
            command=lambda: manager.grab_attention(sound=False),
            style="HUDClose.TButton",
        ).grid(row=0, column=1, sticky="e")

        for widget in (header, self._live, title, self._status_label):
            widget.configure(cursor="fleur")
            widget.bind("<ButtonPress-1>", self._drag_start, add="+")
            widget.bind("<B1-Motion>", self._drag_move, add="+")
        window.bind("<Escape>", lambda _event: manager.close_hud())
        window.update_idletasks()
        height = window.winfo_reqheight()
        x = max(left + 8, right - self._width - 20)
        y = max(top + 8, bottom - height - 20)
        window.geometry(f"{self._width}x{height}+{x}+{y}")
        window.deiconify()

    @staticmethod
    def _work_area(widget: tk.Misc) -> tuple[int, int, int, int]:
        if sys.platform == "win32":
            try:
                monitor = win32api.MonitorFromWindow(
                    widget.winfo_id(), win32con.MONITOR_DEFAULTTONEAREST
                )
                return win32api.GetMonitorInfo(monitor)["Work"]
            except win32api.error:
                pass
        return (0, 0, widget.winfo_screenwidth(), widget.winfo_screenheight())

    def _toggle_compact(self) -> None:
        self._compact = not self._compact
        if self._compact:
            self._details.grid_remove()
        else:
            self._details.grid()
        self._details_button.configure(
            text=_("gui", "hud", "expand" if self._compact else "compact")
        )
        self._resize()

    def _resize(self) -> None:
        window = self.window
        window.update_idletasks()
        height = window.winfo_reqheight()
        left, top, right, bottom = self._work_area(window)
        x = max(left, min(window.winfo_x(), right - self._width))
        y = max(top, min(window.winfo_y(), bottom - height))
        window.geometry(f"{self._width}x{height}+{x}+{y}")

    def _drag_start(self, event: tk.Event) -> None:
        self._drag_offset = (event.x_root - self.window.winfo_x(), event.y_root - self.window.winfo_y())

    def _drag_move(self, event: tk.Event) -> None:
        if self._drag_offset is None:
            return
        offset_x, offset_y = self._drag_offset
        self.window.geometry(f"+{event.x_root - offset_x}+{event.y_root - offset_y}")

    def update_status(self, text: str) -> None:
        self._status.set(text.strip() or _("gui", "hud", "waiting"))

    def update_drop(self, drop: TimedDrop | None) -> None:
        artwork = getattr(self._manager,"inventory_art",None)
        art = artwork(drop.campaign) if drop is not None and artwork is not None else None
        if self._cover_key is not art:
            self._cover_key = art
            self._cover_image = None
            if art is None:
                self._cover.grid_remove()
                self._cover.configure(image="")
            else:
                from math import ceil
                factor=max(1,ceil(max(art.width(),art.height())/42))
                self._cover_image=tk.PhotoImage(master=self.window)
                self._cover_image.tk.call(str(self._cover_image),"copy",str(art),"-subsample",factor,factor)
                self._cover.configure(image=self._cover_image)
                self._cover.grid()
            self._resize()
        self._has_drop = drop is not None
        self._live.configure(style="HUDLive.TLabel" if self._has_drop else "HUDIdle.TLabel")
        if drop is None:
            self._game.set("...")
            self._campaign.set("...")
            self._reward.set(_("gui", "hud", "no_drop"))
            self._percentage.set("--%")
            self._progress.set(0.0)
            self._remaining.set("—")
            self._campaign_progress.set(0.0)
            self._campaign_summary.set("—")
            return
        campaign = drop.campaign
        campaign_progress = campaign.progress
        self._game.set(campaign.game.name)
        self._campaign.set(campaign.name)
        self._reward.set(drop.rewards_text())
        self._percentage.set(f"{drop.progress:.0%}")
        self._progress.set(drop.progress)
        self._campaign_progress.set(campaign_progress)
        self._campaign_summary.set(
            _("gui", "hud", "campaign_progress").format(
                percent=f"{campaign_progress:.0%}",
                claimed=campaign.claimed_drops,
                total=campaign.total_drops,
            )
        )

    def update_remaining(self, text: str) -> None:
        if self._has_drop:
            timer = re.search(r"\d+:\d{2}(?::\d{2})?", text)
            self._remaining.set(timer.group() if timer else "—")

    def refresh_theme(self) -> None:
        self.window.configure(background=self._manager._style.lookup("HUD.TFrame", "background"))
        self._resize()


class CampaignDiagnosticsDialog:
    REASON_ORDER = (
        "priority",
        "excluded",
        "not_linked",
        "badges_disabled",
        "waiting_for_previous",
        "drop_starts_later",
        "drop_expired",
        "progress_sync",
        "drop_not_ready",
        "upcoming",
        "expired",
        "finished",
    )

    def __init__(self, manager: GUIManager):
        self._manager = manager
        twitch = manager._twitch
        text = lambda key: _("gui", "diagnostics", key)
        settings = twitch.settings
        diagnoses = diagnose_campaigns(
            twitch.inventory,
            priority_games=settings.priority,
            excluded_games=settings.exclude,
            priority_only=settings.priority_mode is PriorityMode.PRIORITY_ONLY,
        )
        available = sum(item.reason is None for item in diagnoses)
        grouped = Counter(item.reason for item in diagnoses if item.reason is not None)

        window = tk.Toplevel(manager._root)
        self.window = window
        window.title(text("title"))
        window.transient(manager._root)
        window.minsize(580, 440)
        window.resizable(True, True)
        window.configure(background=manager._style.lookup("TFrame", "background"))
        shell = ttk.Frame(window, padding=16)
        shell.grid(column=0, row=0, sticky="nsew")
        window.rowconfigure(0, weight=1)
        window.columnconfigure(0, weight=1)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(3, weight=1)

        ttk.Label(
            shell,
            text=text("title"),
            style="Section.TLabel",
            font=manager._fonts["section"],
        ).grid(column=0, row=0, sticky="w")
        ttk.Label(
            shell,
            text=text("intro"),
            style="Muted.TLabel",
            wraplength=620,
            justify="left",
        ).grid(column=0, row=1, sticky="w", pady=(5, 10))
        ttk.Label(
            shell,
            text=text("summary").format(
                campaigns=self._campaign_count(len(diagnoses), text),
                ready=self._campaign_count(available, text),
            ),
            style="Status.TLabel",
        ).grid(column=0, row=2, sticky="w", pady=(0, 10))

        report = ttk.Frame(shell, style="Card.TFrame", padding=1)
        report.grid(column=0, row=3, sticky="nsew")
        report.rowconfigure(0, weight=1)
        report.columnconfigure(0, weight=1)
        scroll = ttk.Scrollbar(report, orient="vertical")
        content = tk.Text(
            report,
            wrap="word",
            height=15,
            state="normal",
            padx=14,
            pady=12,
            borderwidth=0,
            highlightthickness=0,
            font=manager._fonts["default"],
            background=manager._style.lookup("Card.TFrame", "background"),
            foreground=manager._style.lookup("TLabel", "foreground"),
            selectbackground=manager._style.lookup("Treeview", "background"),
            yscrollcommand=scroll.set,
        )
        scroll.configure(command=content.yview)
        content.grid(column=0, row=0, sticky="nsew")
        scroll.grid(column=1, row=0, sticky="ns")
        content.tag_configure(
            "reason",
            foreground=manager._style.lookup("Section.TLabel", "foreground"),
            font=manager._fonts["section"],
            spacing1=8,
        )
        content.tag_configure(
            "muted", foreground=manager._style.lookup("Muted.TLabel", "foreground")
        )
        if not diagnoses:
            content.insert("end", text("empty") + "\n\n", "reason")
            content.insert("end", text("empty_tip") + "\n", "muted")
        else:
            if available:
                content.insert(
                    "end",
                    text("ready").format(
                        count=self._campaign_count(available, text)
                    ) + "\n\n",
                    "reason",
                )
            for reason in self.REASON_ORDER:
                count = grouped.get(reason, 0)
                if not count:
                    continue
                content.insert(
                    "end",
                    text("count_reason").format(
                        count=self._campaign_count(count, text),
                        reason=text("reasons")[reason],
                    ) + "\n",
                    "reason",
                )
                games = list(dict.fromkeys(
                    item.game for item in diagnoses if item.reason == reason
                ))
                game_list = ", ".join(games[:4])
                if len(games) > 4:
                    game_list += f" + {len(games) - 4}"
                content.insert("end", text("games").format(games=game_list) + "\n")
                content.insert(
                    "end",
                    text("action").format(tip=text("tips")[reason]) + "\n\n",
                    "muted",
                )
        content.configure(state="disabled")

        actions = ttk.Frame(shell)
        actions.grid(column=0, row=4, sticky="e", pady=(12, 0))
        ttk.Button(
            actions,
            text=text("open_campaigns"),
            command=partial(webopen, "https://www.twitch.tv/drops/campaigns"),
        ).grid(column=0, row=0, padx=(0, 6))
        ttk.Button(
            actions,
            text=text("settings"),
            command=self._open_settings,
        ).grid(column=1, row=0, padx=6)
        ttk.Button(
            actions,
            text=text("refresh"),
            command=self._reload_campaigns,
        ).grid(column=2, row=0, padx=6)
        ttk.Button(
            actions,
            text=text("close"),
            command=window.destroy,
        ).grid(column=3, row=0, padx=(6, 0))

        window.bind("<Escape>", lambda _event: window.destroy())
        window.update_idletasks()
        width = max(620, window.winfo_reqwidth())
        height = max(480, window.winfo_reqheight())
        x = manager._root.winfo_rootx() + (manager._root.winfo_width() - width) // 2
        y = manager._root.winfo_rooty() + (manager._root.winfo_height() - height) // 2
        window.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")
        window.focus_set()

    @staticmethod
    def _campaign_count(count: int, translate) -> str:
        key = "campaign_one" if count == 1 else "campaign_many"
        return translate(key).format(count=count)

    def _open_settings(self) -> None:
        self.window.destroy()
        self._manager.tabs.select_tab(2)

    def _reload_campaigns(self) -> None:
        self.window.destroy()
        self._manager._twitch.change_state(State.INVENTORY_FETCH)


class _WSEntry(TypedDict):
    status: str
    topics: int


class WebsocketStatus:
    def __init__(self, manager: GUIManager, master: ttk.Widget):
        frame = ttk.LabelFrame(
            master, text=_("gui", "websocket", "name"), padding=(12, 10),
        )
        frame.grid(column=1, row=2, sticky="nsew", padx=(6, 8), pady=(8, 10))
        self._status_var = StringVar(frame)
        self._topics_var = StringVar(frame)
        frame.columnconfigure(0,weight=1)
        frame.rowconfigure(0,weight=1)
        self._table = tk.Text(frame, width=37, height=3, wrap="none", state="disabled",
                              borderwidth=0, highlightthickness=0, padx=6, pady=4, takefocus=True)
        self._table.grid(row=0,column=0,sticky="nsew")
        scroll=ttk.Scrollbar(frame,orient="vertical",command=self._table.yview)
        scroll.grid(row=0,column=1,sticky="ns")
        self._table.configure(yscrollcommand=scroll.set)
        self._items: dict[int, _WSEntry | None] = {i: None for i in range(MAX_WEBSOCKETS)}
        self._update()

    def update(self, idx: int, status: str | None = None, topics: int | None = None):
        if status is None and topics is None:
            raise TypeError("You need to provide at least one of: status, topics")
        entry = self._items.get(idx)
        if entry is None:
            entry = self._items[idx] = _WSEntry(
                status=_("gui", "websocket", "disconnected"), topics=0
            )
        if status is not None:
            entry["status"] = status
        if topics is not None:
            entry["topics"] = topics
        self._update()

    def remove(self, idx: int):
        if idx in self._items:
            del self._items[idx]
            self._update()

    def _update(self):
        status_lines: list[str] = []
        topic_lines: list[str] = []
        for idx in range(MAX_WEBSOCKETS):
            if (item := self._items.get(idx)) is None:
                status_lines.append('')
                topic_lines.append('')
            else:
                status_lines.append(item["status"])
                topic_lines.append(f"{item['topics']:>{DIGITS}}/{WS_TOPICS_LIMIT}")
        self._status_var.set('\n'.join(status_lines))
        self._topics_var.set('\n'.join(topic_lines))
        table=self._table
        scroll_position=table.yview()[0]
        table.configure(state="normal")
        table.delete("1.0","end")
        table.insert("1.0","\n".join(
            f"{_('gui', 'websocket', 'websocket').format(id=i+1):<15} "
            f"{status_lines[i]:<15} {topic_lines[i]}" for i in range(MAX_WEBSOCKETS)))
        table.configure(state="disabled")
        table.yview_moveto(scroll_position)

    def configure_theme(self, *, bg, fg, selected, font):
        self._table.configure(background=bg, foreground=fg, selectbackground=selected, font=font)



@dataclass
class LoginData:
    username: str
    password: str
    token: str


class LoginForm:
    def __init__(self, manager: GUIManager, master: ttk.Widget):
        self._manager = manager
        self._var = StringVar(master)
        self._settings_status = StringVar(master)
        self._settings_hint = StringVar(master)
        self._settings_button: ttk.Button | None = None
        self._account_connected = False
        self._waiting = False
        frame = ttk.LabelFrame(
            master, text=_("gui", "login", "name"), padding=(12, 10),
        )
        frame.grid(column=0, row=2, sticky="nsew", padx=(0, 6), pady=(8, 10))
        frame.columnconfigure(0, weight=2)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text=_("gui", "login", "labels"), style="Muted.TLabel").grid(
            column=0, row=0, sticky="w", pady=(0, 8)
        )
        ttk.Label(frame, textvariable=self._var, justify="right", style="Value.TLabel").grid(
            column=1, row=0, sticky="e", pady=(0, 8)
        )
        self._login_entry = PlaceholderEntry(frame, placeholder=_("gui", "login", "username"))
        # self._login_entry.grid(column=0, row=1, columnspan=2)
        self._pass_entry = PlaceholderEntry(
            frame, placeholder=_("gui", "login", "password"), show='•'
        )
        # self._pass_entry.grid(column=0, row=2, columnspan=2)
        self._token_entry = PlaceholderEntry(frame, placeholder=_("gui", "login", "twofa_code"))
        # self._token_entry.grid(column=0, row=3, columnspan=2)

        self._confirm = asyncio.Event()
        self._button = ttk.Button(
            frame,
            text=_("gui", "login", "button"),
            command=self._confirm.set,
            state="disabled",
            style="Primary.TButton",
        )
        self._button.grid(column=0, row=4, columnspan=2, sticky="ew", pady=(4, 0))
        self.update(_("gui", "login", "logged_out"), None)

    def build_settings_view(self, parent: ttk.Frame) -> None:
        """Add a second view of the same Twitch sign-in state."""
        parent.columnconfigure(0, weight=1)
        ttk.Label(parent, textvariable=self._settings_status, style="SettingsHeading.TLabel").grid(
            column=0, row=0, sticky="w",
        )
        hint = ttk.Label(
            parent, textvariable=self._settings_hint, style="SettingsMuted.TLabel",
            wraplength=540, justify="left",
        )
        hint.grid(column=0, row=1, sticky="ew", pady=(5, 8))
        hint.bind("<Configure>", lambda event: hint.configure(wraplength=event.width))
        self._settings_button = ttk.Button(
            parent, command=self._confirm.set, style="Primary.TButton",
        )
        self._settings_button.grid(column=0, row=2, sticky="w")
        self._sync_login_views()

    def _sync_login_views(self) -> None:
        button_state = "normal" if self._waiting else "disabled"
        self._button.configure(state=button_state)
        hint_key = "settings_sign_in_hint"
        if self._account_connected:
            hint_key = "settings_connected_hint"
        elif self._waiting:
            hint_key = "settings_continue_hint"
        self._settings_hint.set(_("gui", "login", hint_key))
        if self._settings_button is None:
            return
        self._settings_button.configure(
            state=button_state,
            text=_("gui", "login", "settings_continue" if self._waiting else "settings_sign_in"),
        )
        if self._account_connected:
            self._settings_button.grid_remove()
        else:
            self._settings_button.grid()

    def clear(self, login: bool = False, password: bool = False, token: bool = False):
        clear_all = not login and not password and not token
        if login or clear_all:
            self._login_entry.clear()
        if password or clear_all:
            self._pass_entry.clear()
        if token or clear_all:
            self._token_entry.clear()

    async def wait_for_login_press(self) -> None:
        self._confirm.clear()
        self._waiting = True
        try:
            self._sync_login_views()
            await self._manager.coro_unless_closed(self._confirm.wait())
        finally:
            self._waiting = False
            self._sync_login_views()

    async def ask_login(self) -> LoginData:
        self.update(_("gui", "login", "required"), None)
        # Do not reopen a window that the user chose to keep in the tray.
        self._manager.grab_attention(sound=False, preserve_tray=True)
        while True:
            self._manager.print(_("gui", "login", "request"))
            await self.wait_for_login_press()
            login_data = LoginData(
                self._login_entry.get().strip(),
                self._pass_entry.get(),
                self._token_entry.get().strip(),
            )
            # basic input data validation: 3-25 characters in length, only ascii and underscores
            if (
                not 3 <= len(login_data.username) <= 25
                and re.match(r'^[a-zA-Z0-9_]+$', login_data.username)
            ):
                self.clear(login=True)
                continue
            if len(login_data.password) < 8:
                self.clear(password=True)
                continue
            if login_data.token and len(login_data.token) < 6:
                self.clear(token=True)
                continue
            return login_data

    async def ask_enter_code(self, page_url: URL, user_code: str) -> None:
        self.update(_("gui", "login", "required"), None)
        # Do not reopen a window that the user chose to keep in the tray.
        self._manager.grab_attention(sound=False, preserve_tray=True)
        self._manager.print(_("gui", "login", "request"))
        await self.wait_for_login_press()
        self._manager.print(f"Enter this code on the Twitch's device activation page: {user_code}")
        await asyncio.sleep(4)
        webopen(page_url)

    def update(self, status: str, user_id: int | None):
        if user_id is not None:
            user_str = str(user_id)
        else:
            user_str = "-"
        self._var.set(f"{status}\n{user_str}")
        self._account_connected = user_id is not None
        self._settings_status.set(status)
        self._sync_login_views()
        tabs = getattr(self._manager, 'tabs', None)
        if hasattr(tabs, 'show_connection'):
            tabs.show_connection(self._account_connected)


class _BaseVars(TypedDict):
    progress: DoubleVar
    percentage: StringVar
    remaining: StringVar


class _CampaignVars(_BaseVars):
    name: StringVar
    game: StringVar


class _DropVars(_BaseVars):
    rewards: StringVar


class _ProgressVars(TypedDict):
    campaign: _CampaignVars
    drop: _DropVars


class CampaignProgress:
    ALMOST_DONE_SECONDS = 10

    def __init__(self, manager: GUIManager, master: ttk.Widget):
        self._manager = manager
        self._vars: _ProgressVars = {
            "campaign": {
                "name": StringVar(master),  # campaign name
                "game": StringVar(master),  # game name
                "progress": DoubleVar(master),  # controls the progress bar
                "percentage": StringVar(master),  # percentage display string
                "remaining": StringVar(master),  # time remaining string, filled via _update_time
            },
            "drop": {
                "rewards": StringVar(master),  # drop rewards
                "progress": DoubleVar(master),  # as above
                "percentage": StringVar(master),  # as above
                "remaining": StringVar(master),  # as above
            },
        }
        self._frame = frame = ttk.Frame(master, style="Hero.TFrame", padding=(16, 10))
        frame.grid(column=0, row=1, columnspan=2, sticky="nsew", padx=(0, 8), pady=(0, 8))
        frame.columnconfigure(0, weight=1)
        ttk.Label(
            frame,
            text=_("gui", "progress", "name").upper(),
            style="HeroOverline.TLabel",
        ).grid(column=0, row=0, sticky="w", pady=(0, 6))
        ttk.Label(
            frame,
            textvariable=self._vars["campaign"]["percentage"],
            style="HeroStat.TLabel",
        ).grid(column=1, row=0, sticky="e", padx=(8, 0), pady=(0, 6))
        game_campaign = ttk.Frame(frame, style="Hero.TFrame", borderwidth=0, relief="flat")
        game_campaign.grid(column=0, row=1, columnspan=2, sticky="ew", pady=(0, 6))
        game_campaign.columnconfigure(0, weight=1, uniform="progress-metadata")
        game_campaign.columnconfigure(1, weight=2, uniform="progress-metadata")
        ttk.Label(
            game_campaign, text=_("gui", "progress", "game"), style="HeroMuted.TLabel"
        ).grid(column=0, row=0, sticky="w")
        self._name_label(game_campaign, self._vars["campaign"]["game"], "HeroValue.TLabel").grid(
            column=0, row=1, sticky="ew"
        )
        ttk.Label(
            game_campaign, text=_("gui", "progress", "campaign"), style="HeroMuted.TLabel"
        ).grid(column=1, row=0, sticky="w", padx=(12, 0))
        self._name_label(game_campaign, self._vars["campaign"]["name"], "HeroValue.TLabel").grid(
            column=1, row=1, sticky="ew", padx=(12, 0)
        )
        ttk.Progressbar(
            frame,
            mode="determinate",
            maximum=1,
            variable=self._vars["campaign"]["progress"],
            style="Campaign.Horizontal.TProgressbar",
        ).grid(column=0, row=2, columnspan=2, sticky="ew")
        ttk.Label(
            frame,
            textvariable=self._vars["campaign"]["remaining"],
            style="HeroMuted.TLabel",
        ).grid(column=0, row=3, columnspan=2, sticky="e", pady=(2, 6))
        ttk.Separator(frame, orient="horizontal", style="Hero.TSeparator").grid(
            column=0, row=4, columnspan=2, sticky="ew", pady=(0, 6)
        )
        ttk.Label(
            frame, text=_("gui", "progress", "drop"), style="HeroOverline.TLabel"
        ).grid(column=0, row=5, sticky="w")
        ttk.Label(
            frame, textvariable=self._vars["drop"]["percentage"], style="HeroPercent.TLabel"
        ).grid(column=1, row=5, rowspan=2, sticky="e", padx=(8, 0))
        self._name_label(frame, self._vars["drop"]["rewards"], "HeroReward.TLabel").grid(
            column=0, row=6, sticky="ew", pady=(0, 5)
        )
        ttk.Progressbar(
            frame,
            mode="determinate",
            maximum=1,
            variable=self._vars["drop"]["progress"],
            style="Drop.Horizontal.TProgressbar",
        ).grid(column=0, row=7, columnspan=2, sticky="ew")
        ttk.Label(
            frame, textvariable=self._vars["drop"]["remaining"], style="HeroMuted.TLabel"
        ).grid(column=0, row=8, columnspan=2, sticky="e", pady=(2, 0))
        self._drop: TimedDrop | None = None
        self._seconds: int = 0
        self._timer_task: asyncio.Task[None] | None = None
        self.display(None)

    @staticmethod
    def _name_label(master: ttk.Frame, value: StringVar, style: str) -> ttk.Label:
        # Long reward names should fit the card without resizing the channel list.
        label = ttk.Label(master, width=1, style=style)
        styles = ttk.Style(master)

        def fit_name(*_args) -> None:
            available = label.winfo_width() - 4
            if available <= 0:
                return
            name = " ".join(value.get().split())
            font = Font(root=label, font=styles.lookup(style, "font") or "TkDefaultFont")
            if font.measure(name) > available:
                if font.measure("…") > available:
                    name = ""
                else:
                    start, end = 0, len(name)
                    while start < end:
                        middle = (start + end + 1) // 2
                        if font.measure(name[:middle] + "…") <= available:
                            start = middle
                        else:
                            end = middle - 1
                    name = name[:start].rstrip() + "…"
            if label.cget("text") != name:
                label.configure(text=name)

        label.bind("<Configure>", fit_name)
        label.bind("<<ThemeChanged>>", fit_name)
        value.trace_add("write", fit_name)
        return label

    def _divmod(self, minutes: int) -> tuple[int, int]:
        if self._seconds < 60 and minutes > 0:
            minutes -= 1
        hours, minutes = divmod(minutes, 60)
        return (hours, minutes)

    def _update_time(self, seconds: int | None = None):
        if seconds is not None:
            self._seconds = seconds
        drop = self._drop
        if drop is not None:
            drop_minutes = drop.remaining_minutes
            campaign_minutes = drop.campaign.remaining_minutes
        else:
            drop_minutes = 0
            campaign_minutes = 0
        drop_vars: _DropVars = self._vars["drop"]
        campaign_vars: _CampaignVars = self._vars["campaign"]
        dseconds = self._seconds % 60
        hours, minutes = self._divmod(drop_minutes)
        drop_vars["remaining"].set(
            _("gui", "progress", "remaining").format(time=f"{hours:>2}:{minutes:02}:{dseconds:02}")
        )
        hours, minutes = self._divmod(campaign_minutes)
        campaign_vars["remaining"].set(
            _("gui", "progress", "remaining").format(time=f"{hours:>2}:{minutes:02}:{dseconds:02}")
        )
        self._manager.update_hud_remaining(drop_vars["remaining"].get())

    async def _timer_loop(self):
        self._update_time(60)
        while self._seconds > 0:
            await asyncio.sleep(1)
            self._seconds -= 1
            self._update_time()
        self._timer_task = None

    def start_timer(self):
        if self._timer_task is None:
            if self._drop is None or self._drop.remaining_minutes <= 0:
                # if we're starting the timer at 0 drop minutes,
                # all we need is a single instant time update setting seconds to 60,
                # to avoid substracting a minute from campaign minutes
                self._update_time(60)
            else:
                self._timer_task = asyncio.create_task(self._timer_loop())

    def stop_timer(self):
        if self._timer_task is not None:
            self._timer_task.cancel()
            self._timer_task = None

    def minute_almost_done(self) -> bool:
        # already or almost done
        return self._timer_task is None or self._seconds <= self.ALMOST_DONE_SECONDS

    def display(self, drop: TimedDrop | None, *, countdown: bool = True, subone: bool = False):
        self._drop = drop
        vars_drop = self._vars["drop"]
        vars_campaign = self._vars["campaign"]
        self.stop_timer()
        if drop is None:
            # clear the drop display
            vars_drop["rewards"].set("...")
            vars_drop["progress"].set(0.0)
            vars_drop["percentage"].set("-%")
            vars_campaign["name"].set("...")
            vars_campaign["game"].set("...")
            vars_campaign["progress"].set(0.0)
            vars_campaign["percentage"].set("-%")
            self._update_time(0)
            return
        vars_drop["rewards"].set(drop.rewards_text())
        vars_drop["progress"].set(drop.progress)
        vars_drop["percentage"].set(f"{drop.progress:6.1%}")
        campaign = drop.campaign
        vars_campaign["name"].set(campaign.name)
        vars_campaign["game"].set(campaign.game.name)
        vars_campaign["progress"].set(campaign.progress)
        vars_campaign["percentage"].set(
            f"{campaign.progress:6.1%} ({campaign.claimed_drops}/{campaign.total_drops})"
        )
        if countdown:
            # restart our seconds update timer
            self.start_timer()
        elif subone:
            # display the current remaining time at 0 seconds (after substracting the minute)
            # this is because the watch loop will substract this minute
            # right after the first watch payload returns with a time update
            self._update_time(0)
        else:
            # display full time with no substracting
            self._update_time(60)


class ConsoleOutput:
    def __init__(self, manager: GUIManager, master: ttk.Widget):
        self._manager = manager
        frame = ttk.LabelFrame(
            master, text=_("gui", "output"), padding=(10, 8)
        )
        frame.grid(column=0, row=3, columnspan=3, sticky="nsew", pady=(0, 2))
        # tell master frame that the containing row can expand
        master.rowconfigure(3, weight=1)
        frame.rowconfigure(0, weight=1)  # let the frame expand
        frame.columnconfigure(0, weight=1)
        xscroll = ttk.Scrollbar(frame, orient="horizontal")
        yscroll = ttk.Scrollbar(frame, orient="vertical")
        self._text = tk.Text(
            frame,
            width=52,
            height=5,
            wrap="none",
            state="disabled",
            exportselection=False,
            borderwidth=0,
            highlightthickness=0,
            padx=10,
            pady=8,
            xscrollcommand=xscroll.set,
            yscrollcommand=yscroll.set,
        )
        xscroll.config(command=self._text.xview)
        yscroll.config(command=self._text.yview)
        self._text.grid(column=0, row=0, sticky="nsew")
        xscroll.grid(column=0, row=1, sticky="ew")
        yscroll.grid(column=1, row=0, sticky="ns")

    def print(self, message: str):
        stamp = datetime.now().strftime("%X")
        if '\n' in message:
            message = message.replace('\n', f"\n{stamp}: ")
        self._text.config(state="normal")
        self._text.insert("end", f"{stamp}: {message}\n")
        self._text.see("end")  # scroll to the newly added line
        self._text.config(state="disabled")

    def configure_theme(self, *, bg: str, fg: str, sel_bg: str, sel_fg: str):
        # Apply colors to the Tk Text widget used for console output
        self._text.config(
            bg=bg,
            fg=fg,
            insertbackground=fg,
            selectbackground=sel_bg,
            selectforeground=sel_fg,
            font=self._manager._fonts["monospaced"],
        )


class _Buttons(TypedDict):
    frame: ttk.Frame
    switch: ttk.Button


class ChannelList:
    def __init__(self, manager: GUIManager, master: ttk.Widget):
        self._manager = manager
        frame = ttk.LabelFrame(
            master, text=_("gui", "channels", "name"), padding=(10, 8)
        )
        frame.grid(column=2, row=1, rowspan=2, sticky="nsew", padx=(8, 0), pady=(0, 8))
        # tell master frame that the containing column can expand
        frame.rowconfigure(1, weight=1)
        frame.columnconfigure(0, weight=1)
        buttons_frame = ttk.Frame(frame)
        self._buttons: _Buttons = {
            "frame": buttons_frame,
            "switch": ttk.Button(
                buttons_frame,
                text=_("gui", "channels", "switch"),
                state="disabled",
                command=lambda: manager._twitch.request_channel_switch(),
                style="Primary.TButton",
            ),
        }
        buttons_frame.grid(column=0, row=0, columnspan=2, sticky="ew", pady=(0, 8))
        self._buttons["switch"].grid(column=0, row=0, sticky="ew")
        self._favorite_button = ttk.Button(
            buttons_frame, text=_("gui", "settings", "preferred_streamer", "use_selected"),
            state="disabled", command=self._use_selected_as_preferred,
            style="SettingsSmall.TButton",
        )
        self._favorite_button.grid(column=1, row=0, sticky="w", padx=(6, 0))
        self._favorite_label = ttk.Label(buttons_frame, style="Muted.TLabel")
        self._favorite_label.grid(column=0, row=1, columnspan=2, sticky="w", pady=(5, 0))
        self.display_preferred_streamers(get_preferred_streamers(manager._twitch.settings))
        scroll = ttk.Scrollbar(frame, orient="vertical")
        self._table = table = ttk.Treeview(
            frame,
            # Keep the log visible even in the minimum supported window.
            height=5,
            # columns definition is updated by _add_column
            yscrollcommand=scroll.set,
        )
        scroll.config(command=table.yview)
        table.grid(column=0, row=1, sticky="nsew")
        scroll.grid(column=1, row=1, sticky="ns")
        self._font = Font(frame, manager._style.lookup("Treeview", "font"))
        self._heading_font = Font(frame, manager._style.lookup("Treeview.Heading", "font"))
        self._const_width: set[str] = set()
        table.tag_configure("watching", background="#342047", foreground="#f4ecff")
        table.bind("<Button-1>", self._disable_column_resize)
        table.bind("<<TreeviewSelect>>", self._selected)
        self._add_column("#0", '', width=0)
        self._add_column(
            "channel", _("gui", "channels", "headings", "channel"), width=120, anchor='w'
        )
        self._add_column(
            "status",
            _("gui", "channels", "headings", "status"),
            width_template=[
                _("gui", "channels", "online"),
                _("gui", "channels", "pending"),
                _("gui", "channels", "offline"),
            ],
        )
        self._add_column("game", _("gui", "channels", "headings", "game"), width=70)
        self._add_column("drops", "🎁", width_template="✔")
        self._add_column(
            "viewers", _("gui", "channels", "headings", "viewers"), width_template="1234567"
        )
        self._add_column("acl_base", "📋", width_template="✔")
        self._channel_map: dict[str, Channel] = {}

    def _add_column(
        self,
        cid: str,
        name: str,
        *,
        anchor: tk._Anchor = "center",
        width: int | None = None,
        width_template: str | list[str] | None = None,
    ):
        table = self._table
        # NOTE: we don't do this for the icon column
        if cid != "#0":
            # we need to save the column settings and headings before modifying the columns...
            columns: tuple[str, ...] = table.cget("columns") or ()
            column_settings: dict[str, tuple[str, tk._Anchor, int, int, bool]] = {}
            for s_cid in columns:
                s_column = table.column(s_cid)
                assert s_column is not None
                s_heading = table.heading(s_cid)
                assert s_heading is not None
                column_settings[s_cid] = (
                    s_heading["text"],
                    s_heading["anchor"],
                    s_column["width"],
                    s_column["minwidth"],
                    s_column["stretch"],
                )
            # ..., then add the column
            table.config(columns=columns + (cid,))
            # ..., and then restore column settings and headings afterwards
            for s_cid, (s_name, s_anchor, s_width, s_minwidth, s_stretch) in column_settings.items():
                table.heading(s_cid, text=s_name, anchor=s_anchor)
                table.column(s_cid, minwidth=s_minwidth, width=s_width, stretch=s_stretch)
        # set heading and column settings for the new column
        if width_template is not None:
            if isinstance(width_template, str):
                width = max(self._measure(name, heading=True), self._measure(width_template))
            else:
                width = max(
                    self._measure(name, heading=True),
                    max((self._measure(template) for template in width_template), default=20),
                )
            self._const_width.add(cid)
        assert width is not None
        table.heading(cid, text=name, anchor=anchor)
        table.column(
            cid,
            minwidth=width,
            width=width,
            stretch=cid in {"channel", "game"},
        )

    def _disable_column_resize(self, event):
        if self._table.identify_region(event.x, event.y) == "separator":
            return "break"

    def _selected(self, event):
        state = "normal" if self._table.selection() else "disabled"
        self._buttons["switch"].config(state=state)
        self._favorite_button.config(state=state)

    def _use_selected_as_preferred(self) -> None:
        channel = self.get_selection()
        if channel is not None and not self._manager.settings.add_preferred_streamer(channel.login):
            self._manager.print(self._manager.settings._preferred_status.get())

    def display_preferred_streamers(self, logins: tuple[str, ...]) -> None:
        if logins:
            key = "selected" if len(logins) == 1 else "selected_many"
            self._favorite_label.config(
                text=_("gui", "settings", "preferred_streamer", key).format(
                    login=logins[0], remaining=len(logins) - 1
                )
            )
            self._favorite_label.grid()
        else:
            self._favorite_label.grid_remove()

    def configure_theme(self, *, watching_bg: str, watching_fg: str):
        self._font.configure(**dict(self._manager._fonts["default"].actual()))
        self._heading_font.configure(**dict(self._manager._fonts["tree_heading"].actual()))
        self._table.tag_configure(
            "watching", background=watching_bg, foreground=watching_fg
        )
        for column in self._table.cget("columns"):
            heading = self._table.heading(column, "text")
            if not heading:
                continue
            settings = self._table.column(column)
            minwidth = max(settings["minwidth"], self._measure(heading, heading=True))
            self._table.column(
                column,
                minwidth=minwidth,
                width=max(settings["width"], minwidth),
            )
        self._redraw()

    def _measure(self, text: str, *, heading: bool = False) -> int:
        # we need this because columns have 9-10 pixels of padding that cuts text off
        font = self._heading_font if heading else self._font
        padding = 18 if heading else 10
        return font.measure(text) + padding

    def _redraw(self):
        # this forces a redraw that recalculates widget width
        self._table.event_generate("<<ThemeChanged>>")

    def _adjust_width(self, column: str, value: str):
        # causes the column to expand if the value's width is greater than the current width
        if column in self._const_width:
            return
        value_width = self._measure(value)
        curr_width = self._table.column(column, "width")
        if value_width > curr_width:
            self._table.column(column, width=value_width)
            self._redraw()

    def shrink(self):
        # causes the columns to shrink back after long values have been removed from it
        columns = self._table.cget("columns")
        iids = self._table.get_children()
        for column in columns:
            if column in self._const_width:
                continue
            if iids:
                # table has at least one item
                width = max(self._measure(self._table.set(i, column)) for i in iids)
                self._table.column(column, width=width)
            else:
                # no items - use minwidth
                minwidth = self._table.column(column, "minwidth")
                self._table.column(column, width=minwidth)
        self._redraw()

    def _set(self, iid: str, column: str, value: str):
        self._table.set(iid, column, value)
        self._adjust_width(column, value)

    def _insert(self, iid: str, values: dict[str, str]):
        to_insert: list[str] = []
        for cid in self._table.cget("columns"):
            value = values[cid]
            to_insert.append(value)
            self._adjust_width(cid, value)
        self._table.insert(parent='', index="end", iid=iid, values=to_insert)

    def clear_watching(self):
        for iid in self._table.tag_has("watching"):
            self._table.item(iid, tags='')

    def set_watching(self, channel: Channel):
        self.clear_watching()
        iid = channel.iid
        self._table.item(iid, tags="watching")
        self._table.see(iid)

    def get_selection(self) -> Channel | None:
        if not self._channel_map:
            return None
        selection = self._table.selection()
        if not selection:
            return None
        return self._channel_map[selection[0]]

    def clear_selection(self):
        self._table.selection_set('')

    def clear(self):
        iids = self._table.get_children()
        self._table.delete(*iids)
        self._channel_map.clear()
        self.shrink()

    def display(self, channel: Channel, *, add: bool = False):
        iid = channel.iid
        if not add and iid not in self._channel_map:
            # the channel isn't on the list and we're not supposed to add it
            return
        # ACL-based
        acl_based = "✔" if channel.acl_based else "❌"
        # status
        if channel.online:
            status = _("gui", "channels", "online")
        elif channel.pending_online:
            status = _("gui", "channels", "pending")
        else:
            status = _("gui", "channels", "offline")
        # game
        game = str(channel.game or '')
        # drops
        drops = "✔" if channel.drops_enabled else "❌"
        # viewers
        viewers = ''
        if channel.viewers is not None:
            viewers = str(channel.viewers)
        if iid in self._channel_map:
            self._set(iid, "game", game)
            self._set(iid, "drops", drops)
            self._set(iid, "status", status)
            self._set(iid, "viewers", viewers)
            self._set(iid, "acl_base", acl_based)
        elif add:
            self._channel_map[iid] = channel
            self._insert(
                iid,
                {
                    "game": game,
                    "drops": drops,
                    "status": status,
                    "viewers": viewers,
                    "acl_base": acl_based,
                    "channel": channel.name,
                },
            )

    def remove(self, channel: Channel):
        iid = channel.iid
        del self._channel_map[iid]
        self._table.delete(iid)


if sys.platform == "win32":
    class _CheckedWindowsTrayIcon(pystray.Icon):
        def _show(self) -> None:
            # The pystray backend does not check the return from NIM_ADD.
            # Only report visibility after the Windows shell accepts this icon.
            self._assert_icon_handle()
            data = tray_win32.NOTIFYICONDATAW(
                cbSize=ctypes.sizeof(tray_win32.NOTIFYICONDATAW),
                hWnd=self._hwnd,
                hID=id(self),
                uFlags=tray_win32.NIF_MESSAGE | tray_win32.NIF_ICON | tray_win32.NIF_TIP,
                uCallbackMessage=tray_win32.WM_NOTIFY,
                hIcon=self._icon_handle,
                szTip=self.title,
            )
            if not tray_win32.Shell_NotifyIcon(tray_win32.NIM_ADD, data):
                raise OSError("Windows did not register the notification-area icon")


class TrayIcon:
    TITLE = APP_NAME

    def __init__(self, manager: GUIManager, master: ttk.Widget):
        self._manager = manager
        self.icon: pystray.Icon | None = None  # type: ignore[unused-ignore]
        self._minimize_pending = False
        self._starting = False
        self._start_deadline = 0.0
        self._start_timer: str | None = None
        self._icon_images: dict[str, Image_module.Image] = {
            "dropforge": Image_module.open(resource_path("icons/dropforge.ico")),
            "active": Image_module.open(resource_path("icons/dropforge-active.ico")),
            "idle": Image_module.open(resource_path("icons/dropforge-idle.ico")),
            "error": Image_module.open(resource_path("icons/dropforge-error.ico")),
            "maint": Image_module.open(resource_path("icons/dropforge-maint.ico")),
        }
        self._icon_state: str = "dropforge"
        self._button = ttk.Button(
            master,
            command=self.minimize,
            text=_("gui", "tray", "minimize"),
            style="Tray.TButton",
        )

        # Hides Tray button for macOS
        if sys.platform != "darwin":
            self._button.grid(column=0, row=0, sticky="ew")

    def __del__(self) -> None:
        self.stop()
        for icon_image in self._icon_images.values():
            icon_image.close()

    def _shorten(self, text: str, by_len: int, min_len: int) -> str:
        if (text_len := len(text)) <= min_len + 3 or by_len <= 0:
            # cannot shorten
            return text
        return text[:-min(by_len + 3, text_len - min_len)] + "..."

    def get_title(self, drop: TimedDrop | None) -> str:
        if drop is None:
            return self.TITLE
        campaign = drop.campaign
        title_parts: list[str] = [
            f"{self.TITLE}\n",
            f"{campaign.game.name}\n",
            drop.rewards_text(),
            f" {drop.progress:.1%} ({campaign.claimed_drops}/{campaign.total_drops})"
        ]
        min_len: int = 30
        max_len: int = 127
        missing_len = len(''.join(title_parts)) - max_len
        if missing_len > 0:
            # try shortening the reward text
            title_parts[2] = self._shorten(title_parts[2], missing_len, min_len)
            missing_len = len(''.join(title_parts)) - max_len
        if missing_len > 0:
            # try shortening the game name
            title_parts[1] = self._shorten(title_parts[1], missing_len, min_len)
            missing_len = len(''.join(title_parts)) - max_len
        if missing_len > 0:
            raise MinerException(f"Title couldn't be shortened: {''.join(title_parts)}")
        return ''.join(title_parts)

    def _start(self):
        loop = asyncio.get_running_loop()
        drop = self._manager.progress._drop

        # we need this because tray icon lives in a separate thread
        def bridge(func):
            return lambda: loop.call_soon_threadsafe(func)

        menu = pystray.Menu(
            pystray.MenuItem(_("gui", "tray", "show"), bridge(self.restore), default=True),
            pystray.MenuItem(_("gui", "tray", "hud"), bridge(self._manager.show_hud)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(_("gui", "tray", "quit"), bridge(self.quit)),
        )
        icon_type = _CheckedWindowsTrayIcon if sys.platform == "win32" else pystray.Icon
        self.icon = icon = icon_type(
            "dropforge", self._icon_images[self._icon_state], self.get_title(drop), menu
        )
        self._starting = True
        self._start_deadline = monotonic() + 4
        root = self._manager._root

        def setup(ready_icon):
            failed = False
            try:
                # The backend has initialized its native icon by the time setup runs.
                ready_icon.visible = True
            except Exception:
                failed = True
            loop.call_soon_threadsafe(self._on_tray_ready, ready_icon, failed)

        def finished(future):
            try:
                future.result()
            except asyncio.CancelledError:
                return
            except Exception:
                logger.exception("Notification area backend failed")
            if self.icon is icon:
                self.icon = None
                self._starting = False
                self._cancel_start_timer()
                if self._minimize_pending or root.state() == "withdrawn":
                    self._tray_unavailable()

        loop.run_in_executor(None, icon.run, setup).add_done_callback(finished)
        self._start_timer = root.after(4000, self._tray_start_timeout, icon)

    def _cancel_start_timer(self) -> None:
        if self._start_timer is not None:
            self._manager._root.after_cancel(self._start_timer)
            self._start_timer = None

    @property
    def minimized(self) -> bool:
        return self._minimize_pending or (
            self.icon is not None
            and self.icon.visible
            and self._manager._root.state() == "withdrawn"
        )

    def _tray_start_timeout(self, icon) -> None:
        self._start_timer = None
        if self.icon is icon and self._starting and self._minimize_pending:
            self._tray_unavailable()

    def _on_tray_ready(self, icon, failed: bool) -> None:
        if self.icon is not icon:
            icon.stop()
            return
        self._starting = False
        self._cancel_start_timer()
        if failed:
            if self._minimize_pending:
                self._tray_unavailable()
        elif self._minimize_pending:
            self._minimize_pending = False
            self._manager._root.withdraw()
        else:
            self._hide_icon()

    def _tray_unavailable(self) -> None:
        self._minimize_pending = False
        self._manager.print(_("gui", "close_window", "tray_unavailable"))
        self._manager._root.iconify()

    def _hide_icon(self) -> None:
        if self.icon is not None and self.icon.visible:
            try:
                self.icon.visible = False
            except Exception:
                logger.warning("Unable to hide the notification-area icon", exc_info=True)

    def stop(self):
        self._minimize_pending = False
        self._cancel_start_timer()
        if self.icon is not None:
            icon, self.icon = self.icon, None
            icon.stop()

    def quit(self):
        self._manager.close()

    def minimize(self):
        if sys.platform == "darwin" or self._minimize_pending:
            return
        self._minimize_pending = True
        try:
            if self.icon is None:
                self._start()
            elif self._starting:
                if monotonic() >= self._start_deadline:
                    self._tray_unavailable()
            else:
                self.icon.visible = True
                self._minimize_pending = False
                self._manager._root.withdraw()
        except Exception:
            logger.exception("Unable to minimize to the notification area")
            self._tray_unavailable()

    def restore(self):
        self._minimize_pending = False
        self._manager._show_window()
        self._hide_icon()

    def notify(
        self, message: str, title: str | None = None, duration: float = 10
    ) -> asyncio.Task[None] | None:
        # do nothing if the user disabled notifications
        if not self._manager._twitch.settings.tray_notifications:
            return None
        if self.icon is not None:
            icon = self.icon  # nonlocal scope bind

            async def notifier():
                icon.notify(message, title)
                await asyncio.sleep(duration)
                icon.remove_notification()

            return asyncio.create_task(notifier())
        return None

    def update_title(self, drop: TimedDrop | None):
        if self.icon is not None:
            self.icon.title = self.get_title(drop)

    def change_icon(self, state: str):
        if state not in self._icon_images:
            raise ValueError("Invalid icon state")
        self._icon_state = state
        if self.icon is not None:
            self.icon.icon = self._icon_images[state]


class Notebook:
    NAV_MARKS = ("◉", "◇", "⚙", "?", "✦")
    SHORTCUT_MODIFIER = "Command" if sys.platform == "darwin" else "Control"
    SHORTCUT_LABEL = "⌘" if sys.platform == "darwin" else "Ctrl"

    def __init__(self, manager: GUIManager, master: ttk.Widget):
        self._manager = manager
        self._current = -1
        self._pages: list[ttk.Widget] = []
        self._nav_buttons: list[ttk.Button] = []
        self._nav_labels: list[str] = []
        self._view_callbacks: list[abc.Callable[[tk.Event], Any]] = []
        self._search_actions: dict[int, abc.Callable[[], None]] = {}
        self._search_default: int | None = None
        self._suite_links = []
        self._suite_icons = {}
        manager._root.bind(f"<{self.SHORTCUT_MODIFIER}-Key-f>", self._find)

        shell = ttk.Frame(master, style="AppShell.TFrame")
        shell.grid(column=0, row=0, sticky="nsew")
        shell.rowconfigure(0, weight=1)
        shell.columnconfigure(1, weight=1)
        master.rowconfigure(0, weight=1)
        master.columnconfigure(0, weight=1)

        self.sidebar = ttk.Frame(shell, style="Sidebar.TFrame", padding=(14, 18))
        self.sidebar.grid(column=0, row=0, sticky="ns")
        self.sidebar.configure(width=210)
        self.sidebar.grid_propagate(False)
        self.sidebar.columnconfigure(0, weight=1)
        self.sidebar.rowconfigure(3, weight=1)

        brand = ttk.Frame(self.sidebar, style="Sidebar.TFrame")
        brand.grid(column=0, row=0, sticky="ew", pady=(0, 22))
        brand_art = Image_module.open(resource_path("icons/dropforge-mark.png")).convert("RGBA")
        brand_art.thumbnail((56, 56), Image_module.Resampling.LANCZOS)
        self._brand_image = PhotoImage(master=brand, image=brand_art)
        ttk.Label(brand, image=self._brand_image, style="BrandIcon.TLabel").grid(
            column=0, row=0, rowspan=2, sticky="w", padx=(0, 10)
        )
        ttk.Label(brand, text=APP_NAME, style="Brand.TLabel").grid(
            column=1, row=0, sticky="sw"
        )
        ttk.Label(brand, text=__version__, style="BrandCaption.TLabel").grid(
            column=1, row=1, sticky="nw", pady=(2, 0)
        )

        ttk.Separator(self.sidebar, orient="horizontal").grid(
            column=0, row=1, sticky="ew", pady=(0, 18)
        )
        self._nav_host = ttk.Frame(self.sidebar, style="Sidebar.TFrame")
        self._nav_host.grid(column=0, row=2, sticky="new")
        self._nav_host.columnconfigure(0, weight=1)

        self.tray_slot = ttk.Frame(self.sidebar, style="Sidebar.TFrame")
        self.tray_slot.grid(column=0, row=4, sticky="ew", pady=(0, 12))
        self.tray_slot.columnconfigure(0, weight=1)
        ttk.Label(
            self.sidebar,
            text=f"{self.SHORTCUT_LABEL}+F  ·  {_('gui', 'inventory', 'search')}",
            style="SidebarFoot.TLabel",
        ).grid(column=0, row=5, sticky="w")

        self.page_host = ttk.Frame(shell, style="Content.TFrame", padding=(14, 10, 8, 8))
        self.page_host.grid(column=1, row=0, sticky="nsew")
        self.page_host.rowconfigure(0, weight=1)
        self.page_host.columnconfigure(0, weight=1)

    def add_tab(
        self, widget: ttk.Widget, *, name: str, search: abc.Callable[[], None] | None = None, **kwargs
    ):
        sticky = kwargs.pop("sticky", "nsew")
        kwargs.pop("text", None)
        index = len(self._pages)
        self._pages.append(widget)
        self._nav_labels.append(name)
        if search is not None:
            self._search_actions[index] = search
        if index < 9:
            self._manager._root.bind(
                f"<{self.SHORTCUT_MODIFIER}-Key-{index + 1}>",
                partial(self._select_by_key, index),
            )
        widget.grid(column=0, row=0, sticky=sticky, **kwargs)
        button = ttk.Button(
            self._nav_host,
            text=f"{self.NAV_MARKS[index % len(self.NAV_MARKS)]}   {name}",
            style="Nav.TButton",
            command=partial(self.select_tab, index),
        )
        button.grid(column=0, row=index, sticky="ew", pady=3)
        self._nav_buttons.append(button)
        if self._current == -1:
            self.select_tab(index)
        else:
            widget.grid_remove()

    def _select_by_key(self, index: int, _event: tk.Event) -> str:
        self.select_tab(index)
        return "break"

    def _find(self, _event: tk.Event) -> str:
        if self._search_actions:
            index = self._current
            if index not in self._search_actions:
                index = self._search_default if self._search_default is not None else next(iter(self._search_actions))
                self.select_tab(index)
            self._search_actions[index]()
        return "break"

    def select_tab(self, index: int) -> None:
        if not 0 <= index < len(self._pages):
            return
        if self._current == index:
            self._manager._root.focus_set()
            return
        for page in self._pages:
            page.grid_remove()
        self._pages[index].grid()
        self._pages[index].tkraise()
        self._current = index
        self.sync_navigation()
        for button_index, button in enumerate(self._nav_buttons):
            button.configure(style="NavActive.TButton" if button_index == index else "Nav.TButton")
        self._manager._root.focus_set()
        event = tk.Event()
        for callback in tuple(self._view_callbacks):
            callback(event)

    def install_suite_links(self, routes, *, search_default):
        # Page indices used by existing shortcuts/dialogs remain unchanged.
        for button in self._nav_buttons:
            button.grid_remove()
        self._search_default = search_default
        for row, (key, label, index, section, command) in enumerate(routes):
            button = ttk.Button(self._nav_host, text=label, command=command, compound="left",
                                style="SuiteNav.TButton")
            button.grid(row=row, column=0, sticky="ew", pady=(0, 2))
            self._suite_links.append((key, index, section, button))
        self._make_suite_icons(NIGHT)
        self._connection = ttk.Label(self.sidebar, style="SuiteNavText.TLabel")
        self._connection.grid(row=6, column=0, sticky="w", pady=(9, 0))
        self.sync_navigation()

    def _make_suite_icons(self, palette):
        icons = {}
        for key, _index, _section, _button in self._suite_links:
            icons[key] = (
                navigation_icon(self._nav_host, key, palette["muted"]),
                navigation_icon(self._nav_host, key, "#FFFFFF"),
            )
        # Keep the previous photos alive until every widget points at a new one.
        prior = self._suite_icons
        self._suite_icons = icons
        self.sync_navigation()

    def sync_navigation(self):
        if not self._suite_links:
            return
        active_section = getattr(getattr(self._manager, "settings", None), "_active_section", None)
        for key, index, section, button in self._suite_links:
            is_selected = self._current in index and (section is None or section==active_section)
            button.configure(style="SuiteNavActive.TButton" if is_selected else "SuiteNav.TButton",
                             image=self._suite_icons[key][int(is_selected)])

    def show_connection(self, connected):
        label = getattr(self, "_connection", None)
        if label is not None:
            label.configure(text=suite_locale("●  Twitch conectada", "●  Twitch connected") if connected
                            else suite_locale("○  Twitch desconectada", "○  Twitch disconnected"),
                            style="SuiteNavGood.TLabel" if connected else "SuiteNavText.TLabel")

    def current_tab(self) -> int:
        return self._current

    def add_view_event(self, callback: abc.Callable[[tk.Event[ttk.Notebook]], Any]):
        self._view_callbacks.append(callback)


class CampaignDisplay(TypedDict):
    frame: ttk.Frame
    status: ttk.Label
    priority_button: ttk.Button
    art: NotRequired[PhotoImage]


class CampaignAgendaDialog:
    PERIODS = (1, 7, 30)
    EVENT_FILTERS = (None, "starts", "ends")
    COLUMNS = ("time", "event", "game", "campaign", "reward")

    def __init__(
        self,
        parent: tk.Misc,
        campaigns: abc.Callable[[], abc.Iterable[DropsCampaign]],
        view_campaign: abc.Callable[[DropsCampaign], None],
    ):
        self._campaigns = campaigns
        self._view_campaign = view_campaign
        self._events: dict[str, CampaignAgendaEvent] = {}
        self._pending_refresh: str | None = None
        self.window = window = tk.Toplevel(parent)
        text = self._text
        window.title(text("title"))
        window.transient(parent)
        window.geometry("860x480")
        window.minsize(650, 385)
        window.columnconfigure(0, weight=1)
        window.rowconfigure(0, weight=1)

        content = ttk.Frame(window, padding=16)
        content.grid(sticky="nsew")
        content.columnconfigure(0, weight=1)
        content.rowconfigure(2, weight=1)
        intro = ttk.Label(content, text=text("intro"), style="Muted.TLabel", justify="left")
        intro.grid(row=0, sticky="ew", pady=(0, 12))
        intro.bind("<Configure>", lambda event: intro.configure(wraplength=event.width))

        filters = ttk.Frame(content)
        filters.grid(row=1, sticky="ew", pady=(0, 8))
        filters.columnconfigure(3, weight=1)
        ttk.Label(filters, text=text("period")).grid(column=0, row=0, padx=(0, 6))
        self.period = ttk.Combobox(
            filters,
            values=tuple(text(f"period_{key}") for key in ("today", "7", "30")),
            state="readonly",
            width=18,
        )
        self.period.grid(column=1, row=0, sticky="w", padx=(0, 10))
        self.period.current(1)
        self.event_filter = ttk.Combobox(
            filters,
            values=tuple(text(f"event_{key}") for key in ("all", "starts", "ends")),
            state="readonly",
            width=17,
        )
        self.event_filter.grid(column=2, row=0, sticky="w")
        self.event_filter.current(0)
        for combo in (self.period, self.event_filter):
            combo.bind("<<ComboboxSelected>>", self._on_filter_changed)
        self._summary = ttk.Label(filters, style="Muted.TLabel")
        self._summary.grid(column=3, row=0, sticky="e", padx=(8, 0))

        table_frame = ttk.Frame(content)
        table_frame.grid(row=2, sticky="nsew")
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        scroll = ttk.Scrollbar(table_frame, orient="vertical")
        self.table = ttk.Treeview(
            table_frame,
            columns=self.COLUMNS,
            show="headings",
            selectmode="browse",
            yscrollcommand=scroll.set,
        )
        scroll.config(command=self.table.yview)
        self.table.grid(column=0, row=0, sticky="nsew")
        scroll.grid(column=1, row=0, sticky="ns")
        for column, width, minimum, stretch in (
            ("time", 145, 145, False),
            ("event", 99, 99, False),
            ("game", 142, 100, True),
            ("campaign", 222, 110, True),
            ("reward", 190, 120, True),
        ):
            self.table.heading(column, text=text(f"column_{column}"), anchor="w")
            self.table.column(column, width=width, minwidth=minimum, stretch=stretch, anchor="w")

        self._details = ttk.Label(content, style="Muted.TLabel", justify="left")
        self._details.grid(row=3, sticky="ew", pady=(7, 0))
        self._details.bind(
            "<Configure>", lambda event: self._details.configure(wraplength=event.width)
        )
        actions = ttk.Frame(content)
        actions.grid(row=4, sticky="ew", pady=(10, 0))
        actions.columnconfigure(0, weight=1)
        self._feedback = ttk.Label(actions, style="Muted.TLabel")
        self._feedback.grid(column=0, row=0, sticky="w")
        self.export_button = ttk.Button(
            actions, text=text("export"), command=self._export_calendar
        )
        self.export_button.grid(column=1, row=0, padx=(0, 6))
        self.view_button = ttk.Button(
            actions, text=text("view"), command=self._open_selected, style="Primary.TButton"
        )
        self.view_button.grid(column=2, row=0, padx=(0, 6))
        ttk.Button(actions, text=text("close"), command=window.destroy).grid(column=3, row=0)

        self.table.bind("<<TreeviewSelect>>", self._update_selection)
        self.table.bind("<Double-1>", self._on_double_click)
        self.table.bind("<Return>", self._open_selected)
        window.bind("<Escape>", self._on_escape)
        window.bind("<Destroy>", self._on_destroy)
        self.refresh()
        self.table.focus_set()

    @staticmethod
    def _text(key: str) -> str:
        return _("gui", "inventory", "agenda", key)

    def schedule_refresh(self) -> None:
        if self._pending_refresh is None:
            self._pending_refresh = self.window.after_idle(self._refresh_pending)

    def _refresh_pending(self) -> None:
        self._pending_refresh = None
        self.refresh()

    def _on_filter_changed(self, _event: tk.Event) -> None:
        self._feedback.configure(text="")
        self.refresh()

    def refresh(self) -> None:
        kind = self.EVENT_FILTERS[self.event_filter.current()]
        days = self.PERIODS[self.period.current()]
        events = {
            f"{id(event.campaign)}:{id(event.drop)}:{event.kind}": event
            for event in build_campaign_agenda(
                self._campaigns(), now=datetime.now(timezone.utc), days=days
            )
            if kind is None or kind == event.kind
        }
        text = self._text
        self._summary.configure(text=text("count").format(count=len(events)))
        self.export_button.configure(state="normal" if events else "disabled")
        if self._events != events:
            previous_selection = self.table.selection()
            scroll_position = self.table.yview()[0]
            self._events = events
            self.table.delete(*self.table.get_children())
            for item, event in events.items():
                self.table.insert(
                    "", "end", iid=item, values=(
                        event.when.astimezone().strftime("%d/%m/%Y %H:%M"),
                        text(f"event_{event.kind}"),
                        event.campaign.game.name,
                        event.campaign.name,
                        self._reward(event),
                    ),
                )
            if previous_selection and previous_selection[0] in events:
                self.table.selection_set(previous_selection[0])
                self.table.focus(previous_selection[0])
            self.table.yview_moveto(scroll_position)
        self._update_selection()

    def _export_calendar(self) -> None:
        self.refresh()
        events = tuple(self._events.values())
        if not events:
            return
        text = self._text
        target = filedialog.asksaveasfilename(
            parent=self.window,
            title=text("export_title"),
            initialfile=text("export_filename"),
            defaultextension=".ics",
            filetypes=(("iCalendar", "*.ics"),),
        )
        if not target:
            return
        data = serialize_campaign_calendar(
            events,
            stamp=datetime.now(timezone.utc),
            event_label=lambda kind: text(f"event_{kind}"),
        )
        try:
            Path(target).write_bytes(data)
        except OSError:
            logger.exception("Unable to export the campaign agenda")
            self._feedback.configure(text=text("export_failed"))
        else:
            self._feedback.configure(text=text("exported").format(count=len(events)))

    def _reward(self, event: CampaignAgendaEvent) -> str:
        if event.drop is None:
            return self._text("all_rewards")
        return event.drop.rewards_text() or event.drop.name

    def _selected(self) -> CampaignAgendaEvent | None:
        selection = self.table.selection()
        return self._events.get(selection[0]) if selection else None

    def _update_selection(self, _event: tk.Event | None = None) -> None:
        event = self._selected()
        self.view_button.configure(state="normal" if event else "disabled")
        if event:
            detail = f"{event.campaign.game.name}  ·  {event.campaign.name}  ·  {self._reward(event)}"
        else:
            detail = "" if self._events else self._text("empty")
        self._details.configure(text=detail)

    def _open_selected(self, _event: tk.Event | None = None) -> str:
        event = self._selected()
        if event:
            self._view_campaign(event.campaign)
            self.window.destroy()
        return "break"

    def _on_double_click(self, event: tk.Event) -> str | None:
        row = self.table.identify_row(event.y)
        if row:
            self.table.selection_set(row)
            return self._open_selected()
        return None

    def _on_escape(self, _event: tk.Event) -> str:
        self.window.destroy()
        return "break"

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget == self.window and self._pending_refresh is not None:
            self.window.after_cancel(self._pending_refresh)
            self._pending_refresh = None


class InventoryOverview:
    def __init__(self, manager: GUIManager, master: ttk.Widget):
        self._manager = manager
        self._cache: ImageCache = manager._cache
        self._settings: Settings = manager._twitch.settings
        self._agenda: CampaignAgendaDialog | None = None
        self._filters = {
            "not_linked": IntVar(
                master, self._settings.priority_mode is PriorityMode.PRIORITY_ONLY
            ),
            "upcoming": IntVar(master, 1),
            "expired": IntVar(master, 0),
            "excluded": IntVar(master, 0),
            "finished": IntVar(master, 0),
        }
        self._search_var = StringVar(master)
        manager.tabs.add_view_event(self._on_tab_switched)
        # Filtering options
        filter_frame = ttk.LabelFrame(
            master, text=_("gui", "inventory", "filter", "name"), padding=(4, 0, 4, 4)
        )
        LABEL_SPACING = 20
        filter_frame.grid(column=0, row=0, columnspan=2, sticky="nsew")
        ttk.Label(
            filter_frame, text=_("gui", "inventory", "filter", "show"), padding=(0, 0, 10, 0)
        ).grid(column=0, row=0)
        icolumn = 0
        ttk.Checkbutton(
            filter_frame, variable=self._filters["not_linked"], command=self.refresh
        ).grid(column=(icolumn := icolumn + 1), row=0)
        ttk.Label(
            filter_frame,
            text=_("gui", "inventory", "filter", "not_linked"),
            padding=(0, 0, LABEL_SPACING, 0),
        ).grid(column=(icolumn := icolumn + 1), row=0)
        ttk.Checkbutton(
            filter_frame, variable=self._filters["upcoming"], command=self.refresh
        ).grid(column=(icolumn := icolumn + 1), row=0)
        ttk.Label(
            filter_frame,
            text=_("gui", "inventory", "filter", "upcoming"),
            padding=(0, 0, LABEL_SPACING, 0),
        ).grid(column=(icolumn := icolumn + 1), row=0)
        ttk.Checkbutton(
            filter_frame, variable=self._filters["expired"], command=self.refresh
        ).grid(column=(icolumn := icolumn + 1), row=0)
        ttk.Label(
            filter_frame,
            text=_("gui", "inventory", "filter", "expired"),
            padding=(0, 0, LABEL_SPACING, 0),
        ).grid(column=(icolumn := icolumn + 1), row=0)
        ttk.Checkbutton(
            filter_frame, variable=self._filters["excluded"], command=self.refresh
        ).grid(column=(icolumn := icolumn + 1), row=0)
        ttk.Label(
            filter_frame,
            text=_("gui", "inventory", "filter", "excluded"),
            padding=(0, 0, LABEL_SPACING, 0),
        ).grid(column=(icolumn := icolumn + 1), row=0)
        ttk.Checkbutton(
            filter_frame, variable=self._filters["finished"], command=self.refresh
        ).grid(column=(icolumn := icolumn + 1), row=0)
        ttk.Label(
            filter_frame,
            text=_("gui", "inventory", "filter", "finished"),
            padding=(0, 0, LABEL_SPACING, 0),
        ).grid(column=(icolumn := icolumn + 1), row=0)
        ttk.Button(
            filter_frame, text=_("gui", "inventory", "filter", "refresh"), command=self.refresh
        ).grid(column=(icolumn := icolumn + 1), row=0)
        search_frame = ttk.Frame(master)
        search_frame.grid(column=0, row=1, columnspan=2, sticky="ew", pady=(7, 5))
        search_frame.columnconfigure(1, weight=1)
        ttk.Label(search_frame, text=_("gui", "inventory", "search")).grid(
            column=0, row=0, sticky="w", padx=(2, 8)
        )
        self._search_entry = ttk.Entry(
            search_frame,
            textvariable=self._search_var,
            width=32,
        )
        self._search_entry.grid(column=1, row=0, sticky="ew")
        self._search_entry.bind("<Escape>", self._clear_search)
        self._search_var.trace_add("write", lambda *_: self.refresh())
        ttk.Button(
            search_frame,
            text="×",
            width=3,
            command=lambda: self._search_var.set(""),
        ).grid(column=2, row=0, padx=6)
        self._count_label = ttk.Label(
            search_frame,
            text=_("gui", "inventory", "visible_count").format(visible=0, total=0),
            style="Muted.TLabel",
        )
        self._count_label.grid(column=3, row=0, sticky="e", padx=(8, 2))
        radar = ttk.LabelFrame(
            master,
            text=_("gui", "inventory", "radar", "title"),
            padding=(8, 6),
        )
        self._radar_frame = radar
        radar.grid(column=0, row=2, columnspan=2, sticky="ew", pady=(3, 7))
        radar.columnconfigure(0, weight=1)
        radar_header = ttk.Frame(radar)
        radar_header.grid(column=0, row=0, sticky="ew", pady=(0, 5))
        radar_header.columnconfigure(0, weight=1)
        self._radar_summary = ttk.Label(radar_header, style="Muted.TLabel")
        self._radar_summary.grid(column=0, row=0, sticky="w")
        duration_keys = (30, 60, 90, 120, 180, 240)
        self._session_values = {
            _("gui", "inventory", "radar", f"duration_{minutes}"): minutes
            for minutes in duration_keys
        }
        default_session = _("gui", "inventory", "radar", "duration_60")
        self._session_duration = StringVar(master, value=default_session)
        ttk.Label(
            radar_header,
            text=_("gui", "inventory", "radar", "session"),
            style="Muted.TLabel",
        ).grid(column=1, row=0, sticky="e", padx=(8, 5))
        session_combo = ttk.Combobox(
            radar_header,
            textvariable=self._session_duration,
            values=tuple(self._session_values),
            state="readonly",
            width=9,
        )
        session_combo.grid(column=2, row=0, sticky="e")
        session_combo.bind(
            "<<ComboboxSelected>>", lambda _event: self._update_deadline_radar()
        )
        ttk.Button(
            radar_header,
            text=_("gui", "inventory", "agenda", "button"),
            command=self._open_agenda,
        ).grid(column=3, row=0, sticky="e", padx=(8, 0))
        self._radar_cards = ttk.Frame(radar)
        self._radar_cards.grid(column=0, row=1, sticky="ew")
        for column in range(3):
            self._radar_cards.columnconfigure(column, weight=1, uniform="deadline-card")
        # Inventory view
        self._canvas = tk.Canvas(master, scrollregion=(0, 0, 0, 0))
        self._canvas.grid(column=0, row=3, sticky="nsew")
        master.rowconfigure(3, weight=1)
        master.columnconfigure(0, weight=1)
        xscroll = ttk.Scrollbar(master, orient="horizontal", command=self._canvas.xview)
        xscroll.grid(column=0, row=4, sticky="ew")
        yscroll = ttk.Scrollbar(master, orient="vertical", command=self._canvas.yview)
        yscroll.grid(column=1, row=3, sticky="ns")
        self._canvas.configure(xscrollcommand=xscroll.set, yscrollcommand=yscroll.set)
        self._canvas.bind("<Configure>", self._canvas_update)
        self._main_frame = ttk.Frame(self._canvas)
        self._canvas.bind(
            "<Enter>", lambda e: self._canvas.bind_all("<MouseWheel>", self._on_mousewheel)
        )
        self._canvas.bind("<Leave>", lambda e: self._canvas.unbind_all("<MouseWheel>"))
        self._canvas.create_window(0, 0, anchor="nw", window=self._main_frame)
        self._campaigns: dict[DropsCampaign, CampaignDisplay] = {}
        self._drops: dict[str, ttk.Label] = {}
        self._reward_art: dict[str, PhotoImage] = {}
        self._deadline_candidates: list[DeadlineCandidate] = []
        self._update_deadline_radar()
        self._radar_timer = master.after(60_000, self._refresh_deadline_radar_clock)
        master.bind("<Destroy>",lambda event: self._stop_radar_timer(master)
                    if event.widget is master else None,add="+")

    def _stop_radar_timer(self, master):
        if self._radar_timer is not None:
            master.after_cancel(self._radar_timer)
            self._radar_timer=None

    def configure_theme(self, *, bg: str):
        # Canvas background needs manual control
        self._canvas.configure(bg=bg)

    def _update_visibility(self, campaign: DropsCampaign):
        # True if the campaign is supposed to show, False makes it hidden.
        frame = self._campaigns[campaign]["frame"]
        not_linked = bool(self._filters["not_linked"].get())
        expired = bool(self._filters["expired"].get())
        excluded = bool(self._filters["excluded"].get())
        upcoming = bool(self._filters["upcoming"].get())
        finished = bool(self._filters["finished"].get())
        priority_only = self._settings.priority_mode is PriorityMode.PRIORITY_ONLY
        search_query = self._search_var.get()
        if (
            campaign_matches_search(campaign, search_query)
            and campaign.required_minutes > 0  # don't show sub-only campaigns
            and (not_linked or campaign.eligible)
            and (campaign.active or upcoming and campaign.upcoming or expired and campaign.expired)
            and passes_game_filter(
                campaign.game.name,
                query=search_query,
                priority_games=self._settings.priority,
                excluded_games=self._settings.exclude,
                priority_only=priority_only,
                show_excluded=excluded,
            )
            and (finished or not campaign.finished)
        ):
            frame.grid()
        else:
            frame.grid_remove()

    def _clear_search(self, _event: tk.Event) -> str:
        self._search_var.set("")
        return "break"

    def focus_search(self) -> None:
        self._search_entry.focus_set()
        self._search_entry.selection_range(0, "end")

    def _on_tab_switched(self, event: tk.Event[ttk.Notebook]) -> None:
        if self._manager.tabs.current_tab() == 1:
            # refresh only if we're switching to the tab
            self.refresh()

    def get_status(self, campaign: DropsCampaign) -> tuple[str, str]:
        if campaign.active:
            status_text: str = _("gui", "inventory", "status", "active")
            status_color: str = "green"
        elif campaign.upcoming:
            status_text = _("gui", "inventory", "status", "upcoming")
            status_color = "goldenrod"
        else:
            status_text = _("gui", "inventory", "status", "expired")
            status_color = "red"
        return (status_text, status_color)

    def refresh(self):
        for campaign in self._campaigns:
            # status
            status_label = self._campaigns[campaign]["status"]
            status_text, status_color = self.get_status(campaign)
            status_label.config(text=status_text, foreground=status_color)
            priority_button = self._campaigns[campaign]["priority_button"]
            priority_button.configure(**self._priority_button_options(campaign.game.name))
            # visibility
            self._update_visibility(campaign)
        self._update_deadline_radar()
        self._update_visible_count()
        self._canvas_update()

    def _update_visible_count(self) -> None:
        visible = sum(
            bool(display["frame"].winfo_manager()) for display in self._campaigns.values()
        )
        self._count_label.config(
            text=_("gui", "inventory", "visible_count").format(
                visible=visible,
                total=len(self._campaigns),
            )
        )

    @staticmethod
    def _format_minutes(minutes: int) -> str:
        minutes = max(0, minutes)
        days, remainder = divmod(minutes, 24 * 60)
        hours, minutes = divmod(remainder, 60)
        if days:
            return f"{days}d {hours}h"
        if hours:
            return f"{hours}h {minutes:02}m"
        return f"{minutes}m"

    def _refresh_deadline_radar_clock(self) -> None:
        try:
            if not self._radar_cards.winfo_exists():
                return
            self._update_deadline_radar()
            self._schedule_agenda_refresh()
            self._radar_timer = self._radar_cards.after(
                60_000, self._refresh_deadline_radar_clock
            )
        except tk.TclError:
            return

    def _update_deadline_radar(self) -> None:
        candidates = rank_deadline_candidates(
            self._campaigns,
            excluded_games=self._settings.exclude,
            limit=None,
        )
        self._deadline_candidates = candidates
        session_minutes = self._session_values.get(self._session_duration.get(), 60)
        session_candidates = rank_for_session(candidates, session_minutes)
        self._session_recommendations = session_candidates
        for child in self._radar_cards.winfo_children():
            child.destroy()

        shown = session_candidates[:3]
        self._radar_summary.config(
            text=(
                _("gui", "inventory", "radar", "summary").format(
                    shown=len(shown),
                    total=len(candidates),
                    session=self._format_minutes(session_minutes),
                )
                if candidates
                else ""
            )
        )
        if not shown:
            ttk.Label(
                self._radar_cards,
                text=_("gui", "inventory", "radar", "empty"),
                style="Muted.TLabel",
            ).grid(column=0, row=0, sticky="w", padx=4, pady=(3, 6))
            return

        for column, recommendation in enumerate(shown):
            self._add_deadline_card(recommendation, column)

    def _add_deadline_card(
        self, recommendation: SessionRecommendation, column: int
    ) -> None:
        candidate = recommendation.candidate
        campaign = candidate.campaign
        game_name = campaign.game.name
        card = ttk.Frame(
            self._radar_cards,
            style="Card.TFrame",
            padding=(9, 7),
            relief="solid",
            borderwidth=1,
        )
        card.grid(column=column, row=0, sticky="nsew", padx=3, pady=2)
        card.columnconfigure(0, weight=1)
        ttk.Label(
            card,
            text=game_name,
            style="Section.TLabel",
            anchor="w",
        ).grid(column=0, row=0, sticky="ew")
        ttk.Label(
            card,
            text=campaign.name,
            style="Value.TLabel",
            anchor="w",
            wraplength=260,
        ).grid(column=0, row=1, sticky="ew", pady=(1, 0))
        ttk.Label(
            card,
            text=candidate.drop.rewards_text(),
            style="Muted.TLabel",
            anchor="w",
            wraplength=260,
        ).grid(column=0, row=2, sticky="ew", pady=(1, 4))

        now = datetime.now(timezone.utc)
        starts_in = max(0, int((candidate.drop.starts_at - now).total_seconds() // 60))
        if starts_in:
            deadline_text = _("gui", "inventory", "radar", "starts").format(
                time=self._format_minutes(starts_in)
            )
        else:
            deadline_text = _("gui", "inventory", "radar", "deadline").format(
                time=self._format_minutes(candidate.available_minutes)
            )
        ttk.Label(
            card,
            text=deadline_text,
            style="Value.TLabel",
            anchor="w",
        ).grid(column=0, row=3, sticky="ew", pady=(2, 0))
        ttk.Label(
            card,
            text=_("gui", "inventory", "radar", "effort").format(
                time=self._format_minutes(candidate.required_minutes)
            ),
            style="Muted.TLabel",
            anchor="w",
        ).grid(column=0, row=4, sticky="ew")

        session_minutes = self._session_values.get(self._session_duration.get(), 60)
        if recommendation.fits_session:
            spare_minutes = min(
                session_minutes - candidate.required_minutes,
                candidate.available_minutes - candidate.required_minutes,
            )
            session_text = _("gui", "inventory", "radar", "session_fits").format(
                session=self._format_minutes(session_minutes),
                time=self._format_minutes(spare_minutes),
            )
            session_style = "green.TLabel"
        else:
            session_text = _("gui", "inventory", "radar", "session_shortfall").format(
                time=self._format_minutes(recommendation.difference_minutes)
            )
            session_style = "yellow.TLabel"
        ttk.Label(
            card,
            text=session_text,
            style=session_style,
            anchor="w",
            wraplength=260,
        ).grid(column=0, row=5, sticky="ew", pady=(2, 0))

        if candidate.margin_ratio < 1:
            margin_key, margin_style = "risk", "red.TLabel"
        elif candidate.margin_ratio < 2:
            margin_key, margin_style = "tight", "yellow.TLabel"
        else:
            margin_key, margin_style = "safe", "green.TLabel"
        ttk.Label(
            card,
            text=_("gui", "inventory", "radar", margin_key).format(
                ratio=f"{candidate.margin_ratio:.1f}"
            ),
            style=margin_style,
            anchor="w",
        ).grid(column=0, row=6, sticky="ew", pady=(2, 5))

        actions = ttk.Frame(card, style="Card.TFrame")
        actions.grid(column=0, row=7, sticky="ew")
        actions.columnconfigure(0, weight=1)
        actions.columnconfigure(1, weight=1)
        ttk.Button(
            actions,
            command=partial(self._toggle_game_priority, game_name),
            **self._priority_button_options(game_name),
        ).grid(column=0, row=0, sticky="ew", padx=(0, 3))
        ttk.Button(
            actions,
            text=_("gui", "inventory", "radar", "focus"),
            command=lambda campaign=campaign: self._focus_campaign(campaign),
        ).grid(column=1, row=0, sticky="ew", padx=(3, 0))

    def _open_agenda(self) -> None:
        if self._agenda is not None and self._agenda.window.winfo_exists():
            self._agenda.window.lift()
            self._agenda.table.focus_set()
        else:
            self._agenda = CampaignAgendaDialog(
                self._canvas.winfo_toplevel(), self._campaigns.keys, self._reveal_agenda_campaign
            )

    def _schedule_agenda_refresh(self) -> None:
        if self._agenda is not None and self._agenda.window.winfo_exists():
            self._agenda.schedule_refresh()

    def _reveal_agenda_campaign(self, campaign: DropsCampaign) -> None:
        if campaign not in self._campaigns:
            return
        if not campaign.eligible:
            self._filters["not_linked"].set(1)
        if campaign.upcoming:
            self._filters["upcoming"].set(1)
        if campaign.game.name in self._settings.exclude:
            self._filters["excluded"].set(1)
        self._focus_campaign(campaign)

    def _focus_campaign(self, campaign: DropsCampaign) -> None:
        display = self._campaigns.get(campaign)
        if display is None:
            return
        self._search_var.set(campaign.name)
        self._canvas.update_idletasks()
        frame = display["frame"]
        bounds = self._canvas.bbox("all")
        if frame.winfo_manager() and bounds and bounds[3] > 0:
            self._canvas.yview_moveto(max(0.0, frame.winfo_y() / bounds[3]))

    def _canvas_update(self, event: tk.Event[tk.Canvas] | None = None):
        self._canvas.update_idletasks()
        self._canvas.configure(scrollregion=self._canvas.bbox("all"))

    def _on_mousewheel(self, event: tk.Event[tk.Misc]):
        delta = -1 if event.delta > 0 else 1
        state: int = event.state if isinstance(event.state, int) else 0
        if state & 1:
            scroll = self._canvas.xview_scroll
        else:
            scroll = self._canvas.yview_scroll
        scroll(delta, "units")

    async def add_campaign(self, campaign: DropsCampaign) -> None:
        campaign_frame = ttk.Frame(
            self._main_frame,
            style="Card.TFrame",
            relief="solid",
            borderwidth=1,
            padding=10,
        )
        campaign_frame.grid(column=0, row=len(self._campaigns), sticky="nsew", padx=2, pady=5)
        campaign_frame.rowconfigure(4, weight=1)
        campaign_frame.columnconfigure(1, weight=1)
        campaign_frame.columnconfigure(3, weight=10000)
        # Name
        ttk.Label(
            campaign_frame, text=campaign.name, takefocus=False, width=45
        ).grid(column=0, row=0, columnspan=2, sticky="w")
        # Status
        status_text, status_color = self.get_status(campaign)
        status_label = ttk.Label(
            campaign_frame, text=status_text, takefocus=False, foreground=status_color
        )
        status_row = ttk.Frame(campaign_frame)
        status_row.grid(column=1, row=1, sticky="ew", padx=4)
        status_row.columnconfigure(0, weight=1)
        status_label.grid(column=0, row=0, sticky="w")
        game_name = campaign.game.name
        priority_button = ttk.Button(
            status_row,
            command=partial(self._toggle_game_priority, game_name),
            **self._priority_button_options(game_name),
        )
        priority_button.grid(column=1, row=0, sticky="e")
        # NOTE: We have to save the campaign's frame and status before any awaits happen,
        # otherwise the len(self._campaigns) call may overwrite an existing frame,
        # if the campaigns are added concurrently.
        self._campaigns[campaign] = {
            "frame": campaign_frame,
            "status": status_label,
            "priority_button": priority_button,
        }
        self._schedule_agenda_refresh()
        # Starts / Ends
        MouseOverLabel(
            campaign_frame,
            text=_("gui", "inventory", "ends").format(
                time=campaign.ends_at.astimezone().replace(microsecond=0, tzinfo=None)
            ),
            alt_text=_("gui", "inventory", "starts").format(
                time=campaign.starts_at.astimezone().replace(microsecond=0, tzinfo=None)
            ),
            reverse=campaign.upcoming,
            takefocus=False,
        ).grid(column=1, row=2, sticky="w", padx=4)
        # Linking status
        if campaign.eligible:
            link_kwargs = {
                "style": '',
                "text": _("gui", "inventory", "status", "linked"),
                "foreground": "green",
            }
        else:
            link_kwargs = {
                "text": _("gui", "inventory", "status", "not_linked"),
                "foreground": "red",
            }
        LinkLabel(
            campaign_frame,
            link=campaign.link_url,
            takefocus=False,
            padding=0,
            **link_kwargs,
        ).grid(column=1, row=3, sticky="w", padx=4)
        # ACL channels
        acl = campaign.allowed_channels
        if acl:
            if len(acl) <= 5:
                allowed_text: str = '\n'.join(ch.name for ch in acl)
            else:
                allowed_text = '\n'.join(ch.name for ch in acl[:4])
                allowed_text += (
                    f"\n{_('gui', 'inventory', 'and_more').format(amount=len(acl) - 4)}"
                )
        else:
            allowed_text = _("gui", "inventory", "all_channels")
        ttk.Label(
            campaign_frame,
            text=f"{_('gui', 'inventory', 'allowed_channels')}\n{allowed_text}",
            takefocus=False,
        ).grid(column=1, row=4, sticky="nw", padx=4)
        # Image
        campaign_image = await self._cache.get(campaign.image_url, size=(108, 144))
        self._campaigns[campaign]["art"] = campaign_image
        ttk.Label(campaign_frame, image=campaign_image).grid(column=0, row=1, rowspan=4)
        # Drops separator
        ttk.Separator(
            campaign_frame, orient="vertical", takefocus=False
        ).grid(column=2, row=0, rowspan=5, sticky="ns")
        # Drops display
        drops_row = ttk.Frame(campaign_frame)
        drops_row.grid(column=3, row=0, rowspan=5, sticky="nsew", padx=4)
        drops_row.rowconfigure(0, weight=1)
        for i, drop in enumerate(campaign.drops):
            drop_frame = ttk.Frame(
                drops_row,
                style="Card.TFrame",
                relief="solid",
                borderwidth=1,
                padding=8,
            )
            drop_frame.grid(column=i, row=0, padx=4)
            benefits_frame = ttk.Frame(drop_frame)
            benefits_frame.grid(column=0, row=0)
            benefit_images: list[PhotoImage] = await asyncio.gather(
                *(self._cache.get(benefit.image_url, (80, 80)) for benefit in drop.benefits)
            )
            if benefit_images:
                self._reward_art[drop.id] = benefit_images[0]
            for i, benefit, image in zip(range(len(drop.benefits)), drop.benefits, benefit_images):
                ttk.Label(
                    benefits_frame,
                    text=benefit.name,
                    image=image,
                    compound="bottom",
                ).grid(column=i, row=0, padx=5)
            self._drops[drop.id] = label = ttk.Label(drop_frame, justify=tk.CENTER)
            self.update_progress(drop, label)
            label.grid(column=0, row=1)
        if self._manager.tabs.current_tab() == 1:
            self._update_visibility(campaign)
            self._update_deadline_radar()
            self._update_visible_count()
            self._canvas_update()
        else:
            self._update_deadline_radar()
        notify = getattr(self._manager, "schedule_catalog_refresh", None)
        if notify is not None:
            notify()

    def _priority_button_options(self, game_name: str) -> dict[str, str]:
        if game_name in self._settings.priority:
            return {"text": _("gui", "inventory", "priority_remove"), "state": "normal"}
        if game_name in self._settings.exclude:
            return {"text": _("gui", "inventory", "priority_excluded"), "state": "disabled"}
        return {"text": _("gui", "inventory", "priority_add"), "state": "normal"}

    def _toggle_game_priority(self, game_name: str) -> None:
        panel = self._manager.settings
        if game_name in self._settings.priority:
            changed = panel.remove_priority_game(game_name)
        else:
            changed = panel.add_priority_game(game_name)
        if changed:
            self._manager._twitch.change_state(State.INVENTORY_FETCH)
            self.refresh()

    def clear(self) -> None:
        for child in self._main_frame.winfo_children():
            child.destroy()
        self._drops.clear()
        self._reward_art.clear()
        self._campaigns.clear()
        notify = getattr(self._manager, "schedule_catalog_refresh", None)
        if notify is not None:
            notify()
        self._schedule_agenda_refresh()
        self._update_deadline_radar()
        self._update_visible_count()

    def update_progress(self, drop: TimedDrop, label: ttk.Label) -> None:
        progress_text: str
        progress_color: str = ''
        if drop.is_claimed:
            progress_color = "green"
            progress_text = _("gui", "inventory", "status", "claimed")
        elif drop.can_claim:
            progress_color = "goldenrod"
            progress_text = _("gui", "inventory", "status", "ready_to_claim")
        elif drop.current_minutes or drop.can_earn():
            progress_text = _("gui", "inventory", "percent_progress").format(
                percent=f"{drop.progress:3.1%}",
                minutes=drop.required_minutes,
            )
            if drop.ends_at < drop.campaign.ends_at:
                # this drop becomes unavailable earlier than the campaign ends
                progress_text += '\n' + _("gui", "inventory", "ends").format(
                    time=drop.ends_at.astimezone().replace(microsecond=0, tzinfo=None)
                )
        else:
            if drop.required_minutes > 0:
                progress_text = _("gui", "inventory", "minutes_progress").format(
                    minutes=drop.required_minutes
                )
            else:
                # required_minutes is zero for subscription-based drops
                progress_text = ''
            if datetime.now(timezone.utc) < drop.starts_at > drop.campaign.starts_at:
                # this drop can only be earned later than the campaign start
                progress_text += '\n' + _("gui", "inventory", "starts").format(
                    time=drop.starts_at.astimezone().replace(microsecond=0, tzinfo=None)
                )
            elif drop.ends_at < drop.campaign.ends_at:
                # this drop becomes unavailable earlier than the campaign ends
                progress_text += '\n' + _("gui", "inventory", "ends").format(
                    time=drop.ends_at.astimezone().replace(microsecond=0, tzinfo=None)
                )
        label.config(text=progress_text, foreground=progress_color)

    def update_drop(self, drop: TimedDrop) -> None:
        self._schedule_agenda_refresh()
        label = self._drops.get(drop.id)
        if label is None:
            self._update_deadline_radar()
            return
        self.update_progress(drop, label)
        self._update_deadline_radar()


def proxy_validate(entry: PlaceholderEntry, settings: Settings) -> bool:
    raw_url = entry.get().strip()
    entry.replace(raw_url)
    url = URL(raw_url)
    valid = url.host is not None and url.port is not None
    if not valid:
        entry.clear()
        url = URL()
    settings.proxy = url
    return valid


class _SettingsVars(TypedDict):
    tray: IntVar
    proxy: StringVar
    autostart: IntVar
    dark_mode: IntVar
    language: StringVar
    priority_mode: StringVar
    tray_notifications: IntVar
    enable_badges_emotes: IntVar
    available_drops_check: IntVar


class SettingsPanel:
    AUTOSTART_NAME: str = APP_NAME
    AUTOSTART_KEY: str = "HKCU/Software/Microsoft/Windows/CurrentVersion/Run"

    @cached_property
    def PRIORITY_MODES(self) -> dict[PriorityMode, str]:
        # NOTE: Translation calls have to be deferred here,
        # to allow changing the language before the settings panel is initialized.
        return {
            PriorityMode.PRIORITY_ONLY: _("gui", "settings", "priority_modes", "priority_only"),
            PriorityMode.ENDING_SOONEST: _("gui", "settings", "priority_modes", "ending_soonest"),
            PriorityMode.LOW_AVBL_FIRST: _(
                "gui", "settings", "priority_modes", "low_availability"
            ),
        }

    def __init__(self, manager: GUIManager, master: ttk.Widget):
        self._manager = manager
        self._settings: Settings = manager._twitch.settings
        self._profile_store = GameProfilesStore()
        priority_mode = self._settings.priority_mode
        if priority_mode not in self.PRIORITY_MODES:
            priority_mode = PriorityMode.PRIORITY_ONLY
            self._settings.priority_mode = priority_mode
        self._vars: _SettingsVars = {
            "autostart": IntVar(master, 0),
            "language": StringVar(master, _.current),
            "proxy": StringVar(master, str(self._settings.proxy)),
            "tray": IntVar(master, self._settings.autostart_tray),
            "dark_mode": IntVar(master, int(self._settings.dark_mode)),
            "priority_mode": StringVar(master, self.PRIORITY_MODES[priority_mode]),
            "tray_notifications": IntVar(master, self._settings.tray_notifications),
            "enable_badges_emotes": IntVar(
                master, int(self._settings.enable_badges_emotes)
            ),
            "available_drops_check": IntVar(
                master, int(self._settings.available_drops_check)
            ),
        }
        self._close_choices: dict[CloseBehavior, str] = {
            "ask": _("gui", "close_window", "ask"),
            "tray": self._manager._minimize_label(),
            "quit": _("gui", "close_window", "quit"),
        }
        self._close_choice = StringVar(master)
        self.refresh_close_behavior()
        self._preferred_input = StringVar(master)
        self._preferred_status = StringVar(master, self._preferred_message("hint"))
        self._preferred_dialog: tk.Toplevel | None = None
        self._preferred_list: tk.Listbox | None = None
        self._game_names: set[str] = set()
        self._game_art: dict[str, URLType] = {}
        self._game_icons: dict[str, PhotoImage] = {}
        self._game_icon_after: str | None = None
        self._game_icon_task: asyncio.Task[None] | None = None
        self._game_icon_window: tuple[str, ...] = ()
        self._game_rows: dict[str, str] = {}

        master.columnconfigure(0, weight=1)
        master.rowconfigure(2, weight=1)
        header = ttk.Frame(master, style="Page.TFrame")
        header.grid(column=0, row=0, sticky="ew", pady=(0, 12))
        ttk.Label(
            header, text=_("gui", "tabs", "settings"), style="SettingsTitle.TLabel"
        ).grid(column=0, row=0, sticky="w")
        ttk.Label(
            header, text=_("gui", "settings", "description"), style="Muted.TLabel"
        ).grid(column=0, row=1, sticky="w", pady=(3, 0))

        tabs = ttk.Frame(master, style="Page.TFrame")
        tabs.grid(column=0, row=1, sticky="ew", pady=(0, 12))
        body = ttk.Frame(master, style="Page.TFrame")
        body.grid(column=0, row=2, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self._sections: dict[str, ttk.Frame] = {}
        self._section_buttons: dict[str, ttk.Button] = {}
        for column, name in enumerate(("account", "games", "preferences")):
            tabs.columnconfigure(column, weight=1, uniform="settings-tab")
            self._sections[name] = ttk.Frame(body, style="Page.TFrame")
            button = ttk.Button(
                tabs,
                text=_("gui", "settings", "sections", name),
                style="SettingsTab.TButton",
                command=partial(self._show_section, name),
            )
            button.grid(column=column, row=0, sticky="ew", padx=(0, 4 if column < 2 else 0))
            self._section_buttons[name] = button

        self._build_account(self._sections["account"])
        self._build_games(self._sections["games"])
        self._build_preferences(self._sections["preferences"])
        self._show_section("games")

    def _show_section(self, name: str) -> None:
        self._active_section = name
        for key, section in self._sections.items():
            self._section_buttons[key].configure(
                style="SettingsActiveTab.TButton" if key == name else "SettingsTab.TButton"
            )
            if key == name:
                section.grid(column=0, row=0, sticky="nsew")
            else:
                section.grid_remove()
        tabs = getattr(self._manager,"tabs",None)
        if hasattr(tabs,"sync_navigation"):
            tabs.sync_navigation()

    def focus_game_search(self) -> None:
        self._show_section("games")
        self._game_search.focus_set()
        self._game_search.selection_range(0, "end")
        self._game_search.icursor("end")
        # The Games frame may not be mapped yet on Windows when the shortcut
        # changes settings sections. Let native layout complete before retrying.
        self._game_search.after_idle(self._finish_game_search_focus)

    def _finish_game_search_focus(self) -> None:
        if self._active_section == "games" and self._game_search.winfo_viewable():
            self._game_search.focus_set()

    @staticmethod
    def _card(master: ttk.Widget, title: str) -> ttk.Frame:
        panel = ttk.Frame(master, style="SettingsCard.TFrame", padding=(12, 9))
        panel.columnconfigure(0, weight=1)
        ttk.Label(panel, text=title, style="SettingsHeading.TLabel").grid(
            column=0, row=0, sticky="w"
        )
        return panel

    def _build_account(self, page: ttk.Frame) -> None:
        page.columnconfigure(0, weight=1)
        card = self._card(page, _("gui", "settings", "sections", "twitch"))
        card.grid(column=0, row=0, sticky="ew")
        self._account_profiles = get_account_profiles()
        if self._account_profiles is not None:
            self._build_twitch_profiles(card)
        content = ttk.Frame(card, style="SettingsBody.TFrame")
        content.grid(column=0, row=2, sticky="ew", pady=(8, 0))
        login = getattr(self._manager, "login", None)
        if login is not None:
            login.build_settings_view(content)

        youtube = self._card(page, "YouTube")
        youtube.grid(column=0, row=1, sticky="ew", pady=(8, 0))
        self._youtube_task = None
        self._youtube_session = None
        self._youtube_card = youtube
        self._youtube_client_file = youtube_account.configured_client_file()
        self._youtube_unsaved_file = False

        intro_label = ttk.Label(
            youtube, text=self._yt("browser_intro"), wraplength=540,
            style="SettingsMuted.TLabel",
        )
        intro_label.grid(row=1, column=0, sticky="ew", pady=(6, 2))
        actions = ttk.Frame(youtube, style="SettingsBody.TFrame")
        actions.grid(row=2, column=0, sticky="w", pady=5)
        self._youtube_browser_button = ttk.Button(
            actions, text=self._yt("open_browser"), style="SettingsAccent.TButton",
            command=partial(webopen, "https://www.youtube.com/"),
        )
        self._youtube_browser_button.grid(row=0, column=0, padx=(0, 6))
        self._youtube_partner_button = ttk.Button(
            actions, text=self._yt("partners"),
            command=partial(webopen, "https://www.youtube.com/account_sharing"),
        )
        self._youtube_partner_button.grid(row=0, column=1)
        rewards_label = ttk.Label(
            youtube, text=self._yt("browser_rewards"), wraplength=540,
            style="SettingsMuted.TLabel",
        )
        rewards_label.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        self._youtube_advanced_toggle = ttk.Button(
            youtube, text=self._yt("advanced_open"), style="SettingsSmall.TButton",
            command=self._toggle_youtube_advanced,
        )
        self._youtube_advanced_toggle.grid(row=4, column=0, sticky="w")
        self._youtube_advanced = details = ttk.Frame(youtube, style="SettingsBody.TFrame")
        details.columnconfigure(0, weight=1)
        self._youtube_status = StringVar(details, self._youtube_text(self._youtube_idle()))
        status_label = ttk.Label(
            details, textvariable=self._youtube_status, wraplength=540,
            style="SettingsMuted.TLabel",
        )
        status_label.grid(row=0, column=0, sticky="ew", pady=(6, 4))

        def update_wrap(event):
            width = max(200, min(540, event.width - 24))
            for label in (intro_label, rewards_label, status_label):
                label.configure(wraplength=width)

        youtube.bind("<Configure>", update_wrap, add="+")
        controls = ttk.Frame(details, style="SettingsBody.TFrame")
        controls.grid(row=1, column=0, sticky="w")
        self._youtube_button = ttk.Button(controls, text=self._yt("connect"),
                                         command=self._toggle_youtube)
        self._youtube_button.grid(row=0, column=0)
        self._youtube_change = ttk.Button(
            controls, text=self._yt("change_file"), command=self._pick_youtube_client,
        )
        self._youtube_change.grid(row=0, column=1, padx=(6, 0))
        if self._youtube_client_file is None:
            self._youtube_change.grid_remove()
        ttk.Button(controls, text=self._yt("help"),
                   command=self._show_youtube_setup_help).grid(
            row=0, column=2, padx=(6, 0))
        if self._youtube_client_file is not None:
            self._toggle_youtube_advanced()
        youtube.bind("<Destroy>", lambda _event: self._stop_youtube())

    @staticmethod
    def _account_profile_message(key: str, **fields) -> str:
        return _("gui", "settings", "account_profiles", key).format(**fields)

    def _account_profile_name(self, profile) -> str:
        return self._account_profile_message("default") if profile.profile_id == "default" else profile.label

    def _build_twitch_profiles(self, card: ttk.Frame) -> None:
        area = ttk.Frame(card, style="SettingsBody.TFrame")
        area.grid(row=1, column=0, sticky="ew", pady=(8, 3))
        area.columnconfigure(1, weight=1)
        ttk.Label(
            area, text=self._account_profile_message("title"), style="SettingsHeading.TLabel",
        ).grid(row=0, column=0, sticky="w", padx=(0, 8))
        self._account_profile_combo = ttk.Combobox(area, state="readonly", width=26)
        self._account_profile_combo.grid(row=0, column=1, sticky="w")
        self._account_profile_combo.bind(
            "<<ComboboxSelected>>", lambda _event: self._refresh_account_switch_button(),
        )
        actions = ttk.Frame(area, style="SettingsBody.TFrame")
        actions.grid(row=0, column=2, sticky="e")
        self._account_profile_add = ttk.Button(
            actions, text=self._account_profile_message("add"), command=self._add_twitch_profile,
        )
        self._account_profile_add.grid(row=0, column=0, padx=(0, 5))
        self._account_profile_switch = ttk.Button(
            actions, text=self._account_profile_message("activate"), command=self._activate_twitch_profile,
        )
        self._account_profile_switch.grid(row=0, column=1)
        self._account_profile_status = StringVar(area)
        ttk.Label(
            area, textvariable=self._account_profile_status, style="SettingsMuted.TLabel",
            wraplength=570, justify="left",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(4, 1))
        self._reload_twitch_profiles()
        self._account_profile_status.set(self._account_profile_message(
            "active", profile=self._account_profile_name(self._account_profiles.active)
        ))

    def _reload_twitch_profiles(self, profile_id: str | None = None) -> None:
        self._account_profile_rows = tuple(self._account_profiles.profiles)
        chosen = profile_id or self._account_profiles.active.profile_id
        self._account_profile_combo.configure(
            values=tuple(self._account_profile_name(p) for p in self._account_profile_rows)
        )
        for index, profile in enumerate(self._account_profile_rows):
            if profile.profile_id == chosen:
                self._account_profile_combo.current(index)
                break
        self._refresh_account_switch_button()

    def _refresh_account_switch_button(self) -> None:
        index = self._account_profile_combo.current()
        can_switch = (
            0 <= index < len(self._account_profile_rows)
            and self._account_profile_rows[index].profile_id != self._account_profiles.active.profile_id
            and not self._account_profiles.pending
        )
        self._account_profile_switch.configure(state="normal" if can_switch else "disabled")

    def _profile_error(self, exc: AccountProfilesError) -> None:
        key = getattr(exc, "code", exc.args[0] if exc.args else "storage")
        known = {"invalid_name", "duplicate_name", "limit", "invalid_profile", "storage"}
        self._account_profile_status.set(self._account_profile_message(
            key if key in known else "storage"
        ))

    def _add_twitch_profile(self) -> None:
        if self._account_profiles.pending:
            return
        label = simpledialog.askstring(
            self._account_profile_message("add"), self._account_profile_message("name"),
            parent=self._manager._root,
        )
        if label is None:
            return
        if label.strip().casefold() == self._account_profile_message("default").casefold():
            self._account_profile_status.set(self._account_profile_message("duplicate_name"))
            return
        try:
            profile = self._account_profiles.add(
                label,
                preferences={
                    key: getattr(self._settings, key, None) for key in (
                        "language", "dark_mode", "autostart_tray", "tray_notifications", "close_behavior",
                    )
                },
            )
        except AccountProfilesError as exc:
            self._profile_error(exc)
            return
        self._reload_twitch_profiles(profile.profile_id)
        self._account_profile_status.set(self._account_profile_message("created"))

    def _activate_twitch_profile(self) -> None:
        if self._account_profiles.pending:
            return
        if getattr(self, "_update_task", None) is not None:
            self._account_profile_status.set(self._account_profile_message("update_busy"))
            return
        index = self._account_profile_combo.current()
        if not 0 <= index < len(self._account_profile_rows):
            return
        profile = self._account_profile_rows[index]
        if profile.profile_id == self._account_profiles.active.profile_id:
            return
        if not messagebox.askyesno(
            self._account_profile_message("activate"),
            self._account_profile_message("confirm", profile=self._account_profile_name(profile)),
            parent=self._manager._root, default=messagebox.NO,
        ):
            return
        # Tk processes events while a confirmation dialog is open.
        if self._account_profiles.pending or getattr(self, "_update_task", None) is not None:
            self._account_profile_status.set(self._account_profile_message("update_busy"))
            return
        try:
            if not self._account_profiles.request_switch(profile.profile_id):
                return
        except AccountProfilesError as exc:
            self._profile_error(exc)
            return
        self._account_profile_add.configure(state="disabled")
        self._account_profile_switch.configure(state="disabled")
        self._account_profile_combo.configure(state="disabled")
        self._account_profile_status.set(self._account_profile_message("restarting"))
        self._manager.close()

    def _toggle_youtube_advanced(self):
        if self._youtube_advanced.winfo_manager():
            self._youtube_advanced.grid_remove()
            label = "advanced_open"
        else:
            self._youtube_advanced.grid(row=5, column=0, sticky="ew")
            label = "advanced_close"
        self._youtube_advanced_toggle.configure(text=self._yt(label))

    @staticmethod
    def _yt(key):
        return _("gui", "settings", "youtube", key)

    def _stop_youtube(self):
        if self._youtube_task is not None:
            self._youtube_task.cancel()
            self._youtube_task = None
        self._youtube_session = None

    def _youtube_idle(self):
        return "idle" if self._youtube_client_file is not None else "first_use"

    def _youtube_text(self, key, **kwargs):
        message = self._yt(key).format(**kwargs)
        if self._youtube_unsaved_file:
            message += " " + self._yt("not_saved")
        return message

    def _youtube_ready(self, status):
        self._youtube_status.set(self._youtube_text(status))
        self._youtube_button.configure(text=self._yt("connect"))
        self._youtube_change.state(["!disabled"])
        if self._youtube_client_file is None:
            self._youtube_change.grid_remove()
        else:
            self._youtube_change.grid()

    def _show_youtube_setup_help(self):
        window = tk.Toplevel(self._youtube_card.winfo_toplevel())
        window.title(self._yt("help"))
        window.transient(self._youtube_card.winfo_toplevel())
        window.resizable(False, False)
        window.bind("<Escape>", lambda _event: window.destroy())
        frame = ttk.Frame(window, padding=16)
        frame.pack(fill="both", expand=True)
        for row, key in enumerate(("help_step_one", "help_step_two", "help_step_three")):
            ttk.Label(frame, text=self._yt(key), wraplength=400, justify="left").grid(
                row=row, column=0, sticky="w", pady=(0, 8),
            )
        controls = ttk.Frame(frame)
        controls.grid(row=3, column=0, sticky="w")
        ttk.Button(controls, text=self._yt("cloud"), command=partial(
            webopen, "https://console.cloud.google.com/apis/library/youtube.googleapis.com",
        )).grid(row=0, column=0, padx=(0, 6))
        ttk.Button(controls, text=self._yt("official_guide"), command=partial(
            webopen, youtube_account.SETUP_GUIDE,
        )).grid(row=0, column=1, padx=(0, 6))
        close = ttk.Button(controls, text=self._yt("close_help"), command=window.destroy)
        close.grid(row=0, column=2)
        close.focus_set()

    def _pick_youtube_client(self):
        if self._youtube_task is not None:
            return
        downloads = Path.home() / "Downloads"
        selected = filedialog.askopenfilename(
            parent=self._youtube_card.winfo_toplevel(), title=self._yt("choose"),
            initialdir=str(downloads if downloads.is_dir() else Path.home()),
            filetypes=[(self._yt("google_file"), "*.json")],
        )
        if not selected:
            return
        path = Path(selected)
        try:
            if not path.is_absolute():
                raise ValueError
            youtube_account.read_client_file(path)
        except (youtube_account.LoginError, ValueError):
            self._youtube_status.set(self._youtube_text("setup"))
            return
        self._youtube_client_file = path
        try:
            youtube_account.remember_client_file(path)
            self._youtube_unsaved_file = False
        except OSError:
            self._youtube_unsaved_file = True
        self._youtube_change.grid()
        self._start_youtube(path)

    def _toggle_youtube(self):
        if self._youtube_task is not None:
            self._stop_youtube()
            self._youtube_ready(self._youtube_idle())
        elif self._youtube_client_file is None:
            self._pick_youtube_client()
        else:
            self._start_youtube(self._youtube_client_file)

    def _start_youtube(self, client_file):
        self._youtube_status.set(self._youtube_text("waiting"))
        self._youtube_button.configure(text=self._yt("cancel"))
        self._youtube_change.state(["disabled"])
        self._youtube_task = asyncio.create_task(self._run_youtube(client_file))

    async def _run_youtube(self, client_file):
        try:
            session = await youtube_account.connect(client_file)
            self._youtube_session = session
            self._youtube_status.set(self._youtube_text("connected", title=session.title))
            self._youtube_button.configure(text=self._yt("disconnect"))
            await asyncio.sleep(max(0, session.expires_at - asyncio.get_running_loop().time()))
            status = "expired"
        except youtube_account.LoginError as exc:
            status = exc.args[0]
        except Exception:
            status = "failed"
        if self._youtube_task is asyncio.current_task():
            self._youtube_session = None
            self._youtube_task = None
            if status == "setup":
                self._youtube_client_file = None
                self._youtube_unsaved_file = False
            self._youtube_ready(status)

    def _build_games(self, page: ttk.Frame) -> None:
        page.columnconfigure(0, weight=1)
        page.rowconfigure(1, weight=1)
        options = ttk.Frame(page, style="SettingsCard.TFrame", padding=(12, 8))
        options.grid(column=0, row=0, sticky="ew", pady=(0, 8))
        options.columnconfigure(2, weight=1)
        ttk.Label(
            options, text=_("gui", "settings", "general", "priority_mode"),
            style="SettingsHeading.TLabel",
        ).grid(column=0, row=0, sticky="w", padx=(0, 8))
        SelectCombobox(
            options, command=self.priority_mode, textvariable=self._vars["priority_mode"],
            values=list(self.PRIORITY_MODES.values()), width=27,
        ).grid(column=1, row=0, sticky="w")
        ttk.Button(
            options,
            text=_("gui", "settings", "reload"),
            command=self._manager._twitch.state_change(State.INVENTORY_FETCH),
            style="SettingsAccent.TButton",
        ).grid(column=3, row=0, sticky="e")

        favor = ttk.Frame(options, style="SettingsBody.TFrame")
        favor.grid(column=0, row=1, columnspan=4, sticky="ew", pady=(8, 0))
        favor.columnconfigure(4, weight=1)
        ttk.Label(favor, text=self._preferred_message("label"), style="SettingsHeading.TLabel").grid(
            column=0, row=0, sticky="w", padx=(0, 8),
        )
        self._preferred_entry = ttk.Entry(favor, textvariable=self._preferred_input, width=25)
        self._preferred_entry.grid(column=1, row=0, sticky="w")
        self._preferred_entry.bind("<Return>", self._save_preferred_from_entry)
        self._preferred_save = ttk.Button(
            favor, text=self._preferred_message("save"),
            style="SettingsSmall.TButton", command=self._save_preferred_from_entry,
        )
        self._preferred_save.grid(column=2, row=0, padx=(5, 0))
        self._preferred_manage = ttk.Button(
            favor, text=self._preferred_message("manage"), style="SettingsSmall.TButton",
            command=self._show_preferred_streamers,
        )
        self._preferred_manage.grid(column=3, row=0, padx=(5, 0))
        ttk.Label(favor, textvariable=self._preferred_status, style="SettingsMuted.TLabel").grid(
            column=0, row=1, columnspan=5, sticky="w", pady=(3, 0),
        )

        lists = ttk.Frame(page, style="Page.TFrame")
        lists.grid(column=0, row=1, sticky="nsew")
        lists.rowconfigure(0, weight=1)
        for column, weight in enumerate((4, 3, 3)):
            lists.columnconfigure(column, weight=weight, uniform="settings-games")
        self._build_game_catalog(lists)
        self._build_game_list(lists, "priority", 1)
        self._build_game_list(lists, "exclude", 2)
        self._build_profiles(page)
        self._refresh_game_catalog()

    @staticmethod
    def _preferred_message(key: str, **fields: str) -> str:
        return _("gui", "settings", "preferred_streamer", key).format(**fields)

    def _save_preferred_from_entry(self, _event=None) -> None:
        if self.add_preferred_streamer(self._preferred_input.get()):
            self._preferred_input.set("")

    def _favorite_message(self, key: str, **fields) -> None:
        self._preferred_status.set(self._preferred_message(key, **fields))

    def add_preferred_streamer(self, value: str) -> bool:
        login = normalize_preferred_streamer(value)
        if not login:
            self._favorite_message("invalid")
            return False
        favorites = get_preferred_streamers(self._settings)
        if login in favorites:
            self._favorite_message("duplicate", login=login)
            return False
        if len(favorites) == MAX_PREFERRED_STREAMERS:
            self._favorite_message("limit", limit=str(MAX_PREFERRED_STREAMERS))
            return False
        return self._save_preferred_streamers((*favorites, login), len(favorites))

    def _save_preferred_streamers(
        self, logins: tuple[str, ...], selected: int | None = None,
    ) -> bool:
        previous = get_preferred_streamers(self._settings)
        if logins != previous:
            self._settings.preferred_streamers = list(logins)
            # Preserve a useful first choice if the user rolls back to 2026.12.09.3.
            self._settings.preferred_streamer = logins[0] if logins else ""
            try:
                self._settings.save()
            except OSError:
                self._settings.preferred_streamers = list(previous)
                self._settings.preferred_streamer = previous[0] if previous else ""
                self._favorite_message("not_saved")
                return False
            self._manager._twitch.refresh_preferred_streamer()
        self._favorite_message("saved" if logins else "cleared", count=str(len(logins)))
        channels = getattr(self._manager, "channels", None)
        if channels is not None:
            channels.display_preferred_streamers(logins)
        self._reload_preferred_manager(selected)
        return True

    def _show_preferred_streamers(self) -> None:
        if self._preferred_dialog is not None and self._preferred_dialog.winfo_exists():
            self._preferred_dialog.lift()
            return
        root = self._manager._root
        dialog = self._preferred_dialog = tk.Toplevel(root)
        dialog.title(self._preferred_message("manage"))
        dialog.transient(root)
        dialog.resizable(False, False)
        inner = ttk.Frame(dialog, padding=16, style="SuiteCard.TFrame")
        inner.pack(fill="both", expand=True)
        ttk.Label(inner, text=suite_locale("Streamers favoritos", "Favorite streamers"), style="SuiteCardTitle.TLabel").pack(anchor="w", pady=(0,7))
        ttk.Label(
            inner, text=self._preferred_message("order_hint"), wraplength=415, justify="left", style="SuiteCardText.TLabel",
        ).pack(anchor="w", pady=(0, 8))
        list_panel = ttk.Frame(inner)
        list_panel.pack(fill="both", expand=True)
        scroll = ttk.Scrollbar(list_panel, orient="vertical")
        self._preferred_list = tk.Listbox(
            list_panel, height=6, exportselection=False, selectmode="browse",
            yscrollcommand=scroll.set, width=38,
        )
        colors = ttk.Style(dialog)
        self._preferred_list.configure(
            background=colors.lookup("SettingsGame.Treeview", "fieldbackground") or "#f4f1f7",
            foreground=colors.lookup("SettingsGame.Treeview", "foreground") or "#201b2b",
        )
        self._preferred_list.pack(side="left", fill="both", expand=True)
        scroll.configure(command=self._preferred_list.yview)
        scroll.pack(side="right", fill="y")
        entry_frame = ttk.Frame(inner)
        entry_frame.pack(fill="x", pady=(8, 0))
        entry = ttk.Entry(entry_frame, textvariable=self._preferred_input, width=22)
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", self._save_preferred_from_entry)
        ttk.Button(
            entry_frame, text=self._preferred_message("save"), command=self._save_preferred_from_entry, style="SuitePrimary.TButton"
        ).pack(side="left", padx=(6, 0))
        actions = ttk.Frame(inner)
        actions.pack(fill="x", pady=(8, 0))
        for key, command in (
            ("up", partial(self._edit_preferred_order, -1)),
            ("down", partial(self._edit_preferred_order, 1)),
            ("remove", partial(self._edit_preferred_order, None)),
            ("done", dialog.destroy),
        ):
            ttk.Button(actions, text=self._preferred_message(key), command=command).pack(
                side="left", padx=(0, 4)
            )
        ttk.Label(
            inner, textvariable=self._preferred_status, wraplength=415, justify="left",
        ).pack(anchor="w", pady=(6, 0))
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.bind("<Map>", lambda event: dialog.grab_set() if event.widget is dialog else None)
        dialog.bind("<Destroy>", self._close_preferred_manager)
        self._reload_preferred_manager()
        entry.focus_set()

    def _close_preferred_manager(self, event) -> None:
        if event.widget is self._preferred_dialog:
            self._preferred_dialog = None
            self._preferred_list = None

    def _reload_preferred_manager(self, selected: int | None = None) -> None:
        box = self._preferred_list
        if box is None:
            return
        favorites = get_preferred_streamers(self._settings)
        box.delete(0, "end")
        for i, login in enumerate(favorites, start=1):
            box.insert("end", f"{i}. @{login}")
        if selected is not None and 0 <= selected < len(favorites):
            box.selection_set(selected)
            box.see(selected)

    def _edit_preferred_order(self, move: int | None) -> None:
        box = self._preferred_list
        if box is None or not box.curselection():
            return
        index = box.curselection()[0]
        favorites = list(get_preferred_streamers(self._settings))
        if move is None:
            del favorites[index]
            self._save_preferred_streamers(tuple(favorites), min(index, len(favorites) - 1))
        elif 0 <= index + move < len(favorites):
            favorites[index], favorites[index + move] = favorites[index + move], favorites[index]
            self._save_preferred_streamers(tuple(favorites), index + move)

    def _build_game_catalog(self, parent: ttk.Frame) -> None:
        t = lambda key: _("gui", "settings", "catalog", key)
        card = self._card(parent, t("title"))
        card.grid(column=0, row=0, sticky="nsew", padx=(0, 8))
        card.rowconfigure(4, weight=1)
        search = ttk.Frame(card, style="SettingsBody.TFrame")
        search.grid(column=0, row=2, sticky="ew", pady=(8, 4))
        search.columnconfigure(0, weight=1)
        self._game_query = StringVar(search)
        self._game_search = ttk.Entry(search, textvariable=self._game_query, width=15)
        self._game_search.grid(column=0, row=0, sticky="ew")
        ttk.Button(
            search, text="×", width=2, style="SettingsSmall.TButton",
            command=lambda: self._game_query.set(""),
        ).grid(column=1, row=0, padx=(4, 0))
        self._game_search.bind("<Escape>", self._clear_game_query)
        self._game_search.bind("<Down>", self._focus_game_results)
        self._game_search.bind("<Return>", self._focus_game_results)
        self._game_count = StringVar(card)
        ttk.Label(card, textvariable=self._game_count, style="SettingsMuted.TLabel").grid(
            column=0, row=3, sticky="w", pady=(0, 4),
        )

        results = ttk.Frame(card, style="SettingsBody.TFrame")
        results.grid(column=0, row=4, sticky="nsew")
        results.columnconfigure(0, weight=1)
        results.rowconfigure(0, weight=1)
        scroll = ttk.Scrollbar(results, orient="vertical")
        self._game_tree = ttk.Treeview(
            results, columns=("status",), show="tree", selectmode="browse", height=4,
            style="SettingsGame.Treeview",
            yscrollcommand=lambda first, last: self._on_game_scroll(scroll, first, last),
        )
        self._game_tree.column("#0", minwidth=110, width=168, stretch=True)
        self._game_tree.column("status", minwidth=62, width=74, stretch=False, anchor="e")
        self._game_tree.grid(column=0, row=0, sticky="nsew")
        scroll.configure(command=self._game_tree.yview)
        scroll.grid(column=1, row=0, sticky="ns")
        self._game_tree.bind("<Map>", lambda _event: self._queue_game_icons())
        self._game_tree.bind("<Configure>", lambda _event: self._queue_game_icons())
        self._game_tree.bind("<Unmap>", lambda _event: self._cancel_game_icons())
        self._game_tree.bind("<Destroy>", lambda _event: self._cancel_game_icons())
        self._game_tree.bind("<<TreeviewSelect>>", lambda _event: self._catalog_selection_changed())
        self._game_tree.bind("<Return>", lambda _event: self._catalog_add("priority"))
        self._game_tree.bind("<Double-1>", self._choose_game_from_row)
        self._game_query.trace_add("write", lambda *_args: self._refresh_game_catalog())
        self._cover_placeholder = tk.PhotoImage(master=card, width=24, height=30)
        self._cover_placeholder.put("#342745", to=(0, 0, 24, 30))
        self._cover_placeholder.put("#6e528d", to=(5, 20, 19, 23))

        controls = ttk.Frame(card, style="SettingsBody.TFrame")
        controls.grid(column=0, row=5, sticky="ew", pady=(6, 0))
        self._catalog_buttons = {}
        for column, target in enumerate(("priority", "exclude")):
            controls.columnconfigure(column, weight=1, uniform="catalog-action")
            button = ttk.Button(
                controls, text=t(target), command=partial(self._catalog_add, target),
                style="SettingsSmall.TButton",
            )
            button.grid(column=column, row=0, sticky="ew", padx=(0, 4 if column == 0 else 0))
            self._catalog_buttons[target] = button

    def _build_game_list(self, parent: ttk.Frame, name: str, column: int) -> None:
        card = self._card(parent, _("gui", "settings", name))
        card.grid(column=column, row=0, sticky="nsew", padx=(0, 8 if name == "priority" else 0))
        card.rowconfigure(3, weight=1)
        row = ttk.Frame(card, style="SettingsBody.TFrame")
        row.grid(column=0, row=2, sticky="ew", pady=(8, 6))
        row.columnconfigure(0, weight=1)
        entry = PlaceholderCombobox(
            row, placeholder=_("gui", "settings", "game_name"), width=10
        )
        entry.grid(column=0, row=0, sticky="ew")
        add = self.priority_add if name == "priority" else self.exclude_add
        entry.bind("<Return>", lambda _event: add(), add="+")
        ttk.Button(row, text="+", width=2, command=add, style="SettingsSmall.TButton").grid(
            column=1, row=0, padx=(4, 0)
        )

        list_frame = ttk.Frame(card, style="SettingsBody.TFrame")
        list_frame.grid(column=0, row=3, sticky="nsew")
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)
        scroll = ttk.Scrollbar(list_frame, orient="vertical")
        game_list = PaddedListbox(
            list_frame, height=4, width=12, padding=(7, 3), activestyle="none",
            selectmode="single", highlightthickness=0, exportselection=False,
            yscrollcommand=scroll.set, borderwidth=0,
        )
        game_list.grid(column=0, row=0, sticky="nsew")
        scroll.configure(command=game_list.yview)
        scroll.grid(column=1, row=0, sticky="ns")
        remove = self.priority_delete if name == "priority" else self.exclude_delete
        game_list.bind("<Delete>", lambda _event: remove(), add="+")
        if name == "priority":
            self._priority_entry = entry
            self._priority_list = game_list
            game_list.insert("end", *self._settings.priority)
            game_list.bind("<Alt-Up>", lambda _event: self.priority_move(1))
            game_list.bind("<Alt-Down>", lambda _event: self.priority_move(-1))
        else:
            self._exclude_entry = entry
            self._exclude_list = game_list
            game_list.insert("end", *sorted(self._settings.exclude))

        actions = ttk.Frame(card, style="SettingsBody.TFrame")
        actions.grid(column=0, row=4, sticky="ew", pady=(6, 0))
        if name == "priority":
            for col, (label, distance) in enumerate((
                ("first", MAX_INT), ("up", 1), ("down", -1), ("last", -MAX_INT)
            )):
                actions.columnconfigure(col, weight=1, uniform="priority-move")
                ttk.Button(
                    actions, text=_("gui", "settings", "list_actions", label), width=5,
                    command=partial(self.priority_move, distance), style="SettingsSmall.TButton",
                ).grid(column=col, row=0, sticky="ew", padx=(0, 3 if col < 3 else 0))
        ttk.Button(
            actions, text=_("gui", "settings", "list_actions", "remove"),
            command=remove, style="SettingsSmall.TButton",
        ).grid(column=0, row=1 if name == "priority" else 0, columnspan=4, sticky="ew",
               pady=(4 if name == "priority" else 0, 0))
        actions.columnconfigure(0, weight=1)

    def _build_profiles(self, parent: ttk.Frame) -> None:
        t = lambda key: _("gui", "settings", "profiles", key)
        card = self._card(parent, t("title"))
        card.grid(column=0, row=2, sticky="ew", pady=(8, 0))
        inputs = ttk.Frame(card, style="SettingsBody.TFrame")
        inputs.grid(column=0, row=2, sticky="ew", pady=(6, 0))
        inputs.columnconfigure(1, weight=1)
        ttk.Label(inputs, text=t("name"), style="SettingsMuted.TLabel").grid(
            column=0, row=0, padx=(0, 8)
        )
        self._profile_name = StringVar(card)
        self._profile_combo = ttk.Combobox(
            inputs, textvariable=self._profile_name, values=self._profile_store.names, width=16,
        )
        self._profile_combo.grid(column=1, row=0, sticky="ew")
        self._profile_status = StringVar(card)
        self._profile_status_label = ttk.Label(
            card, textvariable=self._profile_status, style="SettingsMuted.TLabel"
        )
        self._profile_status_label.grid(column=0, row=3, sticky="w", pady=(4, 0))
        for column, (key, command) in enumerate((
            ("save", self.save_game_profile), ("apply", self.apply_game_profile),
            ("delete", self.delete_game_profile),
        ), start=2):
            button = ttk.Button(
                inputs, text=t(key), command=command, style="SettingsSmall.TButton"
            )
            button.grid(column=column, row=0, padx=(5, 0))
            if key == "apply":
                self._profile_apply_button = button
            elif key == "delete":
                self._profile_delete_button = button
        self._profile_combo.bind(
            "<<ComboboxSelected>>", lambda _event: self._profile_status.set("")
        )
        self._refresh_game_profile_choices()

    def _build_preferences(self, page: ttk.Frame) -> None:
        general = lambda key: _("gui", "settings", "general", key)
        advanced = lambda key: _("gui", "settings", "advanced", key)
        page.columnconfigure(0, weight=1, uniform="settings-prefs")
        page.columnconfigure(1, weight=1, uniform="settings-prefs")

        appearance = self._card(page, general("appearance"))
        appearance.grid(column=0, row=0, sticky="nsew", padx=(0, 8), pady=(0, 8))
        appearance.columnconfigure(1, weight=1)
        ttk.Label(appearance, text=general("language"), style="SettingsMuted.TLabel").grid(
            column=0, row=2, sticky="w", padx=(0, 8), pady=(8, 3),
        )
        SelectCombobox(
            appearance, values=list(_.languages), textvariable=self._vars["language"], width=13,
            command=lambda _event: setattr(self._settings, "language", self._vars["language"].get()),
        ).grid(column=1, row=2, sticky="ew", pady=(8, 3))
        ttk.Label(appearance, text=general("restart_language"), style="SettingsMuted.TLabel").grid(
            column=0, row=3, columnspan=2, sticky="w", pady=(0, 5)
        )
        ttk.Checkbutton(
            appearance, text=general("dark_mode").strip(": "), variable=self._vars["dark_mode"],
            command=self.update_dark_mode, style="Settings.TCheckbutton",
        ).grid(column=0, row=4, columnspan=2, sticky="w", pady=(5, 2))
        if sys.platform != "darwin":
            self._preference_check(appearance, "tray_notifications", general("tray_notifications"), 5)

        startup = self._card(page, general("startup"))
        startup.grid(column=1, row=0, sticky="nsew", pady=(0, 8))
        self._vars["autostart"].set(self._query_autostart())
        ttk.Checkbutton(
            startup, text=general("autostart").strip(": "), variable=self._vars["autostart"],
            command=self.update_autostart, style="Settings.TCheckbutton",
        ).grid(column=0, row=2, sticky="w", pady=(8, 3))
        if sys.platform != "darwin":
            ttk.Checkbutton(
                startup, text=general("tray").strip(": "), variable=self._vars["tray"],
                command=self.update_autostart, style="Settings.TCheckbutton",
            ).grid(column=0, row=3, sticky="w", pady=3)
        ttk.Label(
            startup, text=_("gui", "close_window", "preference"), style="SettingsMuted.TLabel",
        ).grid(column=0, row=4, sticky="w", pady=(8, 3))
        self._close_choice_combo = SelectCombobox(
            startup, values=tuple(self._close_choices.values()),
            textvariable=self._close_choice, command=self._select_close_behavior,
        )
        self._close_choice_combo.grid(column=0, row=5, sticky="ew", pady=(0, 3))

        self._advanced = self._card(page, advanced("name"))
        self._advanced.grid(column=0, row=1, columnspan=2, sticky="ew")
        self._advanced.columnconfigure(1, weight=1)
        self._advanced_options = ttk.Frame(self._advanced, style="SettingsBody.TFrame")
        self._advanced_options.columnconfigure(1, weight=1)
        self._advanced_button = ttk.Button(
            self._advanced, text=advanced("show"),
            command=self._toggle_advanced, style="SettingsSmall.TButton",
        )
        self._advanced_button.grid(column=1, row=0, sticky="e")
        options = self._advanced_options
        ttk.Label(
            options, text=advanced("warning_text"), style="SettingsMuted.TLabel", wraplength=660,
        ).grid(column=0, row=0, columnspan=2, sticky="w", pady=(5, 6))
        self._preference_check(options, "enable_badges_emotes", advanced("enable_badges_emotes"), 1)
        self._preference_check(options, "available_drops_check", advanced("available_drops_check"), 2)
        ttk.Label(options, text=general("proxy"), style="SettingsMuted.TLabel").grid(
            column=0, row=3, sticky="w", padx=(0, 8), pady=(7, 0)
        )
        self._proxy = PlaceholderEntry(
            options, width=23, validate="focusout", prefill="http://",
            textvariable=self._vars["proxy"], placeholder="http://host:port",
        )
        self._proxy.config(validatecommand=partial(proxy_validate, self._proxy, self._settings))
        self._proxy.grid(column=1, row=3, sticky="ew", pady=(7, 0))
        self._build_updates(page)

    @staticmethod
    def _update_text(key, **fields):
        return _("gui", "settings", "updates", key).format(**fields)

    def _build_updates(self, page: ttk.Frame) -> None:
        panel = self._card(page, self._update_text("title"))
        panel.grid(column=0, row=2, columnspan=2, sticky="ew", pady=(8, 0))
        self._update_card = panel
        self._pending_release: dropforge_update.Release | None = None
        self._update_task: asyncio.Task[None] | None = None
        self._update_status = StringVar(panel, self._update_text("current", version=__version__))
        ttk.Label(panel, textvariable=self._update_status, style="SettingsMuted.TLabel",
                  wraplength=620).grid(row=1, column=0, sticky="w", pady=(5, 5))
        controls = ttk.Frame(panel, style="SettingsBody.TFrame")
        controls.grid(row=2, column=0, sticky="w")
        self._update_button = ttk.Button(controls, text=self._update_text("check"),
                                         command=self._update_action)
        self._update_button.grid(row=0, column=0, padx=(0, 6))
        ttk.Button(controls, text=self._update_text("releases"),
                   command=partial(webopen, dropforge_update.RELEASES_URL)).grid(row=0, column=1)
        if not dropforge_update.is_supported_install():
            self._update_status.set(self._update_text("manual", version=__version__))
            self._update_button.state(["disabled"])

    def _update_action(self) -> None:
        if (
            self._update_task is not None
            or not dropforge_update.is_supported_install()
            or getattr(getattr(self, "_account_profiles", None), "pending", None)
        ):
            return
        release = self._pending_release
        if release is not None:
            from tkinter import messagebox
            if not messagebox.askyesno(
                self._update_text("title"), self._update_text("confirm", version=release.version),
                parent=self._update_card.winfo_toplevel(), default=messagebox.NO,
            ):
                return
        if (
            self._update_task is not None
            or getattr(getattr(self, "_account_profiles", None), "pending", None)
        ):
            return
        self._update_button.state(["disabled"])
        self._update_task = asyncio.create_task(self._perform_update_action(release))

    async def _perform_update_action(self, release: dropforge_update.Release | None) -> None:
        restarting = False
        try:
            if release is None:
                self._update_status.set(self._update_text("checking"))
                self._pending_release = await dropforge_update.check_update(__version__)
                if self._pending_release is not None:
                    self._update_status.set(self._update_text("available", version=self._pending_release.version))
                    self._update_button.configure(text=self._update_text("install"))
                else:
                    self._update_status.set(self._update_text("current_latest", version=__version__))
            else:
                self._update_status.set(self._update_text("downloading"))
                stage = await dropforge_update.prepare_update(release)
                dropforge_update.start_installer(stage, portuguese=_.current == "Português")
                restarting = True
                self._update_status.set(self._update_text("restart"))
                self._manager.close()
        except dropforge_update.UpdateError as exc:
            self._update_status.set(self._update_text(exc.args[0]))
        except OSError:
            self._update_status.set(self._update_text("install_failed"))
        finally:
            self._update_task = None
            if not restarting:
                self._update_button.state(["!disabled"])

    def refresh_close_behavior(self) -> None:
        self._close_choice.set(self._close_choices[self._manager._get_close_behavior()])

    def _select_close_behavior(self, _event: tk.Event) -> None:
        selection = self._close_choice.get()
        for behavior, label in self._close_choices.items():
            if selection == label:
                self._manager._set_close_behavior(behavior)
                return

    def _preference_check(self, master: ttk.Frame, key: str, text: str, row: int) -> None:
        variable = self._vars[key]
        ttk.Checkbutton(
            master, text=text.strip(": "), variable=variable, style="Settings.TCheckbutton",
            command=lambda: setattr(self._settings, key, bool(variable.get())),
        ).grid(column=0, row=row, columnspan=2, sticky="w", pady=3)

    def _toggle_advanced(self) -> None:
        if self._advanced_options.winfo_manager():
            self._advanced_options.grid_remove()
            key = "show"
        else:
            self._advanced_options.grid(column=0, row=2, columnspan=2, sticky="ew", pady=(6, 0))
            key = "hide"
        self._advanced_button.configure(text=_("gui", "settings", "advanced", key))

    @staticmethod
    def _search_key(value: str) -> str:
        return "".join(
            character for character in normalize("NFKD", value.casefold())
            if not combining(character)
        )

    def _refresh_game_catalog(self) -> None:
        t = lambda key: _("gui", "settings", "catalog", key)
        current = self._selected_game()
        self._cancel_game_icons()
        tree = self._game_tree
        tree.delete(*tree.get_children())
        self._game_rows.clear()
        priority = set(self._settings.priority)
        ignored = self._settings.exclude
        terms = self._search_key(self._game_query.get()).split()
        names = self._game_names | priority | ignored
        if terms:
            names = {name for name in names if all(term in self._search_key(name) for term in terms)}
        for index, name in enumerate(sorted(names, key=self._search_key)):
            iid = str(index)
            self._game_rows[iid] = name
            image = self._game_icons.get(name, self._cover_placeholder)
            status = t("ignored") if name in ignored else t("prioritized") if name in priority else ""
            tree.insert("", "end", iid=iid, text=f"  {name}", values=(status,), image=image)
            if name == current:
                tree.selection_set(iid)
                tree.focus(iid)
                tree.see(iid)
        count = t("count").format(count=len(names)) if names else t("empty" if terms else "unloaded")
        self._game_count.set(count)
        self._catalog_selection_changed()
        self._queue_game_icons()

    def _selected_game(self) -> str:
        selection = self._game_tree.selection()
        return self._game_rows.get(selection[0], "") if selection else ""

    def _clear_game_query(self, _event: tk.Event) -> str:
        self._game_query.set("")
        return "break"

    def _focus_game_results(self, _event: tk.Event) -> str:
        if rows := self._game_tree.get_children():
            iid = rows[0]
            self._game_tree.selection_set(iid)
            self._game_tree.focus(iid)
            self._game_tree.focus_set()
        return "break"

    def _choose_game_from_row(self, event: tk.Event) -> str | None:
        if iid := self._game_tree.identify_row(event.y):
            self._game_tree.selection_set(iid)
            return self._catalog_add("priority")
        return None

    def _catalog_selection_changed(self) -> None:
        game = self._selected_game()
        priority = bool(game) and game not in self._settings.priority and game not in self._settings.exclude
        exclude = bool(game) and game not in self._settings.exclude
        self._catalog_buttons["priority"].configure(state="normal" if priority else "disabled")
        self._catalog_buttons["exclude"].configure(state="normal" if exclude else "disabled")

    def _catalog_add(self, target: str) -> str:
        if game := self._selected_game():
            if target == "priority":
                self.add_priority_game(game)
            else:
                self._add_excluded_game(game)
        return "break"

    def _on_game_scroll(self, scroll: ttk.Scrollbar, first: str, last: str) -> None:
        scroll.set(first, last)
        self._queue_game_icons()

    def _queue_game_icons(self) -> None:
        if self._game_icon_after is None:
            self._game_icon_after = self._game_tree.after_idle(self._load_visible_game_icons)

    def _cancel_game_icons(self) -> None:
        if self._game_icon_after is not None:
            self._game_tree.after_cancel(self._game_icon_after)
            self._game_icon_after = None
        if self._game_icon_task is not None and not self._game_icon_task.done():
            self._game_icon_task.cancel()
        self._game_icon_task = None
        self._game_icon_window = ()

    def _load_visible_game_icons(self) -> None:
        self._game_icon_after = None
        if not self._game_tree.winfo_ismapped():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        rows = self._game_tree.get_children()
        start, stop = self._game_tree.yview()
        visible = tuple(
            self._game_rows[iid] for iid in rows[round(start * len(rows)):ceil(stop * len(rows))]
            if self._game_rows[iid] in self._game_art
        )
        if visible == self._game_icon_window:
            return
        self._cancel_game_icons()
        self._game_icon_window = visible
        if visible:
            self._game_icon_task = loop.create_task(self._fetch_game_icons(visible))

    async def _fetch_game_icons(self, games: tuple[str, ...]) -> None:
        for name in games:
            if name not in self._game_icons:
                try:
                    self._game_icons[name] = await self._manager._cache.get(
                        self._game_art[name], size=(24, 30)
                    )
                except (OSError, tk.TclError):
                    continue
            if not self._game_tree.winfo_exists():
                return
            for iid, row_name in self._game_rows.items():
                if row_name == name:
                    self._game_tree.item(iid, image=self._game_icons[name])


    def clear_selection(self) -> None:
        self._priority_list.selection_clear(0, "end")
        self._exclude_list.selection_clear(0, "end")

    def _refresh_game_profile_choices(self) -> None:
        names = self._profile_store.names
        self._profile_combo.configure(values=names)
        state = "normal" if names else "disabled"
        self._profile_apply_button.configure(state=state)
        self._profile_delete_button.configure(state=state)

    def save_game_profile(self) -> None:
        name = self._profile_name.get().strip()
        if not name:
            self._profile_status.set(_("gui", "settings", "profiles", "name_required"))
            return
        try:
            profile = self._profile_store.save_profile(
                name,
                self._settings.priority,
                self._settings.exclude,
            )
        except ProfileLimitError:
            self._profile_status.set(
                _("gui", "settings", "profiles", "limit").format(
                    limit=self._profile_store.MAX_PROFILES
                )
            )
            return
        except (OSError, ValueError):
            logger.exception("Unable to save a game profile")
            self._profile_status.set(_("gui", "settings", "profiles", "save_error"))
            return
        self._profile_name.set(profile.name)
        self._refresh_game_profile_choices()
        self._profile_status.set(
            _("gui", "settings", "profiles", "saved").format(name=profile.name)
        )

    def apply_game_profile(self) -> None:
        profile = self._profile_store.get(self._profile_name.get())
        if profile is None:
            self._profile_status.set(_("gui", "settings", "profiles", "select"))
            return
        changed = apply_game_profile(self._settings, profile)
        if changed:
            self._priority_list.delete(0, "end")
            self._priority_list.insert("end", *self._settings.priority)
            self._exclude_list.delete(0, "end")
            self._exclude_list.insert("end", *sorted(self._settings.exclude))
            self.update_priority_choices()
            self.update_excluded_choices()
            self._manager._twitch.change_state(State.INVENTORY_FETCH)
            message = "applied"
        else:
            message = "already_active"
        self._profile_status.set(
            _("gui", "settings", "profiles", message).format(name=profile.name)
        )

    def delete_game_profile(self) -> None:
        name = self._profile_name.get().strip()
        profile = self._profile_store.get(name)
        if profile is None or not self._profile_store.delete_profile(name):
            self._profile_status.set(_("gui", "settings", "profiles", "select"))
            return
        self._profile_name.set("")
        self._refresh_game_profile_choices()
        self._profile_status.set(
            _("gui", "settings", "profiles", "deleted").format(name=profile.name)
        )

    def update_dark_mode(self) -> None:
        self._settings.dark_mode = bool(self._vars["dark_mode"].get())
        self._manager.apply_theme(self._settings.dark_mode)

    def _get_self_path(self) -> str:
        # NOTE: we need double quotes in case the path contains spaces
        return f'"{SELF_PATH.resolve()!s}"'

    def _get_autostart_path(self) -> str:
        flags: list[str] = []
        # if applicable, include the current logging level as well
        for lvl_idx, lvl_value in LOGGING_LEVELS.items():
            if lvl_value == self._settings.logging_level:
                if lvl_idx > 0:
                    flags.append(f"-{'v' * lvl_idx}")
                break
        if self._vars["tray"].get():
            flags.append("--tray")
        if not IS_PACKAGED:
            # non-packaged autostart has to be done through the venv path pythonw
            return f"\"{SCRIPTS_PATH / 'pythonw'!s}\" {self._get_self_path()} {' '.join(flags)}"
        return f"{self._get_self_path()} {' '.join(flags)}"

    def _get_linux_autostart_filepath(self) -> Path:
        autostart_folder: Path = Path("~/.config/autostart").expanduser()
        if (config_home := os.environ.get("XDG_CONFIG_HOME")) is not None:
            config_autostart: Path = Path(config_home, "autostart").expanduser()
            if config_autostart.exists():
                autostart_folder = config_autostart
        return autostart_folder / f"{self.AUTOSTART_NAME}.desktop"

    def _get_mac_autostart_filepath(self) -> Path:
        return Path(
            Path.home(), f"Library/LaunchAgents/com.devilxd.{self.AUTOSTART_NAME.lower()}.plist"
        )

    def _query_autostart(self) -> bool:
        if sys.platform == "win32":
            with RegistryKey(self.AUTOSTART_KEY, read_only=True) as key:
                try:
                    value_type, value = key.get(self.AUTOSTART_NAME)
                except ValueNotFound:
                    return False
                # TODO: Consider deleting the old value to avoid autostart errors
                return (
                    value_type is ValueType.REG_SZ
                    and self._get_self_path() in value
                )
        elif sys.platform == "linux":
            autostart_file: Path = self._get_linux_autostart_filepath()
            if not autostart_file.exists():
                return False
            with autostart_file.open('r', encoding="utf8") as file:
                # TODO: Consider deleting the old file to avoid autostart errors
                return self._get_self_path() in file.read()
        elif sys.platform == "darwin":
            plist_file = self._get_mac_autostart_filepath()
            if not plist_file.exists():
                return False
            with plist_file.open('r', encoding="utf8") as file:
                return str(SELF_PATH.resolve()) in file.read()

    def update_autostart(self) -> None:
        enabled = bool(self._vars["autostart"].get())
        self._settings.autostart_tray = bool(self._vars["tray"].get())
        if sys.platform == "win32":
            if enabled:
                with RegistryKey(self.AUTOSTART_KEY) as key:
                    key.set(
                        self.AUTOSTART_NAME,
                        ValueType.REG_SZ,
                        self._get_autostart_path(),
                    )
            else:
                with RegistryKey(self.AUTOSTART_KEY) as key:
                    key.delete(self.AUTOSTART_NAME, silent=True)
        elif sys.platform == "linux":
            autostart_file: Path = self._get_linux_autostart_filepath()
            if enabled:
                file_contents: str = dedent(
                    f"""
                    [Desktop Entry]
                    Type=Application
                    Name=DropForge
                    Description=Manage Twitch drops with DropForge
                    Exec=sh -c '{self._get_autostart_path()}'
                    """
                )
                with autostart_file.open('w', encoding="utf8") as file:
                    file.write(file_contents)
            else:
                autostart_file.unlink(missing_ok=True)
        elif sys.platform == "darwin":
            plist_file = self._get_mac_autostart_filepath()

            if enabled:
                command_parts = shlex.split(self._get_autostart_path())
                plist_data = {
                    "Label": f"com.devilxd.{self.AUTOSTART_NAME.lower()}",
                    "ProgramArguments": command_parts,
                    "RunAtLoad": True,
                }
                plist_file.parent.mkdir(parents=True, exist_ok=True)
                with plist_file.open("wb") as file:
                    plistlib.dump(plist_data, file)
            else:
                plist_file.unlink(missing_ok=True)

    def update_excluded_choices(self) -> None:
        self._exclude_entry.config(
            values=sorted(self._game_names.difference(self._settings.exclude))
        )
        if hasattr(self, "_game_tree"):
            self._refresh_game_catalog()

    def update_priority_choices(self) -> None:
        self._priority_entry.config(
            values=sorted(self._game_names.difference(self._settings.priority, self._settings.exclude))
        )
        if hasattr(self, "_game_tree"):
            self._refresh_game_catalog()

    def set_games(self, games: set[Game]) -> None:
        self._game_names.update(game.name for game in games)
        for campaign in getattr(self._manager._twitch, "inventory", ()):
            name = campaign.game.name
            if self._game_art.get(name) != campaign.image_url:
                self._game_icons.pop(name, None)
                self._game_art[name] = campaign.image_url
        self.update_excluded_choices()
        self.update_priority_choices()

    def add_priority_game(self, game_name: str) -> bool:
        if not add_game_to_priority(
            game_name,
            self._settings.priority,
            self._settings.exclude,
        ):
            return False
        self._priority_list.insert("end", game_name)
        self._priority_list.see("end")
        self._settings.alter()
        self.update_priority_choices()
        return True

    def remove_priority_game(self, game_name: str) -> bool:
        if not remove_game_from_priority(game_name, self._settings.priority):
            return False
        self._priority_list.delete(0, "end")
        self._priority_list.insert("end", *self._settings.priority)
        self._settings.alter()
        self.update_priority_choices()
        return True

    def priority_add(self) -> None:
        game_name = self._resolve_game_name(self._priority_entry.get())
        if not game_name:
            # prevent adding empty strings
            return
        self._priority_entry.clear()
        if not self.add_priority_game(game_name) and game_name in self._settings.priority:
            existing_idx = self._settings.priority.index(game_name)
            self._priority_list.selection_set(existing_idx)
            self._priority_list.see(existing_idx)

    def _priority_idx(self) -> int | None:
        selection: tuple[int, ...] = self._priority_list.curselection()
        if not selection:
            return None
        return selection[0]

    def priority_move(self, amount: int) -> None:
        # amount > 0 = up, amount < 0 = down
        idx: int | None = self._priority_idx()
        max_idx: int = self._priority_list.size() - 1
        if (
            idx is None
            or amount == 0
            or amount > 0 and idx == 0
            or amount < 0 and idx == max_idx
        ):
            return
        insert_idx: int = idx - amount
        if insert_idx <= 0:
            insert_idx = 0
        elif insert_idx >= max_idx:
            insert_idx = max_idx

        item: str = self._priority_list.get(idx)
        self._priority_list.delete(idx)
        self._priority_list.insert(insert_idx, item)
        # reselect the item and scroll the list if needed
        self._priority_list.selection_set(insert_idx)
        self._priority_list.see(insert_idx)
        # update the underlying settings list too
        self._settings.priority.pop(idx)
        self._settings.priority.insert(insert_idx, item)
        self._settings.alter()

    def priority_delete(self) -> None:
        idx: int | None = self._priority_idx()
        if idx is None:
            return
        self.remove_priority_game(self._settings.priority[idx])

    def priority_mode(self, event: tk.Event[ttk.Combobox]) -> None:
        mode_name: str = self._vars["priority_mode"].get()
        for value, name in self.PRIORITY_MODES.items():
            if mode_name == name:
                self._settings.priority_mode = value
                break

    def exclude_add(self) -> None:
        game_name = self._resolve_game_name(self._exclude_entry.get())
        if not game_name:
            # prevent adding empty strings
            return
        self._exclude_entry.clear()
        self._add_excluded_game(game_name)

    def _resolve_game_name(self, typed: str) -> str:
        typed = typed.strip()
        if typed in self._game_names:
            return typed
        for name in self._game_names:
            if name.casefold() == typed.casefold():
                return name
        return typed

    def _add_excluded_game(self, game_name: str) -> None:
        if game_name not in self._settings.exclude:
            self._settings.exclude.add(game_name)
            self._settings.alter()
            # insert it alphabetically
            for i, item in enumerate(self._exclude_list.get(0, "end")):
                if game_name < item:
                    self._exclude_list.insert(i, game_name)
                    self._exclude_list.see(i)
                    break
            else:
                self._exclude_list.insert("end", game_name)
                self._exclude_list.see("end")
            self.update_excluded_choices()
            self.update_priority_choices()
        else:
            # it was already there, select it
            for i, item in enumerate(self._exclude_list.get(0, "end")):
                if item == game_name:
                    existing_idx = i
                    break
            else:
                # something went horribly wrong and it's not there after all - just return
                return
            self._exclude_list.selection_set(existing_idx)
            self._exclude_list.see(existing_idx)

    def exclude_delete(self) -> None:
        selection: tuple[int, ...] = self._exclude_list.curselection()
        if not selection:
            return None
        idx: int = selection[0]
        item: str = self._exclude_list.get(idx)
        if item in self._settings.exclude:
            self._exclude_list.delete(idx)
            self._settings.exclude.discard(item)
            self._settings.alter()
            self.update_excluded_choices()
            self.update_priority_choices()


class HelpTab:
    WIDTH = 800

    def __init__(self, manager: GUIManager, master: ttk.Widget):
        self._twitch = manager._twitch
        master.rowconfigure(0, weight=1)
        master.columnconfigure(0, weight=1)
        # use a frame to center the content within the tab
        center_frame = ttk.Frame(master)
        center_frame.grid(column=0, row=0)
        # use a frame for the bottom row specifically
        bottom_frame = ttk.Frame(master)
        bottom_frame.grid(column=0, row=1, sticky="nsew")
        irow = 0
        # About
        about = ttk.LabelFrame(center_frame, padding=(4, 0, 4, 4), text="About")
        about.grid(column=0, row=(irow := irow + 1), sticky="nsew", padx=2)
        about.columnconfigure(2, weight=1)
        # About - created by
        ttk.Label(
            about, text="Application created by: ", anchor="e"
        ).grid(column=0, row=0, sticky="nsew")
        LinkLabel(
            about, link="https://github.com/DevilXD", text="DevilXD"
        ).grid(column=1, row=0, sticky="nsew")
        # About - repo link
        ttk.Label(about, text="Repository: ", anchor="e").grid(column=0, row=1, sticky="nsew")
        LinkLabel(
            about,
            link="https://github.com/DevilXD/TwitchDropsMiner",
            text="https://github.com/DevilXD/TwitchDropsMiner",
        ).grid(column=1, row=1, sticky="nsew")
        # About - donate
        ttk.Separator(
            about, orient="horizontal"
        ).grid(column=0, row=2, columnspan=3, sticky="nsew")
        ttk.Label(about, text="Donate: ", anchor="e").grid(column=0, row=3, sticky="nsew")
        LinkLabel(
            about,
            link="https://www.buymeacoffee.com/DevilXD",
            text=(
                "If you like the application and found it useful, "
                "please consider donating a small amount of money to support me. Thank you!"
            ),
            wraplength=self.WIDTH,
        ).grid(column=1, row=3, sticky="nsew")
        # Useful links
        links = ttk.LabelFrame(
            center_frame, padding=(4, 0, 4, 4), text=_("gui", "help", "links", "name")
        )
        links.grid(column=0, row=(irow := irow + 1), sticky="nsew", padx=2)
        LinkLabel(
            links,
            link="https://www.twitch.tv/drops/inventory",
            text=_("gui", "help", "links", "inventory"),
        ).grid(column=0, row=0, sticky="nsew")
        LinkLabel(
            links,
            link="https://www.twitch.tv/drops/campaigns",
            text=_("gui", "help", "links", "campaigns"),
        ).grid(column=0, row=1, sticky="nsew")
        ttk.Label(
            links,
            text=_("gui", "help", "shortcuts").format(modifier=Notebook.SHORTCUT_LABEL),
            style="Muted.TLabel",
            wraplength=self.WIDTH,
        ).grid(column=0, row=2, sticky="w", pady=(4, 0))
        # How It Works
        howitworks = ttk.LabelFrame(
            center_frame, padding=(4, 0, 4, 4), text=_("gui", "help", "how_it_works")
        )
        howitworks.grid(column=0, row=(irow := irow + 1), sticky="nsew", padx=2)
        ttk.Label(
            howitworks, text=_("gui", "help", "how_it_works_text"), wraplength=self.WIDTH
        ).grid(sticky="nsew")
        getstarted = ttk.LabelFrame(
            center_frame, padding=(4, 0, 4, 4), text=_("gui", "help", "getting_started")
        )
        getstarted.grid(column=0, row=(irow := irow + 1), sticky="nsew", padx=2)
        ttk.Label(
            getstarted, text=_("gui", "help", "getting_started_text"), wraplength=self.WIDTH
        ).grid(sticky="nsew")

        # Invalidate button
        invalidate_frame = ttk.Frame(bottom_frame)
        bottom_frame.columnconfigure(0, weight=1)  # center within the column
        invalidate_frame.grid(column=0, row=0, sticky="nse")
        ttk.Label(
            invalidate_frame, text=_("gui", "help", "invalidate", "text")
        ).grid(column=0, row=0)
        self._invalidate_button: ttk.Button = ttk.Button(
            invalidate_frame,
            text=_("gui", "help", "invalidate", "button"),
            command=self.invalidate_token,
            state="disabled",
        )
        self._invalidate_button.grid(column=1, row=0)

    def invalidate_token(self) -> None:
        # sync to async bridge
        asyncio.create_task(task_wrapper(self._invalidate_token)())

    async def _invalidate_token(self) -> None:
        auth_state = await self._twitch.get_auth()
        async with self._twitch.request(
            "POST",
            "https://id.twitch.tv/oauth2/revoke",
            data={
                "client_id": self._twitch._client_type.CLIENT_ID,
                "token": auth_state.access_token,
            }
        ) as response:
            if response.status == 200:
                auth_state.invalidate(delete_cookies=True)
            else:
                logger.error(f"Failed to invalidate the auth token: {response.status}")
        self._twitch.change_state(State.RESTART)


##########################################
# GUI DEFINITION END / GUI MANAGER START #
##########################################


class AchievementJournal:
    """Searchable local record of confirmed drop claims."""

    COLUMNS = ("claimed_at", "game", "campaign", "reward")
    PERIODS = ("all", "today", "week", "session")

    def __init__(
        self,
        manager: GUIManager,
        master: ttk.Widget,
        *,
        store: ClaimHistoryStore | None = None,
    ):
        self._manager = manager
        self._store = store or ClaimHistoryStore()
        self._search = StringVar(master)
        self._search.trace_add("write", lambda *_: self.refresh())

        master.columnconfigure(0, weight=1)
        master.rowconfigure(4, weight=1)
        header = ttk.Frame(master, style="Page.TFrame")
        header.grid(column=0, row=0, sticky="ew", pady=(2, 15))
        header.columnconfigure(0, weight=1)
        ttk.Label(
            header,
            text=_("gui", "history", "title"),
            style="SuiteTitle.TLabel",
        ).grid(column=0, row=0, sticky="w")
        ttk.Label(
            header,
            text=_("gui", "history", "subtitle"),
            style="Muted.TLabel",
        ).grid(column=0, row=1, sticky="w", pady=(3, 0))

        self._stats: dict[str, StringVar] = {
            key: StringVar(master, value="0")
            for key in ("total", "today", "session")
        }
        stats_frame = ttk.Frame(master, style="Page.TFrame")
        stats_frame.grid(column=0, row=1, sticky="ew", pady=(0, 13))
        for column, key in enumerate(("total", "today", "session")):
            stats_frame.columnconfigure(column, weight=1, uniform="history-stats")
            card = ttk.Frame(
                stats_frame,
                style="Card.TFrame",
                padding=(15, 11),
                relief="solid",
                borderwidth=1,
            )
            card.grid(column=column, row=0, sticky="ew", padx=(4, 4))
            ttk.Label(
                card,
                text=_("gui", "history", key),
                style="Overline.TLabel",
            ).grid(column=0, row=0, sticky="w")
            ttk.Label(
                card,
                textvariable=self._stats[key],
                style="HeroPercent.TLabel",
            ).grid(column=0, row=1, sticky="w", pady=(2, 0))

        toolbar = ttk.Frame(master, style="Page.TFrame")
        toolbar.grid(column=0, row=2, sticky="ew", pady=(1, 6))
        toolbar.columnconfigure(1, weight=1)
        ttk.Label(toolbar, text=_("gui", "history", "search")).grid(
            column=0, row=0, sticky="w", padx=(0, 8)
        )
        self._search_entry = ttk.Entry(toolbar, textvariable=self._search, width=20)
        self._search_entry.grid(column=1, row=0, sticky="ew")
        self._search_entry.bind("<Escape>", self._clear_search)
        ttk.Button(
            toolbar,
            text="×",
            width=3,
            command=lambda: self._search.set(""),
        ).grid(column=2, row=0, padx=6)
        ttk.Label(toolbar, text=_("gui", "history", "period")).grid(
            column=3, row=0, sticky="w", padx=(8, 6)
        )
        self._period = ttk.Combobox(
            toolbar,
            values=tuple(_("gui", "history", f"period_{period}") for period in self.PERIODS),
            state="readonly",
            exportselection=False,
            width=17,
        )
        self._period.current(0)
        self._period.grid(column=4, row=0, padx=(0, 10))
        self._period.bind("<<ComboboxSelected>>", lambda _event: self.refresh())
        ttk.Button(
            toolbar,
            text=_("gui", "history", "export"),
            command=self.export_csv,
        ).grid(column=5, row=0, sticky="e")

        self._result_count = ttk.Label(master, text="", style="Muted.TLabel")
        self._result_count.grid(column=0, row=3, sticky="w", pady=(0, 5))
        table_frame = ttk.Frame(master, style="Card.TFrame", padding=1)
        table_frame.grid(column=0, row=4, sticky="nsew")
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        scroll = ttk.Scrollbar(table_frame, orient="vertical")
        self._table = ttk.Treeview(
            table_frame,
            columns=self.COLUMNS,
            show="headings",
            selectmode="browse",
            yscrollcommand=scroll.set,
        )
        scroll.config(command=self._table.yview)
        for column, key, width, stretch in (
            ("claimed_at", "time", 145, False),
            ("game", "game", 180, True),
            ("campaign", "campaign", 260, True),
            ("reward", "reward", 300, True),
        ):
            self._table.heading(
                column,
                text=_("gui", "history", f"column_{key}"),
                anchor="w",
            )
            self._table.column(
                column,
                width=width,
                minwidth=95,
                stretch=stretch,
                anchor="w",
            )
        self._table.grid(column=0, row=0, sticky="nsew")
        scroll.grid(column=1, row=0, sticky="ns")
        self.refresh()
        master.bind("<Map>", lambda _event: self.refresh(), add="+")

    def focus_search(self) -> None:
        self._search_entry.focus_set()
        self._search_entry.selection_range(0, "end")
        self._search_entry.icursor("end")

    def _clear_search(self, _event: tk.Event) -> str:
        self._search.set("")
        return "break"

    @staticmethod
    def _date_text(record: ClaimRecord) -> str:
        return record.claimed_at.astimezone().strftime("%d/%m/%Y %H:%M")

    def record_claim(self, campaign: DropsCampaign, drop: TimedDrop) -> None:
        if self._store.record_claim(campaign, drop) is not None:
            self.refresh()

    def refresh(self) -> None:
        records = self._store.records
        local_today = datetime.now().astimezone().date()
        session_started = self._manager._session_started
        self._stats["total"].set(str(len(records)))
        self._stats["today"].set(
            str(sum(record.claimed_at.astimezone().date() == local_today for record in records))
        )
        self._stats["session"].set(
            str(sum(record.claimed_at >= session_started for record in records))
        )

        period_index = self._period.current()
        period = self.PERIODS[period_index] if period_index >= 0 else "all"
        if period == "today":
            records = tuple(
                record for record in records if record.claimed_at.astimezone().date() == local_today
            )
        elif period == "week":
            first_day = local_today - timedelta(days=6)
            records = tuple(
                record for record in records
                if first_day <= record.claimed_at.astimezone().date() <= local_today
            )
        elif period == "session":
            records = tuple(record for record in records if record.claimed_at >= session_started)

        query = self._search.get().strip().casefold()
        if query:
            records = tuple(
                record
                for record in records
                if query
                in " ".join(
                    (
                        self._date_text(record),
                        record.game,
                        record.campaign,
                        record.reward,
                    )
                ).casefold()
            )
        self._table.delete(*self._table.get_children())
        for record in reversed(records):
            self._table.insert(
                "",
                "end",
                iid=record.record_id,
                values=(
                    self._date_text(record),
                    record.game,
                    record.campaign,
                    record.reward,
                ),
            )
        if not self._store.records:
            result_text = _("gui", "history", "empty")
        elif not records:
            result_text = _("gui", "history", "no_match")
        else:
            result_text = _("gui", "history", "count").format(count=len(records))
        self._result_count.config(text=result_text)

    def export_csv(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self._manager._root,
            title=_("gui", "history", "export_title"),
            initialfile=_("gui", "history", "export_filename"),
            defaultextension=".csv",
            filetypes=(("CSV", "*.csv"),),
        )
        if not path:
            return
        try:
            self._store.export_csv(Path(path))
        except OSError:
            logger.exception("Unable to export the local drop history")
            self._result_count.config(text=_("gui", "history", "export_error"))
        else:
            self._result_count.config(
                text=_("gui", "history", "exported").format(
                    count=len(self._store.records)
                )
            )


class GUIManager:
    def __init__(self, twitch: Twitch):
        self._twitch: Twitch = twitch
        self._session_started = datetime.now(timezone.utc)
        self._poll_task: asyncio.Task[NoReturn] | None = None
        self._close_requested = asyncio.Event()
        self._close_dialog: tk.Toplevel | None = None
        self._diagnostics_window: tk.Toplevel | None = None
        self._hud_window: MiniHUD | None = None
        self._root = root = Tk(className=WINDOW_TITLE)
        # withdraw immediately to prevent the window from flashing
        self._root.withdraw()
        # root.resizable(False, True)
        set_root_icon(root, resource_path("icons/dropforge.ico"))
        root.title(f"{WINDOW_TITLE}  •  {__version__}")
        root.bind_all("<KeyPress-Escape>", self.unfocus)  # pressing ESC unfocuses selection
        # Image cache for displaying images
        self._cache = ImageCache(self)

        # style adjustements
        self._style = style = ttk.Style(root)
        # fix treeview's background color from tags not working (also see '_fixed_map')
        style.map(
            "Treeview",
            foreground=self._fixed_map("foreground"),
            background=self._fixed_map("background"),
        )
        # Preserve the theme's checkbox label and keyboard-focus layout.
        # The Windows light theme clips the label if its focus container is removed.
        # label style - green, yellow and red text
        style.configure("green.TLabel", foreground="green")
        style.configure("yellow.TLabel", foreground="goldenrod")
        style.configure("red.TLabel", foreground="red")
        # fonts storage
        self._fonts: dict[str, Font] = {}
        # end of style changes

        root_frame = ttk.Frame(root, padding=0)
        root_frame.grid(column=0, row=0, sticky="nsew")
        root.rowconfigure(0, weight=1)
        root.columnconfigure(0, weight=1)
        # Notebook
        self.tabs = Notebook(self, root_frame)
        # Tray action stays in the navigation rail, separate from the active page.
        self.tray = TrayIcon(self, self.tabs.tray_slot)
        # The original controls stay together in the Activity tab.
        overview_frame = ttk.Frame(self.tabs.page_host, style="Overview.TFrame", padding=(16, 8))
        self.tabs.add_tab(overview_frame, name="Início" if _.current == "Português" else "Home")
        activity_page = ttk.Frame(self.tabs.page_host, style="Suite.TFrame", padding=(16,10))
        activity_page.columnconfigure(0, weight=1)
        activity_page.rowconfigure(1, weight=1)
        monitor_host = ttk.Frame(activity_page, style="Suite.TFrame")
        monitor_host.grid(row=0, column=0, sticky="ew", pady=(0,8))
        main_frame = ttk.Frame(activity_page, style="Page.TFrame", padding=0)
        main_frame.grid(row=1, column=0, sticky="nsew")
        main_frame.columnconfigure(0, weight=1)
        main_frame.columnconfigure(2, weight=4)
        # Keep the connection readout at its requested width. ConsoleOutput's
        # weighted row absorbs changes in height.
        self.status = StatusBar(self, main_frame)
        self.websockets = WebsocketStatus(self, main_frame)
        self.login = LoginForm(self, main_frame)
        self.progress = CampaignProgress(self, main_frame)
        self.output = ConsoleOutput(self, main_frame)
        self.channels = ChannelList(self, main_frame)
        # Inventory tab
        inv_frame = ttk.Frame(self.tabs.page_host, style="Page.TFrame", padding=12)
        self.inv = InventoryOverview(self, inv_frame)
        self.tabs.add_tab(
            inv_frame, name=_("gui", "tabs", "inventory"), search=self.inv.focus_search
        )
        # Settings tab
        settings_frame = ttk.Frame(self.tabs.page_host, style="Page.TFrame", padding=12)
        self.settings = SettingsPanel(self, settings_frame)
        self.tabs.add_tab(
            settings_frame,
            name=_("gui", "tabs", "settings"),
            search=self.settings.focus_game_search,
        )
        # Help tab
        help_frame = ttk.Frame(self.tabs.page_host, style="Page.TFrame", padding=12)
        self.help = HelpTab(self, help_frame)
        self.tabs.add_tab(help_frame, name=_("gui", "tabs", "help"))
        history_frame = ttk.Frame(self.tabs.page_host, style="Page.TFrame", padding=12)
        self.history = AchievementJournal(self, history_frame)
        self.tabs.add_tab(
            history_frame, name=_("gui", "tabs", "history"), search=self.history.focus_search
        )
        activity_index = len(self.tabs._pages)
        self.tabs.add_tab(activity_page, name=suite_locale("Monitoramento", "Monitoring"))
        self.monitor_header = MonitorHeader(self, monitor_host)
        self.overview = Overview(self, overview_frame, version=__version__,
                                 open_activity=partial(self.tabs.select_tab, activity_index))
        self._pending_catalog = None
        self.install_suite_views()
        # clamp minimum window size (update geometry first)
        root.update_idletasks()
        root.minsize(
            width=max(root.winfo_reqwidth(), 1080),
            height=max(root.winfo_reqheight(), 720),
        )
        root.geometry("1320x800")
        self._last_normal_geometry: WindowGeometry | None = None
        self._pending_window_position: tuple[int, int] | None = None
        root.bind("<Configure>", self._record_window_geometry, add="+")
        root.bind("<Map>", self._on_window_mapped, add="+")
        self._restore_window_geometry()
        # register logging handler
        self._handler = _TKOutputHandler(self)
        self._handler.setFormatter(OUTPUT_FORMATTER)
        logger = logging.getLogger("TwitchDrops")
        logger.addHandler(self._handler)
        if (logging_level := logger.getEffectiveLevel()) < logging.ERROR:
            self.print(f"Logging level: {logging.getLevelName(logging_level)}")
        root.protocol("WM_DELETE_WINDOW", self.request_window_close)
        if sys.platform == "win32":
            # NOTE: this root.update() is required for the below to work - don't remove
            root.update()
            self._message_map = {
                # Allow Windows to proceed. Only request exit once it commits to ending
                # the session, not while another app could still cancel the shutdown.
                win32con.WM_QUERYENDSESSION: self._allow_windows_shutdown,
                win32con.WM_ENDSESSION: self._on_windows_end_session,
            }
            self.old_wnd_proc = win32gui.SetWindowLong(
                self._handle, win32con.GWL_WNDPROC, self.wnd_proc
            )
        # Save current theme and apply palette after widgets are created
        try:
            self._orig_theme_name = self._style.theme_use()
        except Exception:
            self._orig_theme_name = ''
        self.apply_theme(self._twitch.settings.dark_mode)
        # stay hidden in tray if needed, otherwise show the window when everything's ready
        if self._twitch.settings.tray and sys.platform != "darwin":
            # NOTE: this starts the tray icon thread
            self._root.after_idle(self.tray.minimize)
        else:
            self._root.after_idle(self._show_window)

    # https://stackoverflow.com/questions/56329342/tkinter-treeview-background-tag-not-working
    def _fixed_map(self, option):
        # Fix for setting text colour for Tkinter 8.6.9
        # From: https://core.tcl.tk/tk/info/509cafafae
        #
        # Returns the style map for 'option' with any styles starting with
        # ('!disabled', '!selected', ...) filtered out.

        # style.map() returns an empty list for missing options, so this
        # should be future-safe.
        return [
            elm for elm in self._style.map("Treeview", query_opt=option)
            if elm[:2] != ("!disabled", "!selected")
        ]

    def wnd_proc(self, hwnd, msg, w_param, l_param):
        """
        This function serves as a message processor for all messages sent
        to the application by Windows.
        """
        if msg == win32con.WM_DESTROY:
            win32api.SetWindowLong(self._handle, win32con.GWL_WNDPROC, self.old_wnd_proc)
        if msg in self._message_map:
            return self._message_map[msg](w_param, l_param)
        return win32gui.CallWindowProc(self.old_wnd_proc, hwnd, msg, w_param, l_param)

    @cached_property
    def _handle(self) -> int:
        return int(self._root.wm_frame(), 16)

    @property
    def running(self) -> bool:
        return self._poll_task is not None

    @property
    def close_requested(self) -> bool:
        return self._close_requested.is_set()

    async def wait_until_closed(self):
        # wait until the user closes the window
        await self._close_requested.wait()

    async def coro_unless_closed(self, coro: abc.Awaitable[_T]) -> _T:
        # In Python 3.11, we need to explicitly wrap awaitables
        tasks = [asyncio.ensure_future(coro), asyncio.ensure_future(self._close_requested.wait())]
        done: set[asyncio.Task[Any]]
        pending: set[asyncio.Task[Any]]
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        if self._close_requested.is_set():
            raise ExitRequest()
        return await next(iter(done))

    def prevent_close(self):
        self._close_requested.clear()

    def start(self):
        if self._poll_task is None:
            self._poll_task = asyncio.create_task(self._poll())
        # self.progress.start_timer()

    def stop(self):
        self.progress.stop_timer()
        if self._poll_task is not None:
            self._poll_task.cancel()
            self._poll_task = None

    async def _poll(self):
        """
        This runs the Tkinter event loop via asyncio instead of calling mainloop.
        0.05s gives similar performance and CPU usage.
        Not ideal, but the simplest way to avoid threads, thread safety,
        loop.call_soon_threadsafe, futures and all of that.

        Uses TKINTER_DONT_WAIT to prevent Tcl/Tk from hanging inside native
        system calls (e.g. X11/Wayland input contexts) during heavy UI redraws.
        """
        do_one_event = self._root.dooneevent
        # TKINTER_DONT_WAIT (1 << 1) tells Tcl to return immediately
        # if no events are ready in the queue.
        DONT_WAIT = 1 << 1

        while True:
            try:
                # Drain pending Tk events non-blockingly
                while do_one_event(DONT_WAIT):
                    pass
            except tk.TclError:
                # Root window was destroyed
                break
            await asyncio.sleep(0.05)

        self._poll_task = None

    def install_suite_views(self):
        from dropforge_campaign_views import CampaignsView, RewardsView
        from dropforge_settings_views import enhance_settings
        from dropforge_utility_views import AgendaView, DiagnosticsView, HelpView

        self._settings_presentation = enhance_settings(self.settings, hide_section_tabs=True)
        self._suite_id = {}
        self._suite_views = {}
        def add(key, name, view_type):
            frame = ttk.Frame(self.tabs.page_host, style="Suite.TFrame", padding=(16,10))
            view = view_type(self, frame)
            self._suite_id[key] = len(self.tabs._pages)
            self._suite_views[key] = view
            self.tabs.add_tab(frame, name=name, search=getattr(view, "focus_search", None))
            return self._suite_id[key]

        campaigns = add("campaigns", suite_locale("Campanhas", "Campaigns"), CampaignsView)
        inventory = add("inventory", suite_locale("Inventário", "Inventory"), RewardsView)
        projects = add("projects", suite_locale("Projetos", "Projects"), ProjectsView)
        agenda = add("agenda", suite_locale("Agenda", "Schedule"), AgendaView)
        diagnostics = add("diagnostics", suite_locale("Diagnóstico", "Diagnostics"), DiagnosticsView)
        help_index = add("help", suite_locale("Ajuda", "Help"), HelpView)
        routes = [
            ("home", suite_locale("Início", "Home"), (0,), None, partial(self.tabs.select_tab,0)),
            ("campaigns", suite_locale("Campanhas", "Campaigns"), (campaigns,), None, self.open_campaigns),
            ("inventory", suite_locale("Inventário", "Inventory"), (1,inventory), None, self.open_rewards),
            ("games", suite_locale("Jogos", "Games"), (2,), "games", self.open_games),
            ("projects", suite_locale("Projetos", "Projects"), (projects,), None, partial(self.tabs.select_tab,projects)),
            ("monitor", suite_locale("Monitoramento", "Monitoring"), (5,), None, self.open_monitoring),
            ("account", suite_locale("Conta", "Account"), (2,), "account", self.open_account),
            ("history", suite_locale("Histórico", "History"), (4,), None, partial(self.tabs.select_tab,4)),
            ("agenda", suite_locale("Agenda", "Schedule"), (agenda,), None, partial(self.tabs.select_tab,agenda)),
            ("diagnostics", suite_locale("Diagnóstico", "Diagnostics"), (diagnostics,), None, partial(self.tabs.select_tab,diagnostics)),
            ("settings", suite_locale("Configurações", "Settings"), (2,), "preferences", self.open_preferences),
            ("help", suite_locale("Ajuda", "Help"), (3,help_index), None, partial(self.tabs.select_tab,help_index)),
        ]
        self.tabs.install_suite_links(routes, search_default=inventory)
        self.tabs.show_connection(self.login._account_connected)
        self.tabs.add_view_event(lambda _event:self.refresh_suite_view())

    def refresh_suite_view(self):
        self._cancel_catalog_refresh()
        if self.tabs.current_tab() == 0:
            self.overview._sync()
            return
        for key,index in self._suite_id.items():
            if index == self.tabs.current_tab():
                refresh = getattr(self._suite_views[key],"refresh",None)
                if refresh is not None:
                    refresh()
                break

    def schedule_catalog_refresh(self):
        if hasattr(self,"_suite_id") and self._pending_catalog is None:
            self._pending_catalog = self._root.after_idle(self._run_scheduled_refresh)

    def _run_scheduled_refresh(self):
        self._pending_catalog = None
        self.refresh_suite_view()

    def _cancel_catalog_refresh(self):
        if self._pending_catalog is not None:
            self._root.after_cancel(self._pending_catalog)
            self._pending_catalog = None

    def inventory_art(self, campaign, drop=None):
        if drop is not None:
            return self.inv._reward_art.get(getattr(drop,"id",None))
        try:
            direct = self.inv._campaigns.get(campaign, {}).get("art")
        except TypeError:
            direct = None
        if direct is not None:
            return direct
        key = getattr(campaign,"id",None)
        if not key:
            return None
        # Inventory refresh may reconstruct an object with the same campaign id.
        for loaded,display in self.inv._campaigns.items():
            if getattr(loaded,"id",None)==key:
                return display.get("art")
        return None

    def open_campaigns(self):
        self.tabs.select_tab(self._suite_id["campaigns"])

    def open_campaign_details(self, campaign):
        self.open_campaigns()
        self._suite_views["campaigns"].show_details(campaign)

    def open_rewards(self):
        self.tabs.select_tab(self._suite_id["inventory"])

    def open_legacy_inventory(self):
        self.tabs.select_tab(1)

    def open_legacy_help(self):
        self.tabs.select_tab(3)

    def open_monitoring(self):
        self.tabs.select_tab(5)

    def _open_settings_section(self, section):
        self.tabs.select_tab(2)
        self.settings._show_section(section)
        self.tabs.sync_navigation()

    def open_games(self):
        self._open_settings_section("games")

    def open_account(self):
        self._open_settings_section("account")

    def open_preferences(self):
        self._open_settings_section("preferences")

    def _monitor_rectangles(self) -> list[tuple[int, int, int, int]]:
        if sys.platform == "win32":
            try:
                return [
                    tuple(int(value) for value in monitor[2])
                    for monitor in win32api.EnumDisplayMonitors()
                ]
            except Exception:
                pass

        try:
            left = self._root.winfo_vrootx()
            top = self._root.winfo_vrooty()
            width = self._root.winfo_vrootwidth()
            height = self._root.winfo_vrootheight()
        except tk.TclError:
            left = top = 0
            width = height = 0
        if width <= 1 or height <= 1:
            left = top = 0
            width = self._root.winfo_screenwidth()
            height = self._root.winfo_screenheight()
        return [(left, top, left + width, top + height)]

    def _restore_window_geometry(self) -> None:
        geometry = parse_window_geometry(self._twitch.settings.window_geometry)
        monitors = self._monitor_rectangles()
        if geometry is None or not window_geometry_is_visible(geometry, monitors):
            return

        width = geometry["width"]
        height = geometry["height"]
        x = geometry["x"]
        y = geometry["y"]
        try:
            self._root.geometry(f"{width}x{height}")
            if sys.platform == "win32":
                self._root.update_idletasks()
                left, top, right, bottom = win32gui.GetWindowRect(self._handle)
                outer_width = right - left
                outer_height = bottom - top
                virtual_right = self._root.winfo_vrootx() + self._root.winfo_vrootwidth()
                virtual_bottom = self._root.winfo_vrooty() + self._root.winfo_vrootheight()
                geometry_x = x if x >= 0 else x - (virtual_right - outer_width)
                geometry_y = y if y >= 0 else y - (virtual_bottom - outer_height)
                self._root.geometry(
                    f"{width}x{height}{geometry_x:+d}{geometry_y:+d}"
                )
                self._root.update_idletasks()
                self._pending_window_position = (x, y)
            else:
                self._root.geometry(f"{width}x{height}{x:+d}{y:+d}")
        except Exception:
            logger.warning("Unable to restore the saved window position", exc_info=True)
            return
        self._last_normal_geometry = geometry

    def _apply_pending_window_position(self) -> None:
        if self._pending_window_position is None:
            return
        x, y = self._pending_window_position
        try:
            win32gui.SetWindowPos(
                self._handle,
                win32con.HWND_TOP,
                x,
                y,
                0,
                0,
                win32con.SWP_NOSIZE | win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE,
            )
        except Exception:
            logger.warning("Unable to apply the saved window position", exc_info=True)
            return
        self._pending_window_position = None

    def _on_window_mapped(self, event: tk.Event) -> None:
        if event.widget is self._root and self._pending_window_position is not None:
            self._root.after(250, self._apply_pending_window_position)

    def _show_window(self) -> None:
        self._root.deiconify()
        if self._pending_window_position is not None:
            self._root.after(250, self._apply_pending_window_position)

    def _capture_window_geometry(self) -> None:
        try:
            if self._root.wm_state() != "normal":
                return
            x = self._root.winfo_x()
            y = self._root.winfo_y()
            if sys.platform == "win32":
                x, y, _, _ = win32gui.GetWindowRect(self._handle)
            geometry = parse_window_geometry(
                {
                    "width": self._root.winfo_width(),
                    "height": self._root.winfo_height(),
                    "x": x,
                    "y": y,
                }
            )
        except Exception:
            return
        if geometry is not None:
            self._last_normal_geometry = geometry

    def _record_window_geometry(self, event: tk.Event) -> None:
        if event.widget is self._root:
            self._capture_window_geometry()

    @staticmethod
    def _minimize_label() -> str:
        name = "minimize" if sys.platform == "darwin" else "tray"
        return _("gui", "close_window", name)

    def _get_close_behavior(self) -> CloseBehavior:
        value = getattr(self._twitch.settings, "close_behavior", "ask")
        return value if value in ("ask", "tray", "quit") else "ask"

    def _set_close_behavior(self, behavior: CloseBehavior) -> None:
        settings = self._twitch.settings
        settings.close_behavior = behavior
        try:
            settings.save()
        except OSError:
            logger.exception("Unable to save the window close preference")
        self.settings.refresh_close_behavior()

    def _minimize_for_close(self) -> None:
        if sys.platform == "darwin":
            self._root.iconify()
        else:
            self.tray.minimize()

    @staticmethod
    def _allow_windows_shutdown(*_args) -> int:
        return 1

    def _on_windows_end_session(self, ending: int, _flags: int) -> int:
        if ending:
            self.close()
        return 0

    def request_window_close(self) -> None:
        if self.close_requested:
            return
        if self._close_dialog is not None:
            self._close_dialog.lift()
            return
        behavior = self._get_close_behavior()
        if behavior == "tray":
            self._minimize_for_close()
        elif behavior == "quit":
            self.close()
        else:
            self._show_close_dialog()

    def _dismiss_close_dialog(self) -> None:
        dialog = self._close_dialog
        self._close_dialog = None
        if dialog is not None:
            dialog.destroy()

    def _show_close_dialog(self) -> None:
        text = lambda key: _("gui", "close_window", key)
        window = self._close_dialog = tk.Toplevel(self._root)
        window.title(text("title"))
        window.transient(self._root)
        window.resizable(False, False)
        remember = tk.BooleanVar(window, value=False)

        def finish(behavior: CloseBehavior | None = None) -> None:
            should_remember = behavior is not None and remember.get()
            self._dismiss_close_dialog()
            if behavior is None:
                return
            if should_remember:
                self._set_close_behavior(behavior)
            if behavior == "tray":
                self._minimize_for_close()
            elif behavior == "quit":
                self.close()

        frame = ttk.Frame(window, padding=(20,16), style="SuiteCard.TFrame")
        ttk.Label(frame, text=suite_locale("Encerrar o DropForge?", "Close DropForge?"),
                  style="SuiteCardTitle.TLabel").pack(anchor="w", pady=(0,8))
        frame.pack(fill="both", expand=True)
        message = "message_no_tray" if sys.platform == "darwin" else "message"
        ttk.Label(frame, text=text(message), wraplength=410, justify="left", style="SuiteCardText.TLabel").pack(
            anchor="w", pady=(0, 12)
        )
        ttk.Checkbutton(
            frame, text=text("remember"), variable=remember, style="Settings.TCheckbutton",
        ).pack(anchor="w", pady=(0, 12))
        buttons = ttk.Frame(frame, style="SuiteCard.TFrame")
        buttons.pack(anchor="e")
        ttk.Button(
            buttons, text=self._minimize_label(), command=partial(finish, "tray"), style="Suite.TButton",
        ).pack(side="left", padx=(0, 6))
        ttk.Button(
            buttons, text=text("quit"), command=partial(finish, "quit"), style="SuiteDanger.TButton",
        ).pack(side="left", padx=(0, 6))
        cancel = ttk.Button(buttons, text=text("cancel"), command=finish, default="active", style="Suite.TButton")
        cancel.pack(side="left")

        def on_map(event: tk.Event) -> None:
            if event.widget is window:
                window.grab_set()
                cancel.focus_set()

        def cancel_dialog(_event: tk.Event) -> str:
            finish()
            return "break"

        window.bind("<Map>", on_map)
        window.bind("<Escape>", cancel_dialog)
        cancel.bind("<Return>", cancel_dialog)
        window.protocol("WM_DELETE_WINDOW", finish)

    def close(self, *args) -> int:
        """Request an explicit, orderly exit without prompting."""
        self._dismiss_close_dialog()
        self._capture_window_geometry()
        if self._last_normal_geometry is not None:
            self._twitch.settings.window_geometry = self._last_normal_geometry
        self._close_requested.set()
        # notify client we're supposed to close
        self._twitch.close()
        return 0

    def close_window(self):
        """
        Closes the window. Invalidates the logger.
        """
        self.tray.stop()
        self.close_hud()
        self._cancel_catalog_refresh()
        logging.getLogger("TwitchDrops").removeHandler(self._handler)
        self._root.destroy()

    def unfocus(self, event):
        # support pressing ESC to unfocus
        self._root.focus_set()
        self.channels.clear_selection()
        self.settings.clear_selection()

    # these are here to interface with underlaying GUI components
    def save(self, *, force: bool = False) -> None:
        self._cache.save(force=force)

    def grab_attention(self, *, sound: bool = True, preserve_tray: bool = False):
        if preserve_tray and self.tray.minimized:
            return
        self.tray.restore()
        self._root.focus_set()
        if sound:
            self._root.bell()

    def set_games(self, games: set[Game]) -> None:
        self.settings.set_games(games)

    def show_diagnostics(self) -> None:
        if self._diagnostics_window is not None:
            try:
                if self._diagnostics_window.winfo_exists():
                    self._diagnostics_window.lift()
                    self._diagnostics_window.focus_set()
                    return
            except tk.TclError:
                pass
        dialog = CampaignDiagnosticsDialog(self)
        self._diagnostics_window = dialog.window

    def show_hud(self) -> None:
        if self._hud_window is not None:
            try:
                if self._hud_window.window.winfo_exists():
                    self._hud_window.window.deiconify()
                    self._hud_window.window.lift()
                    return
            except tk.TclError:
                pass
        self._hud_window = MiniHUD(self)
        self._hud_window.update_status(self.status._text)
        self.update_hud_drop(self.progress._drop)

    def close_hud(self) -> None:
        hud = self._hud_window
        self._hud_window = None
        if hud is not None:
            try:
                if hud.window.winfo_exists():
                    hud.window.destroy()
            except tk.TclError:
                pass

    def update_hud_status(self, text: str) -> None:
        if self._hud_window is not None:
            self._hud_window.update_status(text)

    def update_hud_drop(self, drop: TimedDrop | None) -> None:
        if self._hud_window is not None:
            self._hud_window.update_drop(drop)
            if drop is not None:
                self.update_hud_remaining(self.progress._vars["drop"]["remaining"].get())

    def update_hud_remaining(self, text: str) -> None:
        if self._hud_window is not None:
            self._hud_window.update_remaining(text)

    def display_drop(
        self, drop: TimedDrop, *, countdown: bool = True, subone: bool = False
    ) -> None:
        self.progress.display(drop, countdown=countdown, subone=subone)  # main tab
        self.update_hud_drop(drop)
        # inventory overview is updated from within drops themselves via change events
        self.tray.update_title(drop)  # tray
        self.schedule_catalog_refresh()

    def clear_drop(self):
        self.progress.display(None)
        self.update_hud_drop(None)
        self.tray.update_title(None)
        self.schedule_catalog_refresh()

    def print(self, message: str):
        # print to our custom output
        self.output.print(message)

    def _set_title_bar_color(self, color: int) -> None:
        """
        Set the Windows title bar color to match the theme.
        Only works on Windows with DWM enabled.

        Args:
            color: ARGB color value (e.g., 0x001E1E1E for dark gray).
        """
        if sys.platform != "win32":
            return
        # DWMWA_CAPTION_COLOR = 35
        DWMWA_CAPTION_COLOR = 35
        hwnd = self._root.winfo_id()
        frame_hwnd = ctypes.windll.user32.GetParent(hwnd)
        color_value = ctypes.c_int(color)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            frame_hwnd,
            DWMWA_CAPTION_COLOR,
            ctypes.byref(color_value),
            ctypes.sizeof(ctypes.c_int),
        )

    def apply_theme(self, dark: bool) -> None:
        """
        Apply dark/light palette to ttk styles and Tk widgets in a minimal, non-invasive way.
        """
        # Palette
        if dark:
            # Switch to a configurable ttk theme for better color control
            if sys.platform != "darwin" and self._style.theme_use() != "clam":
                self._style.theme_use("clam")
            bg = "#13141F"
            fg = "#F5F5FA"
            sel_bg = "#573578"
            sel_fg = "#ffffff"
            link = "#d0a2ff"
            surface = "#1D1F2D"
            header = "#22212c"
            fieldbg = "#12131a"
            border = "#323445"
            muted = "#A1A1B5"
            accent = "#A855F7"
            accent_hover = "#c68eff"
            card = "#1D1F2D"
            sidebar = "#10111B"
            hero = "#261a33"
            hero_border = "#48305d"
            hero_muted = "#c1b4d0"
            mint = "#62e8cf"
            watching_bg = "#332341"
            watching_fg = "#f4ecff"
        else:
            # Restore original theme if we changed it
            if getattr(self, "_orig_theme_name", '') and self._style.theme_use() == "clam":
                self._style.theme_use(self._orig_theme_name)
            # Use platform defaults but ensure toggling back is readable
            bg = "#f6f3fa"
            fg = "#251d2e"
            sel_bg = "#e8dcf7"
            sel_fg = "#000000"
            link = "#6632a8"
            surface = "#ffffff"
            header = "#f0ebf6"
            fieldbg = "#ffffff"
            border = "#ddd5e8"
            muted = "#51495e"
            accent = "#783fdb"
            accent_hover = "#6530bd"
            card = "#ffffff"
            sidebar = "#eee9f4"
            hero = "#eee6f7"
            hero_border = "#d6c4ea"
            hero_muted = "#6f5d82"
            mint = "#087f75"
            watching_bg = "#e8daf7"
            watching_fg = "#39215d"

        # Setting theme for macOS
        if sys.platform == "darwin":
            app = AppKit.NSApplication.sharedApplication()
            if dark:
                appearance = AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua)
            else:
                appearance = AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameAqua)
            app.setAppearance_(appearance)

        s = self._style
        # Fonts
        default_font = nametofont("TkDefaultFont")
        default_font.config(size=10)
        nametofont("TkTextFont").config(size=10)
        self._fonts["default"] = default_font
        # Font - button style with a larger font
        self._fonts["large"] = default_font.copy()
        self._fonts["large"].config(size=11)
        s.configure("Large.TButton", font=self._fonts["large"])
        self._fonts["value"] = default_font.copy()
        self._fonts["value"].config(size=11, weight="bold")
        self._fonts["section"] = default_font.copy()
        self._fonts["section"].config(size=11, weight="bold")
        self._fonts["tree_heading"] = default_font.copy()
        self._fonts["tree_heading"].config(size=10, weight="bold")
        self._fonts["brand"] = default_font.copy()
        self._fonts["brand"].config(size=16, weight="bold")
        self._fonts["brand_caption"] = default_font.copy()
        self._fonts["brand_caption"].config(size=9, weight="bold")
        self._fonts["tray"] = default_font.copy()
        self._fonts["tray"].config(size=9)
        self._fonts["overline"] = default_font.copy()
        self._fonts["overline"].config(size=9, weight="bold")
        self._fonts["hero_value"] = default_font.copy()
        self._fonts["hero_value"].config(size=13, weight="bold")
        self._fonts["hero_percent"] = default_font.copy()
        self._fonts["hero_percent"].config(size=24, weight="bold")
        self._fonts["hero_stat"] = default_font.copy()
        self._fonts["hero_stat"].config(size=12, weight="bold")
        # Font - button style for sorting arrows
        self._fonts["arrow"] = default_font.copy()
        self._fonts["arrow"].config(size=16)
        s.configure("Arrow.TButton", font=self._fonts["arrow"])
        s.configure("Arrow.TButton", padding=-4)  # reduce padding on arrow buttons
        # Font - label style that mimics links
        self._fonts["underlined"] = default_font.copy()
        self._fonts["underlined"].config(underline=True)
        s.configure("Link.TLabel", font=self._fonts["underlined"], foreground=link)
        # Font - label style with a monospace font
        self._fonts["monospaced"] = default_font.copy()
        self._fonts["monospaced"].config(family="Courier New", size=10)
        s.configure("MS.TLabel", font=self._fonts["monospaced"])

        # Base containers and labels
        s.configure("TFrame", background=bg)
        s.configure("AppShell.TFrame", background=bg)
        s.configure("Content.TFrame", background=bg)
        s.configure("Page.TFrame", background=bg)
        s.configure("Sidebar.TFrame", background=sidebar)
        s.configure(
            "Header.TFrame",
            background=card,
            relief="solid",
            borderwidth=1,
            bordercolor=border,
        )
        s.configure(
            "Topbar.TFrame",
            background=surface,
            relief="solid",
            borderwidth=1,
            bordercolor=border,
        )
        s.configure(
            "Hero.TFrame",
            background=hero,
            relief="solid",
            borderwidth=1,
            bordercolor=hero_border,
        )
        s.configure("Hero.TSeparator", background=hero, bordercolor=hero_border)
        s.configure(
            "Card.TFrame",
            background=card,
            relief="solid",
            borderwidth=1,
            bordercolor=border,
        )
        s.configure("TLabel", background=bg, foreground=fg)
        s.configure(
            "SettingsTitle.TLabel", background=bg, foreground=fg, font=self._fonts["brand"]
        )
        s.configure(
            "SettingsCard.TFrame", background=surface, bordercolor=border,
            relief="solid", borderwidth=1,
        )
        s.configure("SettingsBody.TFrame", background=surface)
        s.configure(
            "SettingsHeading.TLabel", background=surface, foreground=fg, font=self._fonts["section"]
        )
        s.configure("SettingsMuted.TLabel", background=surface, foreground=muted)
        s.configure(
            "SettingsTab.TButton", background=surface, foreground=muted, bordercolor=border,
            padding=(12, 8),
        )
        s.map("SettingsTab.TButton", background=[("active", header)], foreground=[("active", fg)])
        s.configure(
            "SettingsActiveTab.TButton", background=hero, foreground=accent,
            bordercolor=hero_border, padding=(12, 8), font=self._fonts["section"],
        )
        s.map("SettingsActiveTab.TButton", background=[("active", hero)], foreground=[("active", accent)])
        s.configure("SettingsSmall.TButton", padding=(6, 4))
        s.configure(
            "SettingsAccent.TButton", padding=(10, 5), foreground=accent,
            background=hero, bordercolor=hero_border,
        )
        s.map("SettingsAccent.TButton", background=[("active", header)])
        s.configure(
            "Settings.TCheckbutton", background=surface, foreground=fg,
            focuscolor=accent, padding=(0, 3),
        )
        s.map(
            "Settings.TCheckbutton", background=[("active", surface), ("pressed", surface)],
            foreground=[("disabled", muted), ("!disabled", fg)],
        )
        s.configure("SettingsGame.Treeview", rowheight=36)
        s.configure("Brand.TLabel", background=sidebar, foreground=fg, font=self._fonts["brand"])
        s.configure("BrandIcon.TLabel", background=sidebar)
        s.configure(
            "BrandCaption.TLabel",
            background=sidebar,
            foreground=muted,
            font=self._fonts["brand_caption"],
        )
        s.configure("SidebarFoot.TLabel", background=sidebar, foreground=muted, font=self._fonts["overline"])
        s.configure("Overline.TLabel", background=surface, foreground=muted, font=self._fonts["overline"])
        s.configure("LiveStatus.TLabel", background=surface, foreground=mint, font=self._fonts["value"])
        s.configure(
            "HUD.TFrame",
            background=border,
            relief="solid",
            borderwidth=1,
        )
        s.configure("HUDContent.TFrame", background=surface)
        s.configure("HUDHeader.TFrame", background=card)
        s.configure(
            "HUDTitle.TLabel",
            background=card,
            foreground=accent,
            font=self._fonts["brand_caption"],
        )
        s.configure(
            "HUDLive.TLabel",
            background=card,
            foreground=mint,
            font=self._fonts["overline"],
        )
        s.configure(
            "HUDIdle.TLabel",
            background=card,
            foreground=muted,
            font=self._fonts["overline"],
        )
        s.configure("HUDMuted.TLabel", background=surface, foreground=muted)
        s.configure(
            "HUDGame.TLabel",
            background=surface,
            foreground=fg,
            font=self._fonts["value"],
        )
        s.configure(
            "HUDReward.TLabel",
            background=surface,
            foreground=accent,
            font=self._fonts["hero_value"],
        )
        s.configure(
            "HUDPercent.TLabel",
            background=surface,
            foreground=mint,
            font=self._fonts["hero_stat"],
        )
        s.configure(
            "HUDTimer.TLabel",
            background=surface,
            foreground=fg,
            font=self._fonts["hero_value"],
        )
        s.configure(
            "HUDClose.TButton",
            background=card,
            foreground=muted,
            bordercolor=card,
            padding=(3, 0),
        )
        s.map("HUDClose.TButton", background=[("active", header)], foreground=[("active", fg)])
        s.configure("Status.TLabel", background=card, foreground=accent, font=self._fonts["value"])
        s.configure("Muted.TLabel", foreground=muted)
        s.configure("Value.TLabel", foreground=fg, font=self._fonts["value"])
        s.configure("Section.TLabel", foreground=accent, font=self._fonts["section"])
        s.configure("HistoryTitle.TLabel", background=surface, foreground=fg, font=self._fonts["brand"])
        s.configure("HeroOverline.TLabel", background=hero, foreground=mint, font=self._fonts["overline"])
        s.configure("HeroMuted.TLabel", background=hero, foreground=hero_muted)
        s.configure("HeroValue.TLabel", background=hero, foreground=fg, font=self._fonts["hero_value"])
        s.configure("HeroReward.TLabel", background=hero, foreground=fg, font=self._fonts["value"])
        s.configure("HeroPercent.TLabel", background=hero, foreground=mint, font=self._fonts["hero_percent"])
        s.configure("HeroStat.TLabel", background=surface, foreground=accent, font=self._fonts["hero_stat"])
        s.configure(
            "TLabelframe",
            background=surface,
            foreground=fg,
            bordercolor=border,
            relief="solid",
            borderwidth=1,
        )
        s.configure(
            "TLabelframe.Label",
            background=surface,
            foreground=muted,
            font=self._fonts["section"],
        )
        # Buttons and checks
        s.configure(
            "TButton", background=surface, foreground=fg, bordercolor=border, padding=(10, 7)
        )
        s.map(
            "TButton",
            background=[("active", header), ("pressed", border)],
            foreground=[("disabled", muted)],
        )
        s.configure(
            "Primary.TButton",
            background=accent,
            foreground="#ffffff",
            bordercolor=accent,
            padding=(12, 7),
        )
        s.map(
            "Primary.TButton",
            background=[("disabled", surface), ("pressed", accent_hover), ("active", accent_hover)],
            foreground=[("disabled", muted), ("!disabled", "#ffffff")],
        )
        s.configure(
            "Tray.TButton",
            background=sidebar,
            foreground=muted,
            padding=(10, 9),
            anchor="w",
            font=self._fonts["tray"],
        )
        s.map("Tray.TButton", background=[("active", header)], foreground=[("active", fg)])
        s.configure(
            "Nav.TButton",
            background=sidebar,
            foreground=muted,
            bordercolor=sidebar,
            padding=(12, 11),
            anchor="w",
        )
        s.map("Nav.TButton", background=[("active", header)], foreground=[("active", fg)])
        s.configure(
            "NavActive.TButton",
            background="#4b3378" if dark else "#e8daf7",
            foreground="#ffffff" if dark else "#39215d",
            bordercolor="#694696" if dark else hero_border,
            padding=(12, 11),
            anchor="w",
        )
        s.map("NavActive.TButton", background=[("active", "#573788" if dark else hero)],
              foreground=[("active", "#ffffff" if dark else fg)])
        s.configure(
            "TCheckbutton",
            background=bg,
            foreground=fg,
            focuscolor=bg,
            bordercolor=border,
        )
        s.map(
            "TCheckbutton",
            # Remove hover visuals by mapping active/pressed to the base background
            background=[
                ("active", bg),
                ("pressed", bg),
            ],
            foreground=[("disabled", muted)],
            indicatorcolor=[
                ("selected", accent if dark else fg),
                ("!selected", border),
            ],
        )
        # Notebook
        s.configure("TNotebook", background=bg, bordercolor=bg, tabmargins=(0, 0, 0, 0))
        s.configure(
            "TNotebook.Tab",
            background=surface,
            foreground=muted,
            bordercolor=border,
            padding=(14, 9),
        )
        s.map(
            "TNotebook.Tab",
            background=[("selected", bg), ("active", header)],
            foreground=[("selected", accent), ("active", fg), ("disabled", muted)],
        )
        # Entries/Combos
        s.configure(
            "TEntry", fieldbackground=fieldbg, background=fieldbg, foreground=fg, insertcolor=fg
        )
        s.configure(
            "TCombobox", fieldbackground=fieldbg, background=fieldbg, foreground=fg, arrowcolor=fg
        )
        # Ensure readability for readonly comboboxes (Language, Priority mode)
        s.map(
            "TCombobox",
            foreground=[("readonly", fg), ("disabled", muted)],
            fieldbackground=[("readonly", fieldbg)],
            background=[("readonly", fieldbg)],
            arrowcolor=[("readonly", fg)],
        )
        s.map("TEntry", foreground=[("disabled", muted)])
        # Treeview
        s.configure(
            "Treeview",
            background=surface,
            fieldbackground=surface,
            foreground=fg,
            bordercolor=border,
            rowheight=30,
        )
        s.map(
            "Treeview",
            background=[("selected", sel_bg)],
            foreground=[("selected", sel_fg)],
        )
        s.configure(
            "Treeview.Heading",
            background=header,
            foreground=fg,
            bordercolor=border,
            font=self._fonts["tree_heading"],
            padding=(8, 7),
        )
        # Progressbar
        s.configure("TProgressbar", background=accent, troughcolor=header, thickness=11)
        s.configure("Campaign.Horizontal.TProgressbar", background=accent, troughcolor=header, thickness=6)
        s.configure("Drop.Horizontal.TProgressbar", background=mint, troughcolor=header, thickness=13)
        s.configure(
            "HUD.Horizontal.TProgressbar",
            background=mint,
            troughcolor=header,
            bordercolor=header,
            thickness=8,
        )
        # Scrollbars
        s.configure(
            "Vertical.TScrollbar",
            background=surface,
            troughcolor=bg,
            arrowcolor=fg,
            bordercolor=border,
        )
        s.configure(
            "Horizontal.TScrollbar",
            background=surface,
            troughcolor=bg,
            arrowcolor=fg,
            bordercolor=border,
        )

        # Pure Tk widgets
        # Console text
        self.output.configure_theme(bg=surface, fg=fg, sel_bg=sel_bg, sel_fg=sel_fg)
        self.websockets.configure_theme(bg=fieldbg, fg=fg, selected=sel_bg, font=self._fonts["monospaced"])
        self.channels.configure_theme(watching_bg=watching_bg, watching_fg=watching_fg)
        self.settings._proxy.set_placeholder_color(muted)
        # Listboxes
        self.settings._priority_list.configure_theme(
            bg=surface, fg=fg, sel_bg=sel_bg, sel_fg=sel_fg
        )
        self.settings._exclude_list.configure_theme(
            bg=surface, fg=fg, sel_bg=sel_bg, sel_fg=sel_fg
        )
        # Inventory canvas
        self.inv.configure_theme(bg=bg)

        # Tk option database for selection/popup list readability (affects Tk-backed widgets)
        # Global selection colors and listbox defaults (covers Combobox dropdown)
        self._root.option_add("*selectBackground", sel_bg)
        self._root.option_add("*selectForeground", sel_fg)
        # Combobox dropdown list (Tk Listbox)
        for key in (
            "*TCombobox*Listbox.background",
            "*TCombobox*Listbox.Background",
            "*Listbox.background",
        ):
            self._root.option_add(key, surface)
        for key in (
            "*TCombobox*Listbox.foreground",
            "*TCombobox*Listbox.Foreground",
            "*Listbox.foreground",
        ):
            self._root.option_add(key, fg)
        for key in (
            "*TCombobox*Listbox.selectBackground",
            "*Listbox.selectBackground",
        ):
            self._root.option_add(key, sel_bg)
        for key in (
            "*TCombobox*Listbox.selectForeground",
            "*Listbox.selectForeground",
        ):
            self._root.option_add(key, sel_fg)

        palette = configure_suite(s, dark, self)
        self.tabs._make_suite_icons(palette)
        self.tabs.show_connection(self.login._account_connected)
        self.overview.apply_theme(dark)
        self._settings_presentation.apply_theme(dark)

        # Set Windows title bar color to match dark theme
        if dark:
            # Use the application background color in ARGB format.
            self._set_title_bar_color(0x001B1110)
        else:
            # Reset to system default title bar color
            self._set_title_bar_color(0xFFFFFFFF)
        if self._hud_window is not None:
            self._hud_window.refresh_theme()


###################
# GUI MANAGER END #
###################


if __name__ == "__main__":
    # Everything below is for debug purposes only
    import aiohttp
    from types import SimpleNamespace

    class StrNamespace(SimpleNamespace):
        __hash__ = object.__hash__  # type: ignore

        def __str__(self):
            if hasattr(self, "_str__"):
                return self._str__(self)
            return super().__str__()

    class HashNamespace(SimpleNamespace):
        __hash__ = object.__hash__  # type: ignore

    def create_game(id: int, name: str):
        return StrNamespace(name=name, id=id, _str__=lambda s: s.name)

    iid = 0

    def create_channel(
        name: str,
        status: int,
        game: str | None,
        drops: bool,
        viewers: int,
        acl_based: bool,
    ):
        # status: 0 -> OFFLINE, 1 -> PENDING_ONLINE, 2 -> ONLINE
        if status == 1:
            status = False
            pending = True
        else:
            pending = False
        if game is not None:
            game_obj: StrNamespace | None = create_game(0, game)
        else:
            game_obj = None
        global iid
        return SimpleNamespace(
            name=name,
            iid=(iid := iid + 1),
            online=bool(status),
            pending_online=pending,
            game=game_obj,
            drops_enabled=drops,
            viewers=viewers,
            acl_based=acl_based,
        )

    def create_drop(
        campaign_name: str,
        game_name: str,
        rewards: list[str],
        claimed_drops: int,
        total_drops: int,
        current_minutes: int,
        total_minutes: int,
    ):
        cd = claimed_drops
        td = total_drops
        cm = current_minutes
        tm = total_minutes
        ref_stamp = datetime.now(timezone.utc)
        drop_image_url = (
            "https://static-cdn.jtvnw.net/twitch-quests-assets/"
            "REWARD/e0ede26e-b071-47f0-af5f-b80b26fa9fb4.png"
        )
        campaign_image_url = "https://static-cdn.jtvnw.net/ttv-boxart/515025-120x160.jpg"
        benefits = [SimpleNamespace(name=name, image_url=drop_image_url) for name in rewards]
        mock = SimpleNamespace(
            id="0",
            campaign=HashNamespace(
                name=campaign_name,
                id="campaign",
                game=create_game(0, game_name),
                expired=False,
                active=False,
                upcoming=True,
                eligible=False,
                finished=False,
                link_url="https://google.com",
                image_url=campaign_image_url,
                allowed_channels=[],
                starts_at=ref_stamp,
                ends_at=ref_stamp + timedelta(days=7),
                timed_drops={},
                claimed_drops=cd,
                total_drops=td,
                required_minutes=tm,
                remaining_drops=td - cd,
                progress=(cd * tm + cm) / (td * tm),
                remaining_minutes=(td - cd) * tm - cm,
            ),
            image_url=drop_image_url,
            can_claim=False,
            can_earn=lambda: False,
            is_claimed=False,
            preconditions=True,
            benefits=benefits,
            rewards_text=lambda: ', '.join(b.name for b in benefits),
            starts_at=ref_stamp + timedelta(seconds=2),
            ends_at=ref_stamp + timedelta(days=7) - timedelta(seconds=2),
            progress=cm/tm,
            current_minutes=cm,
            required_minutes=tm,
            remaining_minutes=tm-cm,
        )
        mock.campaign.timed_drops["0"] = mock
        mock.campaign.drops = mock.campaign.timed_drops.values()
        return mock

    async def main(exit_event: asyncio.Event):
        # Initialize GUI debug
        mock = SimpleNamespace(
            settings=SimpleNamespace(
                tray=False,
                priority=[],
                proxy=URL(),
                dark_mode=False,
                alter=lambda: None,
                language="English",
                autostart_tray=False,
                exclude={"Lit Game"},
                tray_notifications=True,
                enable_badges_emotes=False,
                available_drops_check=False,
                logging_level=LOGGING_LEVELS[0],
                priority_mode=PriorityMode.PRIORITY_ONLY,
            )
        )
        mock.change_state = lambda state: mock.gui.print(f"State change: {state.value}")
        mock.state_change = lambda state: partial(mock.change_state, state)
        mock.request = aiohttp.request
        # _.set_language("Русский")
        gui = GUIManager(mock)  # type: ignore
        mock.gui = gui
        mock.close = gui.stop
        gui.start()
        assert gui._poll_task is not None
        gui._poll_task.add_done_callback(lambda t: exit_event.set())
        # Login form
        gui.login.update("Login required", None)
        # Game selector and settings panel games
        gui.set_games(set([
            create_game(420690, "Lit Game"),
            create_game(123456, "Best Game"),
            create_game(654321, "My Game Very Long Name"),
        ]))
        # Channel list
        gui.channels.display(
            create_channel(
                name="Thomus",
                status=0,
                game=None,
                drops=False,
                viewers=0,
                acl_based=True,
            ),
            add=True,
        )
        channel = create_channel(
            name="Traitus", status=1, game=None, drops=False, viewers=0, acl_based=True
        )
        gui.channels.display(channel, add=True)
        gui.channels.set_watching(channel)
        gui.channels.display(
            create_channel(
                name="Testus",
                status=2,
                game="Best Game",
                drops=True,
                viewers=42,
                acl_based=False,
            ),
            add=True,
        )
        gui.channels.display(
            create_channel(
                name="Livus",
                status=2,
                game="Best Game",
                drops=True,
                viewers=69,
                acl_based=False,
            ),
            add=True,
        )
        gui._root.update()
        gui.channels.get_selection()
        # Inventory overview
        drop = create_drop(
            "Wardrobe Cleaning", "Cleaning Masters", ["Fancy Pants"], 2, 7, 0, 240
        )
        campaign = drop.campaign
        await gui.inv.add_campaign(campaign)

        gui.print("Single-line test message")
        await asyncio.sleep(1)
        gui.print("Multi-line\ntest\nmessage")

        # Tray
        # gui.tray.minimize()
        await asyncio.sleep(2)
        claim_text = (
            f"{campaign.game.name}\n"
            f"{drop.rewards_text()} ({campaign.claimed_drops}/{campaign.total_drops})"
        )
        gui.tray.notify(claim_text, "Mined Drop")

        # Drop progress
        gui.display_drop(drop, countdown=False)
        await asyncio.sleep(3)

        gui.progress.start_timer()
        await asyncio.sleep(5)

        gui.clear_drop()
        await asyncio.sleep(5)

        campaign.can_earn = lambda: True
        gui.inv.update_drop(drop)
        gui.display_drop(drop)
        await asyncio.sleep(10)

        drop.current_minutes = 239
        drop.remaining_minutes = 1
        drop.progress = 239/240
        campaign.remaining_minutes -= 1
        gui.inv.update_drop(drop)
        gui.display_drop(drop)
        await asyncio.sleep(63)

        drop.current_minutes = 240
        drop.remaining_minutes = 0
        drop.progress = 1.0
        campaign.remaining_minutes -= 1
        campaign.progress = 3/7
        campaign.claimed_drops = 3
        campaign.remaining_drops = 4
        gui.inv.update_drop(drop)
        gui.display_drop(drop)

    def main_exit(task: asyncio.Task[None]) -> None:
        if task.exception() is not None:
            exit_event.set()

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    exit_event = asyncio.Event()
    main_task = loop.create_task(main(exit_event))
    main_task.add_done_callback(main_exit)
    loop.run_until_complete(exit_event.wait())
    if main_task.done():
        loop.run_until_complete(main_task)
