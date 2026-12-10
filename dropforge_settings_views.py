"""Native presentation adapter for the existing SettingsPanel.

This module owns layout and input affordances only. Settings, profiles, account
and update operations still belong to the original controls and callbacks.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

from translate import _


_SECTION_COPY = {
    "games": (
        ("Jogos", "Pesquise jogos, defina a ordem de prioridade e gerencie seus perfis."),
        ("Games", "Find games, set the priority order and manage your profiles."),
    ),
    "account": (
        ("Conta", "Gerencie seus perfis locais e a conexão com a Twitch e o YouTube."),
        ("Account", "Manage your local profiles and Twitch and YouTube connections."),
    ),
    "preferences": (
        ("Configurações", "Personalize a aparência e o comportamento do DropForge."),
        ("Settings", "Customize the appearance and behavior of DropForge."),
    ),
}
_PREFS_COPY = {
    "general": ("Geral", "General"),
    "observer": ("Observador", "Monitoring"),
    "drops": ("Drops", "Drops"),
    "notifications": ("Notificações", "Notifications"),
    "performance": ("Desempenho", "Performance"),
    "advanced": ("Avançado", "Advanced"),
}
_HINTS = {
    "observer": (
        "O painel Monitoramento mostra a atividade da sessão. Esta edição não oferece um controle independente para pausar o motor.",
        "Monitoring shows session activity. This edition does not offer an independent engine pause control.",
    ),
    "performance": (
        "Não há opções de frequência, concorrência ou limite de recursos nesta edição.",
        "This edition has no options for polling frequency, concurrency or resource limits.",
    ),
    "notifications": (
        "As notificações da bandeja não estão disponíveis nesta plataforma.",
        "Tray notifications are unavailable on this platform.",
    ),
}
_SWITCH_STYLE = "SuiteSettings.TCheckbutton"

def _lang() -> int:
    return 0 if _.current == "Português" else 1


def _grid(widget: tk.Widget) -> dict:
    return dict(widget.grid_info())


def _grid_at(widget: tk.Widget, saved: dict, **options) -> None:
    widget.grid({**saved, **options})


def _descendants(parent: tk.Misc):
    for widget in parent.winfo_children():
        yield widget
        yield from _descendants(widget)


class _PriorityDrag:
    """Event adapter around SettingsPanel.priority_move, including keyboard fallback."""

    def __init__(self, panel) -> None:
        self._panel = panel
        self._box = panel._priority_list
        self._start: tuple[int, str, int] | None = None
        self._box.bind("<ButtonPress-1>", self._press, add="+")
        self._box.bind("<ButtonRelease-1>", self._release, add="+")
        self._box.bind("<Unmap>", self._cancel, add="+")

    def _cancel(self, _event) -> None:
        self._start = None

    def _press(self, event) -> None:
        box = self._box
        if not box.size():
            self._start = None
            return
        index = box.nearest(event.y)
        extent = box.bbox(index)
        if not extent or not (extent[1] <= event.y < extent[1] + extent[3]):
            self._start = None
            return
        self._start = (index, box.get(index), event.y_root)

    def _release(self, event) -> str | None:
        origin, self._start = self._start, None
        if origin is None:
            return None
        index, item, y_root = origin
        box = self._box
        try:
            if abs(event.y_root - y_root) < 6 or index >= box.size() or box.get(index) != item:
                return None
            target = box.nearest(event.y)
            if target == index:
                return None
            box.selection_clear(0, "end")
            box.selection_set(index)
            self._panel.priority_move(index - target)
        except tk.TclError:
            # The page can close between pointer press and release.
            return None
        return "break"


class SettingsPresentation:
    """Rearrange existing Tk widgets without duplicating their settings state."""

    def __init__(self, panel, *, hide_section_tabs: bool = False) -> None:
        self.panel = panel
        self._lang = _lang()
        self._pages = panel._sections
        first = self._pages["account"]
        self._host = first.master.master
        self._root = self._host.winfo_toplevel()
        self._style = ttk.Style(self._root)
        self._toggle_images: dict[str, tuple[ImageTk.PhotoImage, ...]] = {}
        self._section_holders = panel._section_buttons
        self._labels: dict[str, tuple[str, str]] = {
            k: values[self._lang] for k, values in _SECTION_COPY.items()
        }

        self._configure_header(hide_section_tabs)
        self._configure_preferences()
        self._configure_account()
        self._configure_games()
        self._original_buttons = tuple(
            (widget, str(widget.cget("style")))
            for section in self._pages.values()
            for widget in _descendants(section)
            if isinstance(widget, ttk.Button) and not str(widget.cget("style")).startswith("Suite")
        )
        for name, section in self._pages.items():
            section.bind("<Map>", lambda event, key=name: self._on_map(event, key), add="+")
        self._update_header(getattr(panel, "_active_section", "games"))
        self.apply_theme()

    def _configure_header(self, hide_section_tabs: bool) -> None:
        header = self._host.grid_slaves(row=0, column=0)[0]
        title = header.grid_slaves(row=0, column=0)[0]
        detail = header.grid_slaves(row=1, column=0)[0]
        self.title = title
        self.description = detail
        header.configure(style="Suite.TFrame")
        header.grid_configure(pady=(0, 15), sticky="ew")
        title.configure(style="SuiteTitle.TLabel")
        detail.configure(style="SuiteSub.TLabel")
        detail.grid_configure(pady=(5, 0), sticky="ew")
        header.columnconfigure(0, weight=1)
        detail.bind("<Configure>", self._wrap_header, add="+")
        if hide_section_tabs:
            # The original buttons still exist for compatibility and programmatic
            # invocation; the main workspace offers three independent routes.
            next(iter(self._section_holders.values())).master.grid_remove()

    def _wrap_header(self, event) -> None:
        if event.width > 10 and str(self.description.cget("wraplength")) != str(event.width):
            self.description.configure(wraplength=event.width)

    def _on_map(self, event, section: str) -> None:
        if event.widget is self._pages[section]:
            self._update_header(section)

    def _update_header(self, section: str) -> None:
        title, desc = self._labels[section]
        self.title.configure(text=title)
        self.description.configure(text=desc)

    def _configure_preferences(self) -> None:
        page = self._pages["preferences"]
        panel = self.panel
        self._prefs = page
        self._advanced = panel._advanced
        self._options = panel._advanced_options
        self._advanced_button = panel._advanced_button
        self._general_expanded = bool(self._options.winfo_manager())
        self._view = "general"
        self._appearance = page.grid_slaves(row=0, column=0)[0]
        self._startup = page.grid_slaves(row=0, column=1)[0]
        self._update = panel._update_card
        self._appearance_title = self._appearance.grid_slaves(row=0, column=0)[0]
        self._advanced_title = self._advanced.grid_slaves(row=0, column=0)[0]
        self._original_appearance_title = self._appearance_title.cget("text")
        self._original_advanced_title = self._advanced_title.cget("text")

        self._cards = (self._appearance, self._startup, self._advanced, self._update)
        self._card_grid = {
            card: {**_grid(card), "row": int(_grid(card)["row"]) + 1}
            for card in self._cards
        }
        self._appearance_grid = {child: _grid(child) for child in self._appearance.grid_slaves()}
        self._option_grid = {child: _grid(child) for child in self._options.grid_slaves()}
        self._advanced_button_grid = _grid(self._advanced_button)
        self._prefs_checks = tuple(
            widget for widget in _descendants(page) if isinstance(widget, ttk.Checkbutton)
        )
        for placement in (self._appearance_grid, self._option_grid):
            for widget in self._prefs_checks:
                if widget in placement:
                    placement[widget]["sticky"] = "ew"
        self._notice = next(
            (item for item in self._prefs_checks
             if str(item.cget("variable")) == str(panel._vars["tray_notifications"])),
            None,
        )
        drop_variables = {
            str(panel._vars[name]) for name in ("enable_badges_emotes", "available_drops_check")
        }
        self._drop_checks = {
            item for item in self._prefs_checks if str(item.cget("variable")) in drop_variables
        }

        tabs = ttk.Frame(page, style="SuiteCard.TFrame", padding=(5, 4))
        tabs.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        self.preference_buttons = {}
        for column, (key, caption) in enumerate(_PREFS_COPY.items()):
            tabs.columnconfigure(column, weight=1)
            button = ttk.Button(
                tabs, text=caption[self._lang], style="SuiteFilter.TButton",
                command=lambda key=key: self.show_preference(key),
            )
            button.grid(column=column, row=0, sticky="ew", padx=(0, 3 if column < 5 else 0))
            self.preference_buttons[key] = button

        self._hint = ttk.Frame(page, style="SettingsCard.TFrame", padding=(14, 12))
        self._hint.columnconfigure(0, weight=1)
        self._hint_title = ttk.Label(self._hint, style="SettingsHeading.TLabel")
        self._hint_title.grid(row=0, column=0, sticky="w")
        self._hint_copy = ttk.Label(
            self._hint, style="SettingsMuted.TLabel", wraplength=560, justify="left",
        )
        self._hint_copy.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        self._hint_action = ttk.Button(
            self._hint,
            text=("Abrir Monitoramento", "Open Monitoring")[self._lang],
            style="Suite.TButton",
            command=self._open_monitoring,
        )
        self.show_preference("general")

    def _open_monitoring(self) -> None:
        callback = getattr(self.panel._manager, "open_monitoring", None)
        if callable(callback):
            callback()

    def _set_hint(self, name: str) -> None:
        self._hint_title.configure(text=_PREFS_COPY[name][self._lang])
        self._hint_copy.configure(text=_HINTS[name][self._lang])
        self._hint.grid(row=1, column=0, columnspan=2, sticky="ew")
        if name in ("observer", "performance") and callable(
            getattr(self.panel._manager, "open_monitoring", None)
        ):
            self._hint_action.grid(row=2, column=0, sticky="w", pady=(10, 0))
        else:
            self._hint_action.grid_remove()

    def show_preference(self, name: str) -> None:
        """Select a settings view; only presentation changes, never saved state."""
        if name not in self.preference_buttons:
            raise ValueError(f"Unknown preferences view: {name}")
        if self._view == "general":
            self._general_expanded = bool(self._options.winfo_manager())
        self._view = name
        for key, button in self.preference_buttons.items():
            button.configure(style="SuiteFilterActive.TButton" if key == name else "SuiteFilter.TButton")
        self._hint.grid_remove()
        self._options.grid_remove()
        for card in self._cards:
            card.grid_remove()
        for widget, options in self._appearance_grid.items():
            _grid_at(widget, options)
        for widget, options in self._option_grid.items():
            _grid_at(widget, options)
        self._appearance_title.configure(text=self._original_appearance_title)
        self._advanced_title.configure(text=self._original_advanced_title)
        _grid_at(self._advanced_button, self._advanced_button_grid)

        if name == "general":
            for card, options in self._card_grid.items():
                _grid_at(card, options)
            if self._general_expanded:
                self._options.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        elif name == "notifications" and self._notice is not None:
            _grid_at(self._appearance, self._card_grid[self._appearance],
                     row=1, column=0, columnspan=2, padx=0)
            for widget in self._appearance_grid:
                if widget not in (self._notice, self._appearance_title):
                    widget.grid_remove()
            self._appearance_title.configure(text=_PREFS_COPY[name][self._lang])
        elif name in ("drops", "advanced"):
            _grid_at(self._advanced, self._card_grid[self._advanced], row=1, column=0)
            self._advanced_title.configure(text=_PREFS_COPY[name][self._lang])
            self._advanced_button.grid_remove()
            self._options.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))
            for widget in self._option_grid:
                if (widget in self._drop_checks) != (name == "drops"):
                    widget.grid_remove()
            if name == "advanced":
                _grid_at(self._update, self._card_grid[self._update], row=2)
        else:
            self._set_hint(name)

    def _configure_account(self) -> None:
        card = ttk.Frame(self._pages["account"], style="SettingsCard.TFrame", padding=(12, 9))
        card.grid(column=0, row=2, sticky="ew", pady=(8, 0))
        card.columnconfigure(0, weight=1)
        heading = ("Informações da sessão", "Session details")[self._lang]
        note = (
            "Avatar, validade e permissões da sessão não são informados por esta edição.",
            "This edition does not report the avatar, session expiry or granted permissions.",
        )[self._lang]
        ttk.Label(card, text=heading, style="SettingsHeading.TLabel").grid(row=0, column=0, sticky="w")
        message = ttk.Label(card, text=note, style="SettingsMuted.TLabel", wraplength=580)
        message.grid(row=1, column=0, sticky="w", pady=(4, 0))

    def _configure_games(self) -> None:
        self._priority_drag = _PriorityDrag(self.panel)
        card = self.panel._priority_list._frame.master.master
        tip = (
            "Arraste uma linha ou use Alt + ↑/↓ para reordenar.",
            "Drag a row or use Alt + ↑/↓ to reorder.",
        )[self._lang]
        ttk.Label(card, text=tip, style="SettingsMuted.TLabel", wraplength=155).grid(
            row=5, column=0, sticky="w", pady=(7, 1),
        )

    def apply_theme(self, _dark: bool | None = None) -> None:
        """Theme the same native Checkbuttons as switches, retaining a native fallback."""
        style = self._style
        self._apply_button_styles()
        theme = style.theme_use()
        source = "Settings.TCheckbutton"
        background = style.lookup(source, "background")
        foreground = style.lookup(source, "foreground")
        focus = style.lookup(source, "focuscolor") or "#A855F7"
        if not background or not foreground:
            return
        try:
            element_name = "SuiteSettings.Switch.indicator"
            if element_name not in style.element_names():
                # Images are generated from simple UI geometry and must outlive their
                # ttk element. All pointer and keyboard input is still native ttk.
                images = self._toggle_images[theme] = self._make_switches()
                style.element_create(
                    element_name, "image", images[0], ("disabled", images[2]),
                    ("selected", images[1]), sticky="",
                )
            style.layout(_SWITCH_STYLE, [
                ("Checkbutton.padding", {"sticky": "nswe", "children": [
                    (element_name, {"side": "right", "sticky": ""}),
                    ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
                        ("Checkbutton.label", {"sticky": "w"}),
                    ]}),
                ]}),
            ])
            style.configure(
                _SWITCH_STYLE, background=background, foreground=foreground,
                focuscolor=focus, padding=(2, 3, 8, 3),
            )
            style.map(_SWITCH_STYLE, background=[("!disabled", background), ("disabled", background)],
                      foreground=[("!disabled", foreground), ("disabled", foreground)])
            for widget in self._prefs_checks:
                widget.configure(style=_SWITCH_STYLE)
                if widget.winfo_manager():
                    widget.grid_configure(sticky="ew")
        except tk.TclError:
            # Older native themes can lack a cloneable checkbutton focus element.
            for widget in self._prefs_checks:
                widget.configure(style=source)

    def _apply_button_styles(self) -> None:
        style = self._style
        if not style.lookup("Suite.TButton", "bordercolor"):
            return
        for suffix, template in (("Button", "Suite.TButton"), ("Primary", "SuitePrimary.TButton")):
            name = f"SuiteSettings{suffix}.TButton"
            style.layout(name, style.layout(template))
            style.configure(name, **{**style.configure(template), "padding": (8, 4)})
            style.map(name, **style.map(template))
        for widget, original in self._original_buttons:
            primary = original == "Primary.TButton" or widget is getattr(self.panel, "_update_button", None)
            widget.configure(style="SuiteSettingsPrimary.TButton" if primary else "SuiteSettingsButton.TButton")

    def _make_switches(self) -> tuple[ImageTk.PhotoImage, ...]:
        # Draw at 3x and downsample so the vector-shaped edge remains crisp.
        factor = float(self._root.tk.call("tk", "scaling"))
        width, height = max(34, round(26 * factor)), max(18, round(14 * factor))
        ss = 3
        xs, ys = width * ss, height * ss
        images = []
        for fill, outline, dot, on in (
            ("#535664", "#737687", "#F5F5FA", False),
            ("#7C3AED", "#A855F7", "#FFFFFF", True),
            ("#666875", "#8C8E9B", "#B9BBC6", False),
        ):
            im = Image.new("RGBA", (xs, ys))
            draw = ImageDraw.Draw(im)
            draw.rounded_rectangle((0, 0, xs - 1, ys - 1), radius=ys // 2,
                                   fill=fill, outline=outline, width=ss)
            inset = 3 * ss
            radius = (ys - 2 * inset) // 2
            x = xs - inset - radius if on else radius + inset
            y = ys // 2
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=dot)
            images.append(ImageTk.PhotoImage(
                im.resize((width, height), Image.Resampling.LANCZOS), master=self._root,
            ))
        return tuple(images)


def enhance_settings(panel, *, hide_section_tabs: bool = False) -> SettingsPresentation:
    """Install the adapter once after creating the original SettingsPanel."""
    view = getattr(panel, "_suite_settings", None)
    if view is None:
        view = SettingsPresentation(panel, hide_section_tabs=hide_section_tabs)
        panel._suite_settings = view
    return view
