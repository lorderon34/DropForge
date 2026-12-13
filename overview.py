"""Live overview for the desktop navigation shell."""

import asyncio
import tkinter as tk
from datetime import datetime, timezone
from tkinter.font import Font
from tkinter import ttk

from constants import PriorityMode
from translate import _
from interface_icons import icon


def caption(pt, en):
    return pt if _.current == "Português" else en


class Overview(tk.Canvas):
    def __init__(self, master, manager):
        super().__init__(master, highlightthickness=0, borderwidth=0)
        self.manager = manager
        self._snapshot = None
        self._timer = None
        self._art_task = None
        self._art_url = None
        self._image = None
        self._buttons = {}
        self._fonts = {}
        self._icons = {}
        self._featured = None
        self.bind("<Map>", self._start)
        self.bind("<Unmap>", self._stop)
        self.bind(
            "<Configure>", lambda e: self.refresh() if self.winfo_ismapped() else None
        )
        self.bind("<Destroy>", self._stop)

    def _start(self, event):
        self._stop(event)
        self._tick()

    def _stop(self, event):
        if self._timer:
            self.after_cancel(self._timer)
            self._timer = None
        if self._art_task and not self._art_task.done():
            self._art_task.cancel()
            self._art_url = None

    def _tick(self):
        self._timer = self.after(1000, self._tick)
        self.refresh()

    def _art(self, url):
        if url == self._art_url:
            return
        if self._art_task:
            self._art_task.cancel()
        self._image = None
        self._art_url = None
        if not url:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._art_url = url

        async def load():
            photo = await self.manager._cache.get(url, size=(126, 168))
            if self._art_url == url:
                self._image = photo
                self.refresh()

        self._art_task = loop.create_task(load())

    def _font(self, pixels, bold=False):
        key = (pixels, bold)
        if key not in self._fonts:
            self._fonts[key] = Font(
                self,
                family="Segoe UI",
                size=-pixels,
                weight="bold" if bold else "normal",
            )
        return self._fonts[key]

    def _text(self, x, y, value, size=15, color=None, bold=False, width=None, **kw):
        font = self._font(size, bold)
        value = str(value)
        if width and font.measure(value) > width:
            low, high = 0, len(value)
            while low < high:
                mid = (low + high + 1) // 2
                if font.measure(value[:mid] + "…") <= width:
                    low = mid
                else:
                    high = mid - 1
            value = value[:low] + "…"
        return self.create_text(
            x, y, text=value, font=font, fill=color or self.fg, anchor="w", **kw
        )

    def _box(self, x, y, w, h, color, radius=14, edge=None):
        r = min(radius, w / 2, h / 2)
        points = (
            x + r,
            y,
            x + w - r,
            y,
            x + w,
            y,
            x + w,
            y + r,
            x + w,
            y + h - r,
            x + w,
            y + h,
            x + w - r,
            y + h,
            x + r,
            y + h,
            x,
            y + h,
            x,
            y + h - r,
            x,
            y + r,
            x,
            y,
            x + r,
            y,
        )
        self.create_polygon(
            points, smooth=True, splinesteps=16, fill=color, outline=edge or color
        )

    def _button(self, key, x, y, w, h, label, command, accent=False):
        button = self._buttons.get(key)
        if button is None:
            button = self._buttons[key] = ttk.Button(self, cursor="hand2", command=command)
        button.configure(
            text=label,
            style="Primary.TButton" if accent else "TButton",
        )
        button.place(x=int(x), y=int(y), width=int(w), height=int(h))

    def account(self):
        self.manager.tabs.select_tab(2)
        self.manager.settings._show_section("account")

    def toggle_observer(self):
        m = self.manager
        task = getattr(m._twitch, "_watching_task", None)
        if not m.login._account_connected:
            self.account()
        elif task is not None and not task.done() and not m._twitch.observer_paused:
            m._twitch.pause_observer()
        else:
            m._twitch.start_observer()
        self.refresh()

    def campaign(self):
        self.manager.tabs.select_tab(1)
        if self._featured:
            self.manager.inv._reveal_agenda_campaign(self._featured)

    def refresh(self):
        m = self.manager
        if not hasattr(m, "history"):
            return
        w, h = self.winfo_width(), self.winfo_height()
        if w < 200 or h < 180:
            return
        dark = m._twitch.settings.dark_mode
        inventory = getattr(m._twitch, "inventory", ())
        campaigns = [
            c for c in inventory if c.active and c.total_drops and not c.finished
        ]
        drop = m.progress._drop
        settings = m._twitch.settings
        priority_only = settings.priority_mode is PriorityMode.PRIORITY_ONLY
        def allowed(c):
            name = c.game.name
            return (c.eligible and name not in settings.exclude
                    and (not priority_only or name in settings.priority))
        campaign = drop.campaign if drop else next((c for c in campaigns if allowed(c)), None)
        # Keep the featured campaign visible in the three-row summary.
        for index, candidate in enumerate(campaigns):
            if candidate is campaign:
                campaigns.insert(0, campaigns.pop(index))
                break
        self._featured = campaign
        self._art(getattr(campaign, "image_url", None))
        paused = getattr(m._twitch, "observer_paused", False)
        watching = getattr(m._twitch, "watching_channel", None)
        watching = watching is not None and watching.get_with_default(None) is not None
        rows = [
            (
                c.game.name,
                c.progress,
                c.remaining_minutes,
                caption("Pausada", "Paused")
                if paused
                else caption("Em andamento", "In progress")
                if watching and drop and c is drop.campaign
                else caption("Disponível", "Available") if allowed(c)
                else caption("Fora da fila", "Outside queue"),
            )
            for c in campaigns[:3]
        ]
        connected = m.login._account_connected
        profiles = getattr(m.settings, "_account_profiles", None)
        profile = (
            m.settings._account_profile_name(profiles.active) if profiles else "Twitch"
        )
        if connected:
            profile = (
                getattr(getattr(m._twitch, "_auth_state", None), "login_name", "")
                or profile
            )
        status = m.status._text or caption("Aguardando", "Waiting")
        pending = sum(c.remaining_drops for c in campaigns if c.eligible)
        claimed = sum(c.claimed_drops for c in inventory)
        title = (
            campaign.game.name
            if campaign
            else caption("Aguardando campanha", "Waiting for a campaign")
        )
        subtitle = (
            campaign.name
            if campaign
            else caption(
                "O destaque aparece ao sincronizar o inventário.",
                "Your featured campaign appears after inventory sync.",
            )
        )
        if campaigns and campaign is None:
            title = caption("Nenhuma campanha na fila", "No campaign in queue")
            subtitle = caption("Confira os motivos em Diagnóstico.", "See Diagnostics for the reasons.")
        if drop:
            subtitle = drop.rewards_text().replace("\n", " · ")
        minutes_text = f'{drop.real_current_minutes}/{drop.required_minutes} min' if drop else ''
        featured = drop or campaign
        progress = featured.progress if featured else None
        remaining = featured.remaining_minutes if featured else None
        waiting = watching and getattr(m._twitch, "progress_waiting", False)
        if waiting:
            heading = caption("AGUARDANDO SINCRONIZAÇÃO", "WAITING FOR SYNC")
        elif drop:
            heading = caption("DROP SELECIONADO", "SELECTED DROP")
        else:
            heading = caption("CAMPANHA EM DESTAQUE", "FEATURED CAMPAIGN")
        watching_task = getattr(m._twitch, "_watching_task", None)
        enabled = watching_task is not None and not watching_task.done() and not paused
        thumbnails = tuple(
            m._cache.resident_thumbnail(c.image_url, (23, 30))
            if getattr(c, "image_url", None)
            else None
            for c in campaigns[:3]
        )
        state = (
            thumbnails,
            enabled,
            w,
            h,
            dark,
            connected,
            paused,
            watching,
            profile,
            status,
            len(campaigns),
            pending,
            claimed,
            title,
            subtitle,
            heading,
            minutes_text,
            progress,
            remaining,
            rows,
            self._image,
        )
        seconds = int((datetime.now(timezone.utc) - m._session_started).total_seconds())
        clock = f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"
        if state == self._snapshot:
            self.itemconfigure("clock", text=clock)
            return
        self._snapshot = state
        self.delete("all")
        self.fg = "#f5f3fb" if dark else "#251c34"
        self.muted = "#bcb7cb" if dark else "#625670"
        self.edge = "#343044" if dark else "#dcd4e6"
        self.button_bg = "#302b3f" if dark else "#f1edf7"
        base = "#14131f" if dark else "#f6f3fa"
        card = "#222130" if dark else "#ffffff"
        hero = "#30263f" if dark else "#eae0f4"
        purple = "#c38aff" if dark else "#7836b6"
        green = "#7ae3b4" if dark else "#176345"
        self.configure(bg=base)
        left, gap = 12, 14
        width = w - 2 * left
        labels = [
            caption("Campanhas ativas", "Active campaigns"),
            caption("Drops pendentes", "Pending Drops"),
            caption("Drops coletados", "Claimed Drops"),
            caption("Tempo de sessão", "Session time"),
        ]
        col = (width - gap * 3) / 4
        for i, (label, val, symbol, tint) in enumerate(
            zip(
                labels,
                [len(campaigns), pending, claimed, clock],
                ["gift", "calendar", "check", "clock"],
                [
                    purple,
                    "#82b5ed" if dark else "#31679c",
                    green,
                    "#ebbd6d" if dark else "#896027",
                ],
            )
        ):
            x = left + i * (col + gap)
            self._box(x, 4, col, 83, card, edge=self.edge)
            key = (symbol, tint)
            if key not in self._icons:
                self._icons[key] = icon(self, symbol, tint, 29)
            self.create_image(x + 30, 47, image=self._icons[key])
            self._text(x + 54, 28, label, 14, self.muted, width=col - 62)
            self._text(
                x + 54, 59, val, 23, bold=True, tags=("clock",) if i == 3 else ()
            )

        y = 105
        a = int((width - gap) * 0.635)
        b = width - a - gap
        right = left + a + gap
        hero_h = max(192, min(260, int((h - y - 42) * 0.49)))
        self._box(left, y, a, hero_h, hero, edge=self.edge)
        # Game artwork belongs to the selected campaign. A geometric brand motif fills idle sessions.
        ax = left + a - 88
        # A tonal band behind the artwork keeps the left side quiet for long titles.
        for band in range(36):
            t = band / 35
            first, last = (
                ((48, 38, 63), (76, 53, 96))
                if dark
                else ((234, 224, 244), (211, 191, 229))
            )
            shade = "#" + "".join(
                f"{round(v + (end - v) * t):02x}" for v, end in zip(first, last)
            )
            start = left + a * 0.48 + band * (a * 0.50 / 36)
            self.create_rectangle(
                start,
                y + 4,
                start + a * 0.50 / 36 + 1,
                y + hero_h - 4,
                fill=shade,
                outline="",
            )
        if self._image:
            self.create_image(ax, y + hero_h / 2, image=self._image)
        else:
            for size, colr in [(60, "#453255"), (43, "#59416b"), (24, "#81599b")]:
                if not dark:
                    colr = {
                        "#453255": "#dfd2eb",
                        "#59416b": "#d4bfdf",
                        "#81599b": "#b490c8",
                    }[colr]
                self.create_polygon(
                    ax,
                    y + hero_h / 2 - size,
                    ax + size * 0.76,
                    y + hero_h / 2,
                    ax,
                    y + hero_h / 2 + size,
                    ax - size * 0.76,
                    y + hero_h / 2,
                    fill=colr,
                )
        tx = left + 22
        self._text(
            tx,
            y + 25,
            heading,
            12,
            purple,
            True,
        )
        self._text(tx, y + 62, title, 26, bold=True, width=a - 180)
        self._text(tx, y + 88, subtitle, 14, self.muted, width=a - 174)
        bw = max(70, a - 236)
        self._box(tx, y + 116, bw, 10, self.button_bg, 5)
        if progress:
            self._box(tx, y + 116, max(2, bw * progress), 10, "#a86aef", 5)
        self._text(
            tx + bw + 10,
            y + 120,
            f"{progress:.0%}" if progress is not None else "—",
            15,
            bold=True,
        )
        if minutes_text:
            self._text(tx, y + 140, minutes_text, 13, self.muted, width=a - 174)
        duration = lambda n: f"{n // 60:d}h {n % 60:02d}min" if n >= 60 else f"{n} min"
        self._text(
            tx,
            y + hero_h - 28,
            caption("Restante  ·  ", "Remaining  ·  ")
            + (duration(remaining) if remaining is not None else "—"),
            15,
            bold=True,
        )
        self._button(
            "campaign",
            left + a - 150,
            y + hero_h - 48,
            132,
            33,
            caption("Ver campanha", "View campaign")
            if campaign
            else caption("Ver inventário", "View inventory"),
            self.campaign,
            True,
        )

        self._box(right, y, b, hero_h, card, edge=self.edge)
        self._text(
            right + 18, y + 26, caption("Ações rápidas", "Quick actions"), 19, bold=True
        )
        observer = (
            caption("Pausar observador", "Pause observer")
            if enabled
            else caption("Iniciar observador", "Start observer")
        )

        actions = [
            ("observer", observer, self.toggle_observer),
            (
                "games",
                caption("Gerenciar campanhas", "Manage campaigns"),
                lambda: m.tabs.select_tab(6),
            ),
            (
                "claim",
                caption("Resgatar recompensas", "Claim rewards"),
                m.claim_ready_rewards,
            ),
            (
                "tray",
                caption("Minimizar para bandeja", "Minimize to tray"),
                m.tray.minimize,
            ),
        ]
        bh = min(37, (hero_h - 62) / 4 - 4)
        for i, (key, label, cmd) in enumerate(actions):
            self._button(
                key, right + 14, y + 49 + i * (bh + 5), b - 28, bh, label, cmd, i == 0
            )

        y += hero_h + 16
        bottom = h - 8
        self._box(left, y, a, bottom - y, card, edge=self.edge)
        self._text(tx, y + 25, labels[0] + "  ·  " + str(len(campaigns)), 19, bold=True)
        self._button(
            "all",
            left + a - 105,
            y + 8,
            90,
            32,
            caption("Ver todas", "View all"),
            lambda: m.tabs.select_tab(6),
        )
        self._text(tx, y + 60, caption("Jogo", "Game"), 13, self.muted)
        self._text(
            left + a * 0.38, y + 60, caption("Progresso", "Progress"), 13, self.muted
        )
        self._text(
            left + a * 0.59, y + 60, caption("Restante", "Remaining"), 13, self.muted
        )
        self._text(left + a * 0.76, y + 60, "Status", 13, self.muted)
        self.create_line(tx, y + 77, left + a - 18, y + 77, fill=self.edge)
        if not rows:
            self._text(
                tx,
                y + 105,
                caption(
                    "Nenhuma campanha ativa no inventário.",
                    "No active campaigns in inventory.",
                ),
                15,
                self.muted,
                width=a - 40,
            )
        for i, (game, pct, mins, row_state) in enumerate(rows):
            cy = y + 97 + i * min(43, (bottom - y - 90) / 3)
            thumbnail = thumbnails[i]
            if thumbnail:
                self.create_image(tx + 12, cy, image=thumbnail)
            self._text(
                tx + (32 if thumbnail else 0),
                cy,
                game,
                15,
                bold=True,
                width=a * 0.31 - (32 if thumbnail else 0),
            )
            bar = a * 0.095
            self._box(left + a * 0.38, cy - 4, bar, 8, self.button_bg, 4)
            if pct:
                self._box(left + a * 0.38, cy - 4, max(2, bar * pct), 8, purple, 4)
            self._text(left + a * 0.38 + bar + 7, cy, f"{pct:.0%}", 14, purple, True)
            self._text(left + a * 0.59, cy, duration(mins), 14)
            self._text(
                left + a * 0.76,
                cy,
                row_state,
                13,
                green if watching else self.muted,
                width=a * 0.22,
            )
        self._box(right, y, b, bottom - y, card, edge=self.edge)
        self._text(
            right + 18,
            y + 25,
            caption("Status da conta", "Account status"),
            19,
            bold=True,
        )
        self._text(right + 18, y + 65, profile, 21, purple, True, width=b - 36)
        self._text(
            right + 18,
            y + 90,
            caption("●  Conectada", "●  Connected")
            if connected
            else caption("○  Desconectada", "○  Disconnected"),
            14,
            green if connected else self.muted,
        )
        self._button(
            "account",
            right + 14,
            min(y + 115, bottom - 42),
            b - 28,
            34,
            caption("Gerenciar conta", "Manage account"),
            self.account,
        )
