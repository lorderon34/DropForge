from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from constants import PriorityMode, State
from dropforge_utility_views import AgendaView, DiagnosticsView, HelpView
from translate import _


def campaign(now, game, start_hours, end_hours, *, eligible=True, upcoming=False):
    return SimpleNamespace(
        id=game, name=f"Campaign {game}", game=SimpleNamespace(name=game),
        starts_at=now + timedelta(hours=start_hours), ends_at=now + timedelta(hours=end_hours),
        expired=False, finished=False, upcoming=upcoming, eligible=eligible, drops=(),
        has_badge_or_emote=False, can_earn_within=lambda _when: True,
    )


class UtilityViewsTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.geometry("1080x720")
        self.addCleanup(self.root.destroy)
        owner = SimpleNamespace(_root=self.root)
        try:
            from dropforge_design import configure_suite
        except ImportError:
            pass
        else:
            configure_suite(ttk.Style(self.root), True, owner)
        self.parent = ttk.Frame(self.root, style="Suite.TFrame")
        self.parent.pack(fill="both", expand=True)
        self.now = datetime.now(timezone.utc)
        self.local_campaign = campaign(self.now, "Warframe", -3, 3)
        self.next_campaign = campaign(self.now, "Overwatch 2", 72, 96, upcoming=True)
        self.open = Mock()
        self.legacy = Mock()
        self.details = Mock()
        self.manager = SimpleNamespace(
            login=SimpleNamespace(_account_connected=False),
            _twitch=SimpleNamespace(
                inventory=(self.next_campaign, self.local_campaign),
                settings=SimpleNamespace(priority_mode=PriorityMode.PRIORITY_ONLY,
                                         priority=("Warframe",), exclude=()),
                _state=State.IDLE,
            ),
            inv=SimpleNamespace(_open_agenda=Mock(), _reveal_agenda_campaign=Mock()),
            open_campaign_details=self.open, open_legacy_inventory=self.legacy,
            open_legacy_help=self.legacy, show_diagnostics=self.details,
        )

    def test_agenda_orders_and_filters_events_and_navigates(self):
        view = AgendaView(self.manager, self.parent)
        self.root.update_idletasks()
        rows = tuple(view._events.values())
        self.assertEqual([(x.campaign.game.name, x.kind) for x in rows], [
            ("Warframe", "ends"), ("Overwatch 2", "starts"), ("Overwatch 2", "ends"),
        ])
        self.assertIn("Warframe", view.next_title.cget("text"))
        view.period.current(0)
        view.refresh()
        self.assertEqual(len(view._events), 1)
        view.kind.current(1)  # starts only; the Warframe start already passed
        view.refresh()
        self.assertFalse(view._events)
        self.assertTrue(view.export.instate(("disabled",)))
        view.period.current(1)
        view.refresh()
        self.assertEqual(len(view._events), 1)
        view.table.selection_set(view.table.get_children()[0])
        view.table.event_generate("<<TreeviewSelect>>")
        view.view.invoke()
        self.open.assert_called_once_with(self.next_campaign)
        view.classic.invoke()
        self.manager.inv._open_agenda.assert_called_once()

    def test_agenda_offers_existing_decoded_cover_and_exports_filtered_ics(self):
        self.local_campaign.image_url = "offline:cover"
        self.manager._cache = SimpleNamespace(
            _hashes={"offline:cover": {"hash": "cover"}},
            _images={"cover": Image.new("RGB", (100, 144), "#783afb")},
            get=Mock(side_effect=AssertionError("New fetch attempted")),
        )
        view = AgendaView(self.manager, self.parent)
        self.assertIsNotNone(view._photo)
        view.period.current(0)
        with TemporaryDirectory() as directory:
            target = Path(directory) / "short.ics"
            with patch("dropforge_utility_views.filedialog.asksaveasfilename", return_value=str(target)):
                view.export_calendar()
            exported = target.read_bytes()
            self.assertEqual(exported.count(b"BEGIN:VEVENT"), 1)
            self.assertIn(b"Warframe", exported)
            self.assertNotIn(b"Overwatch", exported)
        self.manager._cache.get.assert_not_called()

    def test_diagnostics_reads_only_local_observations_and_refreshes(self):
        view = DiagnosticsView(self.manager, self.parent)
        self.assertIn("Tk", view.status["interface"].cget("text"))
        self.assertIn(view.status["permissions"].cget("text"), ("Not checked here", "Não verificadas aqui"))
        self.assertIn(view.status["network"].cget("text"), ("No external test", "Sem teste externo"))
        self.assertIn("2", view.summary.cget("text"))
        self.assertEqual(len(view.reasons.get_children()), 2)
        self.manager.login._account_connected = True
        self.manager._twitch._state = State.GAMES_UPDATE
        self.manager.websockets = SimpleNamespace(_items={
            0: {"status": _("gui", "websocket", "connected")}, 1: None, 2: "invalid",
        })
        before = view.status["engine"].cget("text")
        view.run.invoke()
        self.assertNotEqual(view.status["engine"].cget("text"), before)
        self.assertIn("1", view.status["transport"].cget("text"))
        self.assertIn(view.status["session"].cget("text"), ("Authentication recorded", "Autenticação registrada"))
        self.assertTrue(view.checked.cget("text"))
        view.details.invoke()
        self.details.assert_called_once()

    def test_help_accordion_buttons_and_existing_docs(self):
        view = HelpView(self.manager, self.parent)
        self.root.update_idletasks()
        self.assertEqual(view.entries["start"].winfo_manager(), "")
        view.toggles["start"].invoke()
        self.assertEqual(view.entries["start"].winfo_manager(), "grid")
        view.toggles["faq"].invoke()
        self.assertEqual(view.entries["start"].winfo_manager(), "")
        self.assertEqual(view.entries["faq"].winfo_manager(), "grid")
        view.toggles["faq"].invoke()
        self.assertEqual(view.entries["faq"].winfo_manager(), "")
        view.toggles["docs"].invoke()
        self.legacy.assert_called_once()

    def test_new_pages_have_portuguese_copy(self):
        previous = _.current
        _.set_language("Português")
        try:
            view = DiagnosticsView(self.manager, self.parent)
            self.assertEqual(view.run.cget("text"), "Executar análise")
            self.assertEqual(view.status["engine"].cget("text"), "Aguardando")
        finally:
            _.set_language(previous)


if __name__ == "__main__":
    unittest.main()
