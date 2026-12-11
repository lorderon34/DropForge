"""Shared desktop chrome, session notifications and campaign directory."""

from collections import deque
from datetime import datetime
import os
import sys
import time
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

from overview import caption
from interface_icons import icon


def campaign_state(campaign, current, paused):
    if campaign.expired:
        return caption("Encerrada", "Ended")
    if campaign.finished:
        return caption("Concluída", "Completed")
    if campaign.upcoming:
        return caption("Agendada", "Upcoming")
    if not campaign.eligible:
        return caption("Não elegível", "Ineligible")
    if paused:
        return caption("Pausada", "Paused")
    if campaign is current:
        return caption("Em andamento", "In progress")
    return caption("Disponível", "Available")


class CampaignDirectory:
    def __init__(self, parent, manager):
        self.manager = manager
        self.campaigns = {}
        self.last_rows = None
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(1, weight=1)
        tools = ttk.Frame(parent)
        tools.grid(sticky="ew", pady=(2, 12))
        tools.columnconfigure(1, weight=1)
        ttk.Label(tools, text=caption("Buscar", "Search")).grid(
            row=0, column=0, padx=(0, 8)
        )
        self.query = tk.StringVar(tools)
        self.search = ttk.Entry(tools, textvariable=self.query)
        self.search.grid(row=0, column=1, sticky="ew")
        self.query.trace_add("write", lambda *_: self.refresh())
        ttk.Button(
            tools,
            text=caption("Agenda de campanhas", "Campaign calendar"),
            command=manager.inv._open_agenda,
        ).grid(row=0, column=2, padx=(12, 0))
        body = ttk.Frame(parent, style="Card.TFrame", padding=10)
        body.grid(row=1, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        cols = ("game", "campaign", "progress", "remaining", "state")
        self.table = ttk.Treeview(
            body, columns=cols, show="headings", selectmode="browse"
        )
        self.table.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(body, command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.grid(row=0, column=1, sticky="ns")
        for col, title, width in zip(
            cols,
            (
                caption("Jogo", "Game"),
                caption("Campanha", "Campaign"),
                caption("Progresso", "Progress"),
                caption("Restante", "Remaining"),
                "Status",
            ),
            (145, 235, 85, 85, 130),
        ):
            self.table.heading(col, text=title, anchor="w")
            self.table.column(col, width=width, minwidth=60, anchor="w")
        foot = ttk.Frame(parent)
        foot.grid(row=2, sticky="ew", pady=(10, 0))
        foot.columnconfigure(0, weight=1)
        self.count = ttk.Label(foot, style="Muted.TLabel")
        self.count.grid(row=0, column=0, sticky="w")
        self.open = ttk.Button(
            foot,
            text=caption("Ver campanha", "View campaign"),
            style="Primary.TButton",
            command=self.reveal,
            state="disabled",
        )
        self.open.grid(row=0, column=1)
        self.table.bind(
            "<<TreeviewSelect>>",
            lambda _: self.open.configure(
                state="normal" if self.table.selection() else "disabled"
            ),
        )
        self.table.bind("<Return>", lambda _: self.reveal())
        self.table.bind(
            "<Double-1>",
            lambda e: self.reveal() if self.table.identify_row(e.y) else None,
        )

    def refresh(self):
        m = self.manager
        current = getattr(m.progress._drop, "campaign", None)
        paused = getattr(m._twitch, "observer_paused", False)
        query = self.query.get().strip().casefold()
        rows = {}
        campaigns = {}
        for c in getattr(m._twitch, "inventory", ()):
            if query not in (c.game.name + " " + c.name).casefold():
                continue
            campaigns[c.id] = c
            rows[c.id] = (
                c.game.name,
                c.name,
                f"{c.progress:.0%}" if c.total_drops else "—",
                f"{c.remaining_minutes} min" if c.total_drops else "—",
                campaign_state(c, current, paused),
            )
        self.campaigns = campaigns
        previous = self.last_rows or {}
        order_changed = tuple(previous) != tuple(rows)
        if self.last_rows is not None and not order_changed and previous == rows:
            return
        removed = previous.keys() - rows.keys()
        if removed:
            self.table.delete(*removed)
        for key, row in rows.items():
            if key not in previous:
                self.table.insert("", "end", iid=key, values=row)
            elif previous[key] != row:
                self.table.item(key, values=row)
        if order_changed and rows:
            self.table.set_children("", *rows)
        if self.last_rows is None or len(previous) != len(rows):
            self.count.configure(
                text=(caption("Campanhas", "Campaigns") + f"  ·  {len(rows)}"
                      if rows else caption("Nenhuma campanha para exibir.", "No campaigns to show."))
            )
        self.last_rows = rows

    def reveal(self):
        selection = self.table.selection()
        if selection and selection[0] in self.campaigns:
            self.manager.tabs.select_tab(1)
            self.manager.inv._reveal_agenda_campaign(self.campaigns[selection[0]])


class SessionBar:
    """Shared controls for all pages. Only sample resources while the window is visible."""

    def __init__(self, manager, shell):
        self.manager = manager
        self.messages = deque(maxlen=100)
        self.unread = 0
        self.popup = None
        self.timer = None
        self.previous = None
        self.page = ttk.Frame(shell, style="Page.TFrame", padding=(25, 9, 16, 0))
        self.page.grid(row=0, column=1, sticky="ew")
        self.page.columnconfigure(0, weight=1)
        self.title = ttk.Label(self.page, style="PageTitle.TLabel")
        self.title.grid(row=0, column=0, sticky="w")
        self.subtitle = ttk.Label(self.page, style="Muted.TLabel")
        self.subtitle.grid(row=1, column=0, columnspan=4, sticky="w", pady=(2, 4))
        self.monitor_tools = ttk.Frame(self.page)
        ttk.Button(self.monitor_tools, text="Mini HUD", command=manager.show_hud).pack(
            side="left"
        )
        ttk.Button(
            self.monitor_tools,
            text=caption("Diagnóstico", "Diagnostics"),
            command=manager.show_diagnostics,
        ).pack(side="left", padx=(4, 0))
        self.indicator = ttk.Label(self.page, style="Status.TLabel", padding=(10, 5))
        self.indicator.grid(row=0, column=1, padx=6)
        self.bell = ttk.Button(self.page, command=self.notifications)
        self.bell.grid(row=0, column=2, padx=4)
        self.profile_button = ttk.Button(
            self.page,
            text=caption("Conta", "Account"),
            command=manager.overview.account,
        )
        self.profile_button.grid(row=0, column=3)
        footer = ttk.Frame(shell, style="Sidebar.TFrame", padding=(15, 3))
        footer.grid(row=2, column=0, columnspan=2, sticky="ew")
        footer.columnconfigure(0, weight=1)
        self.status = ttk.Label(footer, style="Footer.TLabel", anchor="w", width=1)
        self.status.grid(row=0, column=0, sticky="ew")
        self.usage = ttk.Label(footer, style="Footer.TLabel")
        self.usage.grid(row=0, column=1)
        self.update_bell()
        self.page.bind("<Map>", self.start)
        self.page.bind("<Unmap>", self.stop)
        self.page.bind("<Destroy>", self.stop)
        manager.tabs.add_view_event(lambda _: self.update_title())
        self.update_title()

    def theme_icons(self, dark):
        tint = "#d2c4ea" if dark else "#584468"
        image = lambda n: icon(self.page, n, tint)
        tabs = self.manager.tabs
        self.icons = [
            image(n)
            for n in (
                "home",
                "box",
                "settings",
                "help",
                "clock",
                "monitor",
                "layers",
                "user",
                "bell",
            )
        ]
        for i, button in enumerate(tabs._nav_buttons):
            button.configure(
                text="  " + tabs._nav_labels[i], image=self.icons[i], compound="left"
            )
        tabs.account_nav.configure(
            text="  " + caption("Conta", "Account"),
            image=self.icons[7],
            compound="left",
        )
        self.diagnostics_icon = image("pulse")
        tabs.diagnostics_nav.configure(image=self.diagnostics_icon, compound="left",
                                       text="  " + caption("Diagnóstico", "Diagnostics"))
        self.bell.configure(image=self.icons[-1], compound="left")
        self.profile_button.configure(image=self.icons[7], compound="left")

    def update_title(self):
        m = self.manager
        index = m.tabs.current_tab()
        accounts = index == 2 and m.settings._active_section == "account"
        titles = (
            caption("Visão geral", "Overview"),
            caption("Inventário", "Inventory"),
            caption("Conta", "Account")
            if accounts
            else caption("Configurações", "Settings"),
            caption("Ajuda", "Help"),
            caption("Histórico", "History"),
            "Monitor",
            caption("Campanhas", "Campaigns"),
        )
        descriptions = (
            caption(
                "Acompanhe suas campanhas, seus Drops e sua sessão.",
                "Track your campaigns, Drops and session.",
            ),
            caption(
                "Encontre recompensas, requisitos e progresso por jogo.",
                "Find rewards, requirements and progress by game.",
            ),
            caption(
                "Gerencie suas conexões e perfis.",
                "Manage your connections and profiles.",
            )
            if accounts
            else caption(
                "Organize seus jogos e personalize o DropForge.",
                "Organize your games and personalize DropForge.",
            ),
            caption(
                "Consulte os atalhos, instruções e links do projeto.",
                "Browse shortcuts, instructions and project links.",
            ),
            caption(
                "Consulte os resgates confirmados nesta conta.",
                "Review confirmed claims for this account.",
            ),
            caption(
                "Confira o canal, as conexões e a atividade do motor.",
                "Inspect channels, connections and engine activity.",
            ),
            caption(
                "Explore campanhas e abra suas recompensas no inventário.",
                "Explore campaigns and open their rewards in the inventory.",
            ),
        )
        if index == 5:
            self.monitor_tools.grid(row=0, column=4, padx=(6, 0))
        else:
            self.monitor_tools.grid_remove()
        self.title.configure(text=titles[index])
        self.subtitle.configure(text=descriptions[index])
        if index == 6:
            m.campaign_directory.refresh()
        m.tabs.account_nav.configure(
            style="NavActive.TButton" if accounts else "Nav.TButton"
        )
        if index == 2:
            m.tabs._nav_buttons[2].configure(
                style="Nav.TButton" if accounts else "NavActive.TButton"
            )

    def start(self, event):
        self.stop(event)
        self.previous = None
        self.tick()

    def stop(self, event):
        if self.timer:
            self.page.after_cancel(self.timer)
            self.timer = None

    def tick(self):
        self.timer = self.page.after(2000, self.tick)
        m = self.manager
        inventory = getattr(m._twitch, "inventory", ())
        count = sum(
            c.active and bool(c.total_drops) and not c.finished for c in inventory
        )
        watching = getattr(m._twitch, "watching_channel", None)
        active = watching is not None and watching.get_with_default(None) is not None
        paused = getattr(m._twitch, "observer_paused", False)
        label = (
            caption("Pausado", "Paused")
            if paused
            else caption("Observador ativo", "Observer active")
            if active
            else caption("Em espera", "Standby")
        )
        self.indicator.configure(
            text="●  " + label,
            style="ObserverActive.TLabel"
            if active and not paused
            else "ObserverIdle.TLabel",
        )
        watcher = getattr(m._twitch, "_watching_task", None)
        engine = (
            caption("Motor online", "Engine online")
            if watcher is not None and not watcher.done()
            else caption("Motor em espera", "Engine on standby")
        )
        self.status.configure(
            text=f"{engine}   ·   {m.status._text or label}     │     {caption('Campanhas ativas', 'Active campaigns')}   {count}"
        )
        now, cpu = time.monotonic(), time.process_time()
        usage = "CPU   —"
        if self.previous:
            wall, used = self.previous
            load = 100 * (cpu - used) / max(0.001, now - wall) / (os.cpu_count() or 1)
            usage = f"CPU   {load:.1f}%"
        self.previous = now, cpu
        if sys.platform == "win32":
            import win32api, win32process

            try:
                mem = win32process.GetProcessMemoryInfo(win32api.GetCurrentProcess())[
                    "WorkingSetSize"
                ]
                usage += f"      RAM   {mem / 1048576:.0f} MiB"
            except OSError:
                pass
        self.usage.configure(text=usage)
        if m.tabs.current_tab() == 6:
            m.campaign_directory.refresh()

    def update_bell(self):
        self.bell.configure(
            text=caption("Notificações", "Notifications")
            + (f"  ({self.unread})" if self.unread else "")
        )

    def notify(self, message):
        self.messages.appendleft((datetime.now().strftime("%H:%M"), message))
        if self.popup and self.popup.winfo_exists():
            self.fill_notifications()
        else:
            self.unread = min(100, self.unread + 1)
        self.update_bell()

    def fill_notifications(self):
        self.feed.configure(state="normal")
        self.feed.delete("1.0", "end")
        text = "\n\n".join(f"{when}   {msg}" for when, msg in self.messages)
        self.feed.insert(
            "1.0",
            text
            or caption(
                "Nenhuma notificação nesta sessão.", "No notifications this session."
            ),
        )
        self.feed.configure(state="disabled")

    def notifications(self):
        if self.popup and self.popup.winfo_exists():
            self.popup.lift()
            return
        self.popup = window = tk.Toplevel(self.manager._root)
        window.title(caption("Notificações", "Notifications"))
        window.transient(self.manager._root)
        window.geometry("460x320")
        panel = ttk.Frame(window, padding=18)
        panel.pack(expand=True, fill="both")
        ttk.Label(
            panel,
            text=caption("Notificações da sessão", "Session notifications"),
            style="PageTitle.TLabel",
        ).pack(anchor="w")
        style = self.manager._style
        self.feed = tk.Text(
            panel,
            wrap="word",
            borderwidth=0,
            padx=10,
            pady=10,
            font="TkDefaultFont",
            background=style.lookup("Card.TFrame", "background"),
            foreground=style.lookup("TLabel", "foreground"),
        )
        self.feed.pack(expand=True, fill="both", pady=(10, 0))
        window.bind("<Escape>", lambda _: window.destroy())
        self.unread = 0
        self.fill_notifications()
        self.update_bell()


def apply_surfaces(manager, dark, surface, border, accent, base, header):
    """Nine-slice cards and controls keep their corners at every window size."""
    style = manager._style
    if not hasattr(manager, "_surface_images"):
        manager._surface_images = {}
    suffix = "Night" if dark else "Day"

    def element(key, colors):
        name = "DropForge." + suffix + key
        if name not in style.element_names():
            images = []
            for fill, outline in colors:
                image = Image.new("RGBA", (30, 30))
                ImageDraw.Draw(image).rounded_rectangle(
                    (0, 0, 29, 29), radius=9, fill=fill, outline=outline
                )
                images.append(ImageTk.PhotoImage(image, master=manager._root))
            manager._surface_images[name] = images
            states = (
                [("pressed", images[1]), ("active", images[1])]
                if len(images) > 1
                else []
            )
            style.element_create(
                name, "image", images[0], *states, border=10, padding=0, sticky="nsew"
            )
        return name

    for name, fill, ink in (
        (
            "ObserverActive",
            "#203c33" if dark else "#d9f3e4",
            "#91e9bd" if dark else "#155637",
        ),
        ("ObserverIdle", header, "#d5cbe4" if dark else "#524563"),
    ):
        pill = element(name, [(fill, border)])
        target = name + ".TLabel"
        style.configure(target, foreground=ink, background=fill)
        style.layout(
            target,
            [
                (
                    pill,
                    {
                        "sticky": "nswe",
                        "children": [
                            (
                                "Label.padding",
                                {
                                    "sticky": "nswe",
                                    "children": [("Label.label", {"sticky": "nswe"})],
                                },
                            )
                        ],
                    },
                )
            ],
        )
    for styles, key, colors in [
        (
            ("Card.TFrame", "SettingsCard.TFrame", "Header.TFrame", "Topbar.TFrame"),
            "Card",
            [(surface, border)],
        ),
        (("Hero.TFrame",), "Hero", [("#33273f" if dark else "#eee3f6", border)]),
    ]:
        name = element(key, colors)
        for target in styles:
            style.layout(
                target,
                [
                    (
                        name,
                        {
                            "sticky": "nswe",
                            "children": [("Frame.padding", {"sticky": "nswe"})],
                        },
                    )
                ],
            )
    for target, key, colors in [
        ("TButton", "Button", [(header, border), (surface, accent)]),
        ("Primary.TButton", "Primary", [("#7943b9", "#8854c5"), ("#663498", accent)]),
        (
            "NavActive.TButton",
            "Selection",
            [
                ("#50336e" if dark else "#ead9fb", accent),
                ("#604179" if dark else "#e1cbf4", accent),
            ],
        ),
    ]:
        name = element(key, colors)
        style.layout(
            target,
            [
                (
                    name,
                    {
                        "sticky": "nswe",
                        "children": [
                            (
                                "Button.padding",
                                {
                                    "sticky": "nswe",
                                    "children": [
                                        (
                                            "Button.focus",
                                            {
                                                "sticky": "nswe",
                                                "children": [
                                                    ("Button.label", {"sticky": "nswe"})
                                                ],
                                            },
                                        )
                                    ],
                                },
                            )
                        ],
                    },
                )
            ],
        )
