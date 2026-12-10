import tkinter as tk
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from tkinter import ttk
from unittest.mock import Mock, patch

from PIL import Image

from dropforge_campaign_views import (
    ACTIVE, ALL, AVAILABLE, CLAIMED, CLOSED, LOCKED, PENDING, UNKNOWN,
    UPCOMING, CampaignsView, RewardsView, _snapshot,
)
from translate import _


NOW = datetime.now(timezone.utc)


def reward(label, *, progress=.25, claimed=False, available=False, prerequisites=True):
    return NS(
        id=label, name=label, progress=progress, is_claimed=claimed, can_claim=available,
        preconditions_met=prerequisites, benefits=[],
    )


def campaign(label, *, state=ACTIVE, eligible=True, drops=None, end=2):
    return NS(
        id=label, game=NS(name=label), name="Temporada",
        active=state == ACTIVE, upcoming=state == UPCOMING, expired=state == CLOSED,
        finished=False, progress=.25, remaining_minutes=45,
        starts_at=NOW - timedelta(hours=1), ends_at=NOW + timedelta(hours=end),
        eligible=eligible, allowed_channels=[NS(name="Canal de exemplo")],
        image_url="https://example.invalid/art", drops=drops or [],
    )


class _Fixtures(unittest.TestCase):
    def setUp(self):
        previous = _.current
        _.set_language("Português")
        self.addCleanup(_.set_language, previous)
        self.a = campaign("Ação Galáctica", drops=[reward("Insígnia de verão", claimed=True)], end=2)
        self.b = campaign("Overwatch 2", state=UPCOMING, drops=[reward("Caixa lunar")], end=3)
        self.c = campaign("Warframe", state=CLOSED, drops=[reward("Título")], end=1)
        self.d = campaign("Rust", drops=[reward("Kit", available=True),
                                       reward("Acesso", prerequisites=False)], end=4)
        self.config = NS(priority=["Rust"], exclude={"Warframe"})
        self.settings = NS(add_priority_game=Mock(side_effect=self._add),
                           remove_priority_game=Mock(side_effect=self._remove))
        self.manager = NS(
            _twitch=NS(settings=self.config, inventory=[self.a, self.b, self.c, self.d]),
            settings=self.settings, open_legacy_inventory=Mock(),
            _cache=NS(get=Mock(side_effect=AssertionError("network/cache download forbidden"))),
        )

    def _add(self, game):
        self.config.priority.append(game)
        return True

    def _remove(self, game):
        self.config.priority.remove(game)
        return True


class CampaignModelTests(_Fixtures):
    def test_statuses_and_priorities_are_existing_state(self):
        rows = _snapshot(self.manager)
        self.assertEqual([r.state for r in rows], [ACTIVE, UPCOMING, CLOSED, ACTIVE])
        self.assertEqual(rows[2].status, "expired")
        self.assertTrue(rows[2].excluded)
        self.assertEqual(rows[3].priority, 1)
        self.assertEqual(
            [r.state for row in rows for r in row.rewards],
            [CLAIMED, PENDING, LOCKED, AVAILABLE, LOCKED],
        )
        self.manager._cache.get.assert_not_called()

    def test_missing_and_nonfinite_metrics_not_replaced_with_zero(self):
        self.a.progress = float("nan")
        self.a.remaining_minutes = -1
        self.a.drops[0].progress = float("inf")
        row = _snapshot(self.manager)[0]
        self.assertIsNone(row.progress)
        self.assertIsNone(row.minutes)
        self.assertIsNone(row.rewards[0].progress)
        self.a.active = False
        self.a.eligible = None
        self.a.drops = [NS(name="Incerto", can_claim=None)]
        row = _snapshot(self.manager)[0]
        self.assertEqual(row.state, UNKNOWN)
        self.assertEqual(row.rewards[0].state, UNKNOWN)


class CampaignViewTests(_Fixtures):
    def setUp(self):
        super().setUp()
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.root.geometry("1080x720+8+8")
        self.style = ttk.Style(self.root)
        self.style.theme_use("clam")
        self.style.configure("Suite.TFrame", background="#13141f")
        self.style.configure("SuiteCard.TFrame", background="#1d1f2d")
        for role in ("SuiteTitle", "SuiteSub", "SuiteMuted", "SuiteCardTitle", "SuiteCardText"):
            self.style.configure(role + ".TLabel", foreground="#f5f5fa", background="#1d1f2d")
        self.frame = ttk.Frame(self.root, width=830, height=680)
        self.frame.pack(padx=(218, 15), pady=12, fill="both", expand=True)
        self.frame.pack_propagate(False)

    def layout(self, builder):
        view = builder(self.manager, self.frame)
        self.root.update_idletasks()
        self.root.update()
        self.assertTrue(view.frame.winfo_viewable())
        return view

    def texts(self, parent):
        labels = []
        for child in parent.winfo_children():
            if isinstance(child, ttk.Label):
                labels.append(child.cget("text"))
            labels.extend(self.texts(child))
        return labels

    def buttons(self, parent):
        found = []
        for child in parent.winfo_children():
            if isinstance(child, ttk.Button):
                found.append(child)
            found.extend(self.buttons(child))
        return found

    def test_campaign_search_filters_and_changes_in_existing_data(self):
        view = self.layout(CampaignsView)
        self.assertEqual(view._visible[0].game, "Rust")
        view._nav[ACTIVE].invoke()
        self.assertEqual({r.game for r in view._visible}, {"Ação Galáctica", "Rust"})
        view._raw_query.set("verao acao")
        self.root.update()
        self.assertEqual([r.game for r in view._visible], ["Ação Galáctica"])
        view._nav[CLOSED].invoke()
        self.assertEqual(view._visible, ())
        view._raw_query.set("")
        self.root.update()
        self.assertEqual([r.game for r in view._visible], ["Warframe"])
        view._nav[ALL].invoke()
        self.a.progress = .82
        view.refresh()
        self.assertIn("82%", self.texts(view.frame))
        self.manager._twitch.inventory.clear()
        view.refresh()
        self.assertIn("Inventário ainda indisponível", self.texts(view.frame))
        self.manager._cache.get.assert_not_called()

    def test_details_tabs_priority_and_return(self):
        view = self.layout(CampaignsView)
        opener = next(b for b in self.buttons(view._scroll.body) if b.cget("text") == "Detalhes")
        opener.invoke()
        self.assertEqual(view._detail_name.cget("text"), "Rust")
        self.assertIn("Kit", self.texts(view._scroll.body))
        view._detail_buttons["channels"].invoke()
        self.assertIn("Canal de exemplo", self.texts(view._scroll.body))
        view._detail_buttons["details"].invoke()
        self.assertIn("Encerramento", self.texts(view._scroll.body))
        priority = next(b for b in self.buttons(view._scroll.body) if b.cget("text") == "Remover prioridade")
        priority.invoke()
        self.settings.remove_priority_game.assert_called_once_with("Rust")
        self.assertIn("Priorizar jogo", [b.cget("text") for b in self.buttons(view._scroll.body)])
        view.focus_search()
        self.root.update()
        self.assertFalse(bool(view._detail_title.winfo_ismapped()))
        self.assertTrue(bool(view._tools_frame.winfo_ismapped()))
        self.manager._cache.get.assert_not_called()

    def test_rewards_grid_list_and_status_filters(self):
        view = self.layout(RewardsView)
        self.assertEqual(view._mode, "grid")
        self.assertEqual(len(view._visible), 5)
        view._nav[AVAILABLE].invoke()
        self.assertEqual([r.name for r in view._visible], ["Kit"])
        view._mode_btn.invoke()
        self.assertEqual(view._mode, "list")
        self.assertIn("Disponível", self.texts(view._scroll.body))
        view._nav[CLAIMED].invoke()
        view._raw_query.set("galactica insignia")
        self.root.update()
        self.assertEqual([r.name for r in view._visible], ["Insígnia de verão"])
        legacy = next(b for b in self.buttons(view.frame) if b.cget("text") == "Ferramentas do inventário")
        legacy.invoke()
        self.manager.open_legacy_inventory.assert_called_once_with()
        self.manager._cache.get.assert_not_called()

    def test_page_bounds_and_timer_stop_offscreen(self):
        self.manager._twitch.inventory[:] = [campaign(f"Jogo {x:02}") for x in range(75)]
        view = self.layout(CampaignsView)
        self.assertLess(len(view._visible), 25)
        view._next.invoke()
        self.assertEqual(view._page, 1)
        self.frame.pack_forget()
        self.root.update()
        self.assertIsNone(view._timer)

    def test_has_sidebar_width_and_no_item_crosses_viewport(self):
        view = self.layout(CampaignsView)
        for width in (1080, 1320):
            self.root.geometry(f"{width}x720")
            self.root.update()
            right = view.frame.winfo_rootx() + view.frame.winfo_width()
            for b in self.buttons(view.frame):
                if b.winfo_viewable():
                    self.assertLessEqual(b.winfo_rootx() + b.winfo_width(), right)

    def test_uses_existing_photo_from_gui_without_get_request(self):
        photo = tk.PhotoImage(master=self.root, width=100, height=90)
        photo.put("#8866ff", to=(0, 0, 100, 90))
        self.manager.inventory_art = lambda _c, _d=None: photo
        view = self.layout(CampaignsView)
        row = view._visible[0]
        converted = view.art.get(row.art, (35, 39), row.native_art)
        self.assertIsNotNone(converted)
        self.assertLessEqual(converted.width(), 35)
        self.assertLessEqual(converted.height(), 39)
        self.manager._cache.get.assert_not_called()

    def test_uses_existing_cache_decoded_art_without_get(self):
        raster = Image.new("RGB", (108, 144), "#7755cc")
        self.manager._cache._hashes = {self.a.image_url: {"hash": "game"}}
        self.manager._cache._images = {"game": raster}
        view = self.layout(CampaignsView)
        photo = view.art.get(self.a.image_url, (35, 39))
        self.assertIsNotNone(photo)
        self.assertLessEqual(photo.height(), 39)
        self.manager._cache.get.assert_not_called()
