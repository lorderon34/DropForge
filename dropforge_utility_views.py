"""Native, read-only Agenda and Diagnostics views, plus local help.

The views use only state already loaded by DropForge. Opening them does not
connect, authenticate, resolve names, or perform any remote health checks.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from PIL import Image, ImageOps, ImageTk
import tkinter as tk
from tkinter import filedialog, ttk

from campaign_agenda import build_campaign_agenda, serialize_campaign_calendar
from constants import PriorityMode, State
from diagnostics import diagnose_campaigns
from translate import _
from version import __version__


def _copy(pt: str, en: str) -> str:
    return pt if _.current in ("Português", "Português (Brasil)") else en


def _agenda_text(key: str) -> str:
    return _("gui", "inventory", "agenda", key)


def _title(parent, title, subtitle):
    shell = ttk.Frame(parent, padding=(6, 8), style="Suite.TFrame")
    parent.rowconfigure(0, weight=1)
    parent.columnconfigure(0, weight=1)
    shell.grid(row=0, column=0, sticky="nsew")
    shell.columnconfigure(0, weight=1)
    ttk.Label(shell, text=title, style="SuiteTitle.TLabel").grid(row=0, column=0, sticky="w")
    subtitle_label = ttk.Label(shell, text=subtitle, style="SuiteSub.TLabel", justify="left")
    subtitle_label.grid(row=1, column=0, sticky="ew", pady=(3, 15))
    _wrap(subtitle_label)
    return shell


def _wrap(label):
    label.bind("<Configure>", lambda event: label.configure(wraplength=max(60, event.width - 2)), add="+")


def _card(parent, title):
    card = ttk.Frame(parent, padding=(15, 11), style="SuiteCard.TFrame")
    card.columnconfigure(0, weight=1)
    ttk.Label(card, text=title, style="SuiteCardTitle.TLabel").grid(row=0, column=0, sticky="w")
    return card


def _button(parent, text, command, *, primary=False):
    return ttk.Button(parent, text=text, command=command,
                      style="SuitePrimary.TButton" if primary else "Suite.TButton")


def _loaded_campaigns(manager):
    return tuple(getattr(getattr(manager, "_twitch", None), "inventory", ()) or ())


class AgendaView:
    """Upcoming start/end markers, searchable through existing inventory views."""

    PERIODS = (1, 7, 30)
    EVENT_FILTERS = (None, "starts", "ends")
    COLUMNS = ("time", "kind", "game", "campaign")

    def __init__(self, manager, parent):
        self.manager = manager
        self.frame = panel = _title(
            parent,
            _copy("Agenda", "Agenda"),
            _copy("Planeje suas campanhas pelos próximos horários de início e encerramento.",
                  "Plan your campaigns around upcoming start and end times."),
        )
        panel.rowconfigure(4, weight=1)

        filters = ttk.Frame(panel, style="Suite.TFrame")
        filters.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        filters.columnconfigure(3, weight=1)
        ttk.Label(filters, text=_copy("Período", "Period"), style="SuiteSub.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8))
        self.period = ttk.Combobox(filters, state="readonly", width=15, values=(
            _copy("Próximas 24 h", "Next 24 hours"),
            _copy("Próximos 7 dias", "Next 7 days"),
            _copy("Próximos 30 dias", "Next 30 days"),
        ))
        self.period.grid(row=0, column=1, padx=(0, 8), sticky="w")
        self.period.current(1)
        self.kind = ttk.Combobox(
            filters, state="readonly", width=16,
            values=tuple(_agenda_text(f"event_{key}") for key in ("all", "starts", "ends")),
        )
        self.kind.grid(row=0, column=2, sticky="w")
        self.kind.current(0)
        self.summary = ttk.Label(filters, style="SuiteSub.TLabel")
        self.summary.grid(row=0, column=3, sticky="e", padx=(6, 0))
        for combo in (self.period, self.kind):
            combo.bind("<<ComboboxSelected>>", self._on_filter)

        next_card = _card(panel, _copy("PRÓXIMO EVENTO", "NEXT EVENT"))
        next_card.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        self.next_art = ttk.Label(next_card, style="SuiteCardText.TLabel")
        self.next_art.grid(row=0, column=1, rowspan=3, sticky="e", padx=(14, 0))
        self.next_art.grid_remove()
        self._art_key = None
        self._photo = None
        self.next_title = ttk.Label(next_card, style="SuiteCardText.TLabel", justify="left")
        self.next_title.grid(row=1, column=0, sticky="ew", pady=(5, 1))
        _wrap(self.next_title)
        self.next_when = ttk.Label(next_card, style="SuiteMuted.TLabel", justify="left")
        self.next_when.grid(row=2, column=0, sticky="ew")
        _wrap(self.next_when)

        card = _card(panel, _copy("Linha do tempo", "Timeline"))
        card.grid(row=4, column=0, sticky="nsew")
        card.rowconfigure(1, weight=1)
        scroll = ttk.Scrollbar(card, orient="vertical")
        self.table = ttk.Treeview(card, columns=self.COLUMNS, show="headings", height=6,
                                  selectmode="browse", style="Suite.Treeview",
                                  yscrollcommand=scroll.set)
        self.table.grid(row=1, column=0, sticky="nsew", pady=(7, 0))
        scroll.grid(row=1, column=1, sticky="ns", pady=(7, 0))
        scroll.configure(command=self.table.yview)
        for column, title, width, minimum, stretch in (
            ("time", _copy("Data e hora", "Date and time"), 121, 104, False),
            ("kind", _copy("Evento", "Event"), 105, 87, False),
            ("game", _copy("Jogo", "Game"), 161, 105, True),
            ("campaign", _copy("Campanha", "Campaign"), 220, 105, True),
        ):
            self.table.heading(column, text=title, anchor="w")
            self.table.column(column, width=width, minwidth=minimum, stretch=stretch, anchor="w")
        self.detail = ttk.Label(card, style="SuiteMuted.TLabel", justify="left")
        self.detail.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(7, 0))
        _wrap(self.detail)
        self.table.bind("<<TreeviewSelect>>", self._select)
        self.table.bind("<Double-Button-1>", self._double_click)
        self.table.bind("<Return>", self.open_selected)

        actions = ttk.Frame(panel, style="Suite.TFrame")
        actions.grid(row=5, column=0, sticky="ew", pady=(9, 0))
        actions.columnconfigure(0, weight=1)
        self.feedback = ttk.Label(actions, style="SuiteSub.TLabel")
        self.feedback.grid(row=0, column=0, sticky="w")
        self.classic = _button(actions, _copy("Agenda clássica", "Classic agenda"), self._open_classic)
        self.classic.grid(row=0, column=1, sticky="e", padx=(0, 6))
        self.export = _button(actions, _agenda_text("export"), self.export_calendar)
        self.export.grid(row=0, column=2, sticky="e", padx=(0, 6))
        self.view = _button(actions, _copy("Ver campanha", "View campaign"), self.open_selected,
                            primary=True)
        self.view.grid(row=0, column=3, sticky="e")

        self._events = {}
        parent.bind("<Map>", lambda event: self.refresh() if event.widget is parent else None, add="+")
        self.refresh()

    def _on_filter(self, _event):
        self.feedback.configure(text="")
        self.refresh()

    @staticmethod
    def _marker_text(event):
        return _agenda_text(f"event_{event.kind}")

    def refresh(self):
        now = datetime.now(timezone.utc)
        period = self.period.current()
        kind = self.kind.current()
        days = self.PERIODS[period if period >= 0 else 1]
        event_kind = self.EVENT_FILTERS[kind if kind >= 0 else 0]
        campaigns = _loaded_campaigns(self.manager)
        events = {
            f"{id(event.campaign)}:{id(event.drop)}:{event.kind}": event
            for event in build_campaign_agenda(campaigns, now=now, days=days)
            if event_kind is None or event.kind == event_kind
        }
        self.summary.configure(text=_agenda_text("count").format(count=len(events)))
        first = next(iter(events.values()), None)
        self.export.configure(state="normal" if first is not None else "disabled")
        if first is not None:
            self.next_title.configure(text=f"{first.campaign.game.name}  •  {first.campaign.name}")
            self.next_when.configure(text=f"{first.when.astimezone():%d/%m/%Y %H:%M}  ·  {self._marker_text(first)}")
            self._update_art(first.campaign)
        else:
            self.next_title.configure(text=_copy("Sem eventos no período", "No events in this period"))
            self.next_when.configure(text=_copy("Horários da Twitch exibidos na hora local.",
                                                "Twitch times are shown in local time."))
            self._update_art(None)
        if self._events != events:
            selected = self.table.selection()
            scroll = self.table.yview()[0]
            self.table.delete(*self.table.get_children())
            for key, item in events.items():
                caption = self._marker_text(item)
                if item.drop is not None:
                    caption = f"{caption} · Drop"
                self.table.insert("", "end", iid=key, values=(
                    item.when.astimezone().strftime("%d/%m %H:%M"),
                    caption, item.campaign.game.name, item.campaign.name))
            self._events = events
            if selected and selected[0] in events:
                self.table.selection_set(selected[0])
                self.table.focus(selected[0])
            self.table.yview_moveto(scroll)
        self._select()

    def _update_art(self, campaign):
        # Reuse a previously decoded cover; never ask the cache to download.
        cache = getattr(self.manager, "_cache", None)
        urls = getattr(cache, "_hashes", None)
        images = getattr(cache, "_images", None)
        url = getattr(campaign, "image_url", None)
        info = urls.get(url) if url is not None and isinstance(urls, Mapping) else None
        key = info.get("hash") if isinstance(info, Mapping) else None
        source = images.get(key) if key is not None and isinstance(images, Mapping) else None
        if isinstance(source, Image.Image) and min(source.size) > 10:
            if key != self._art_key:
                cover = ImageOps.contain(source, (48, 62), Image.Resampling.LANCZOS)
                self._photo = ImageTk.PhotoImage(cover, master=self.frame)
                self._art_key = key
                self.next_art.configure(image=self._photo)
            self.next_art.grid()
        else:
            self.next_art.grid_remove()

    def _selected(self):
        selection = self.table.selection()
        return self._events.get(selection[0]) if selection else None

    def _select(self, _event=None):
        event = self._selected()
        self.view.configure(state=(
            "normal" if event is not None and (
                callable(getattr(self.manager, "open_campaign_details", None)) or
                callable(getattr(self.manager, "open_legacy_inventory", None))
            ) else "disabled"
        ))
        if event is None:
            text = (_copy("Selecione um evento para ver os detalhes.", "Select an event to see details.")
                    if self._events else _agenda_text("empty"))
        else:
            reward = self._reward_name(event)
            text = f"{event.campaign.game.name}  ·  {event.campaign.name}  ·  {reward}"
        self.detail.configure(text=text)

    @staticmethod
    def _reward_name(event):
        if event.drop is None:
            return _agenda_text("all_rewards")
        return event.drop.rewards_text() or event.drop.name

    def _double_click(self, event):
        row = self.table.identify_row(event.y)
        if row:
            self.table.selection_set(row)
            return self.open_selected()
        return None

    def open_selected(self, _event=None):
        event = self._selected()
        if event is None:
            return "break"
        modern = getattr(self.manager, "open_campaign_details", None)
        legacy = getattr(self.manager, "open_legacy_inventory", None)
        if callable(modern):
            modern(event.campaign)
        elif callable(legacy):
            legacy()
            self.manager.inv._reveal_agenda_campaign(event.campaign)
        return "break"

    def _open_classic(self):
        inventory = getattr(self.manager, "inv", None)
        action = getattr(inventory, "_open_agenda", None)
        if callable(action):
            action()

    def export_calendar(self):
        self.refresh()
        events = tuple(self._events.values())
        if not events:
            return
        target = filedialog.asksaveasfilename(
            parent=self.frame.winfo_toplevel(), title=_agenda_text("export_title"),
            initialfile=_agenda_text("export_filename"), defaultextension=".ics",
            filetypes=(("iCalendar", "*.ics"),),
        )
        if not target:
            return
        data = serialize_campaign_calendar(
            events, stamp=datetime.now(timezone.utc),
            event_label=lambda kind: _agenda_text(f"event_{kind}"),
        )
        try:
            Path(target).write_bytes(data)
        except OSError:
            self.feedback.configure(text=_agenda_text("export_failed"))
        else:
            self.feedback.configure(text=_agenda_text("exported").format(count=len(events)))


class DiagnosticsView:
    """Deliberately distinguish local observation from a remote health check."""

    def __init__(self, manager, parent):
        self.manager = manager
        self.frame = panel = _title(
            parent, _copy("Diagnóstico", "Diagnostics"),
            _copy("Consulte o estado conhecido e descubra por que uma campanha não aparece.",
                  "Review the known state and learn why a campaign is not shown."),
        )
        panel.rowconfigure(3, weight=1)
        check_card = _card(panel, _copy("Verificações locais", "Local checks"))
        check_card.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        check_card.columnconfigure(0, weight=1)
        self.status = {}
        for row, (key, label) in enumerate((
            ("interface", _copy("Interface", "Interface")),
            ("engine", _copy("Motor de campanhas", "Campaign engine")),
            ("transport", _copy("Conexão observada", "Observed connection")),
            ("session", _copy("Sessão Twitch", "Twitch session")),
            ("permissions", _copy("Permissões e validade", "Permissions and expiry")),
            ("network", _copy("Alcance externo", "External reachability")),
        ), start=1):
            ttk.Label(check_card, text=label, style="SuiteCardText.TLabel").grid(
                row=row, column=0, sticky="w", pady=(5, 0))
            value = ttk.Label(check_card, anchor="e", style="SuiteMuted.TLabel", justify="right")
            value.grid(row=row, column=1, sticky="e", padx=(12, 0), pady=(5, 0))
            self.status[key] = value

        report = _card(panel, _copy("Campanhas e elegibilidade", "Campaigns and eligibility"))
        report.grid(row=3, column=0, sticky="nsew")
        report.rowconfigure(2, weight=1)
        self.summary = ttk.Label(report, style="SuiteMuted.TLabel", justify="left")
        self.summary.grid(row=1, column=0, sticky="ew", pady=(4, 7))
        _wrap(self.summary)
        scroll = ttk.Scrollbar(report)
        self.reasons = ttk.Treeview(
            report, columns=("reason", "total"), show="headings", height=4,
            selectmode="none", yscrollcommand=scroll.set, style="Suite.Treeview",
        )
        self.reasons.heading("reason", text=_copy("Resultado local", "Local result"), anchor="w")
        self.reasons.heading("total", text=_copy("Campanhas", "Campaigns"), anchor="e")
        self.reasons.column("reason", width=340, minwidth=180)
        self.reasons.column("total", width=105, minwidth=86, stretch=False, anchor="e")
        self.reasons.grid(row=2, column=0, sticky="nsew")
        scroll.grid(row=2, column=1, sticky="ns")
        scroll.configure(command=self.reasons.yview)
        self._reasons_snapshot = None

        actions = ttk.Frame(panel, style="Suite.TFrame")
        actions.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        actions.columnconfigure(0, weight=1)
        self.checked = ttk.Label(actions, style="SuiteSub.TLabel")
        self.checked.grid(row=0, column=0, sticky="w")
        self.details = _button(actions, _copy("Detalhes técnicos", "Technical details"),
                               self._details)
        self.details.grid(row=0, column=1, sticky="e", padx=(0, 8))
        self.run = _button(actions, _copy("Executar análise", "Run diagnostics"), self.run_check,
                           primary=True)
        self.run.grid(row=0, column=2, sticky="e")
        parent.bind("<Map>", lambda event: self.refresh() if event.widget is parent else None, add="+")
        self.refresh()

    def refresh(self):
        ui_version = self.frame.tk.call("info", "patchlevel")
        self.status["interface"].configure(text=f"DropForge {__version__}  ·  Tk {ui_version}")
        reported_state = getattr(getattr(self.manager, "_twitch", None), "_state", None)
        if isinstance(reported_state, State):
            engine = {
                State.IDLE: _copy("Aguardando", "Idle"),
                State.INVENTORY_FETCH: _copy("Atualizando inventário", "Updating inventory"),
                State.GAMES_UPDATE: _copy("Atualizando jogos", "Updating games"),
                State.CHANNELS_FETCH: _copy("Atualizando canais", "Updating channels"),
                State.CHANNELS_CLEANUP: _copy("Revisando canais", "Reviewing channels"),
                State.CHANNEL_SWITCH: _copy("Trocando canal", "Changing channel"),
                State.RESTART: _copy("Reiniciando", "Restarting"),
                State.EXIT: _copy("Encerrando", "Shutting down"),
            }.get(reported_state, _copy("Não informado", "Unknown"))
        else:
            engine = _copy("Não informado", "Unknown")
        self.status["engine"].configure(text=engine)
        ws = getattr(getattr(self.manager, "websockets", None), "_items", {})
        connected_key = _("gui", "websocket", "connected")
        ws_values = (item for item in ws.values() if isinstance(item, Mapping)) if isinstance(ws, Mapping) else ()
        active_count = sum(item.get("status") == connected_key for item in ws_values)
        self.status["transport"].configure(text=(
            _copy("{n} conexão(ões) ativa(s)", "{n} active connection(s)").format(n=active_count)
            if active_count else _copy("Nenhuma conexão observada", "No connection observed")
        ))
        account = getattr(getattr(self.manager, "login", None), "_account_connected", None)
        if account is True:
            session = _copy("Autenticação registrada", "Authentication recorded")
        elif account is False:
            session = _copy("Não conectada nesta sessão", "Not connected in this session")
        else:
            session = _copy("Não informada", "Unknown")
        self.status["session"].configure(text=session)
        self.status["permissions"].configure(text=_copy("Não verificadas aqui", "Not checked here"))
        self.status["network"].configure(text=_copy("Sem teste externo", "No external test"))

        settings = getattr(getattr(self.manager, "_twitch", None), "settings", None)
        loaded = _loaded_campaigns(self.manager)
        if not loaded:
            summary = _copy("Nenhuma campanha carregada nesta sessão.", "No campaigns loaded in this session.")
            rows = ()
        elif settings is None:
            summary = _copy("Configuração indisponível para a análise local.",
                            "Settings unavailable for local analysis.")
            rows = ()
        else:
            try:
                results = diagnose_campaigns(
                    loaded, priority_games=getattr(settings, "priority", ()),
                    excluded_games=getattr(settings, "exclude", ()),
                    priority_only=getattr(settings, "priority_mode", None) is PriorityMode.PRIORITY_ONLY,
                )
            except (AttributeError, TypeError, ValueError):
                summary = _copy("Dados insuficientes para classificar a elegibilidade local.",
                                "Not enough data to classify local eligibility.")
                rows = ()
            else:
                count = Counter(result.reason for result in results)
                summary = _copy(
                    "{n} campanha(s) analisada(s) pelas regras locais. Isso não confirma Drops.",
                    "{n} campaign(s) checked against local rules. This does not confirm Drops.",
                ).format(n=len(results))
                labels = _("gui", "diagnostics", "reasons")
                rows = tuple(
                    (_copy("Passa pelas regras locais", "Passes local rules") if reason is None
                     else labels.get(reason, _copy("Outro resultado", "Other result")), total)
                    for reason, total in sorted(count.items(), key=lambda item: (item[0] is not None, -item[1]))
                )
        self.summary.configure(text=summary)
        if rows != self._reasons_snapshot:
            self.reasons.delete(*self.reasons.get_children())
            for values in rows:
                self.reasons.insert("", "end", values=values)
            self._reasons_snapshot = rows

    def run_check(self):
        self.refresh()
        self.checked.configure(text=_copy("Verificado às {time}", "Checked at {time}").format(
            time=datetime.now().strftime("%H:%M:%S")))

    def _details(self):
        action = getattr(self.manager, "show_diagnostics", None)
        if callable(action):
            action()


class HelpView:
    """Short, keyboard-accessible guidance without reading session data."""

    def __init__(self, manager, parent):
        self.manager = manager
        self.frame = panel = _title(
            parent, _copy("Ajuda", "Help"),
            _copy("Primeiros passos, dúvidas e documentação do DropForge.",
                  "Getting started, common questions and DropForge documentation."),
        )
        panel.rowconfigure(6, weight=1)
        self.entries = {}
        self.toggles = {}

        self._entry(2, "start", _copy("Guia rápido", "Quick guide"),
                    _copy("Navegação e os primeiros passos.", "Navigation and first steps."),
                    _copy(
                        "Abra Conta para verificar a sessão. Em Campanhas, confira as datas e os "
                        "requisitos. Use Jogos para organizar prioridades e a Agenda para acompanhar "
                        "os próximos horários. Ctrl+F abre a busca da tela quando disponível.",
                        "Open Account to check the session. In Campaigns, review dates and requirements. "
                        "Use Games to organize priorities and Agenda to track upcoming times. Ctrl+F "
                        "opens the current view's search when available.",
                    ))
        self._entry(3, "faq", _copy("Perguntas frequentes", "Frequently asked questions"),
                    _copy("Campanhas ausentes, conta e execução em segundo plano.",
                          "Missing campaigns, accounts and background operation."),
                    _copy(
                        "Campanhas ausentes: confira o período e os filtros em Diagnóstico.\n"
                        "Conta desconectada: retorne à tela Conta para seguir o fluxo do aplicativo.\n"
                        "Janela fechada: minimize para a bandeja se quiser manter o programa aberto.",
                        "Missing campaigns: check the dates and filters in Diagnostics.\n"
                        "Signed out: return to Account to continue in the application.\n"
                        "Window closed: minimize to the tray if you want to leave the application open.",
                    ))
        self._entry(4, "docs", _copy("Documentação", "Documentation"),
                    _copy("Guias completos, links e suporte do projeto original.",
                          "Full guides, links and support for the original project."),
                    action=self._legacy)
        self._entry(5, "about", _copy("Sobre o DropForge", "About DropForge"),
                    _copy("Versão, créditos e licença.", "Version, credits and license."),
                    _copy(f"DropForge {__version__}, baseado no Twitch Drops Miner de DevilXD. "
                          "Licença MIT. Os créditos e os links do projeto ficam em Documentação.",
                          f"DropForge {__version__}, based on Twitch Drops Miner by DevilXD. "
                          "MIT licensed. Project links and credits are in Documentation."))

    def _entry(self, row, key, title, subtitle, explanation=None, *, action=None):
        card = _card(self.frame, title)
        card.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        subtitle_label = ttk.Label(card, text=subtitle, style="SuiteMuted.TLabel", justify="left")
        subtitle_label.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        _wrap(subtitle_label)

        if explanation is not None:
            details = ttk.Label(card, text=explanation, style="SuiteCardText.TLabel", justify="left")
            details.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(9, 0))
            _wrap(details)
            details.grid_remove()
            self.entries[key] = details
        action = action or partial(self._toggle, key)
        button = _button(card, _copy("Abrir", "Open") if explanation is None else
                         _copy("Ver mais", "See more"), action)
        button.grid(row=0, column=1, rowspan=2, sticky="e", padx=(12, 0))
        self.toggles[key] = button

    def _toggle(self, key):
        open_next = not bool(self.entries[key].winfo_manager())
        for name, details in self.entries.items():
            details.grid_remove()
            self.toggles[name].configure(text=_copy("Ver mais", "See more"))
        if open_next:
            self.entries[key].grid()
            self.toggles[key].configure(text=_copy("Recolher", "Collapse"))

    def _legacy(self):
        action = getattr(self.manager, "open_legacy_help", None)
        if callable(action):
            action()
