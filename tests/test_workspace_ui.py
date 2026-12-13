import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock

from constants import State, PriorityMode
from gui import GUIManager
from twitch import Twitch
import test_close_behavior


class SessionActionsTests(IsolatedAsyncioTestCase):
    async def test_manual_claim_is_single_flight_and_skips_unavailable_rewards(self):
        available = SimpleNamespace(can_claim=True, claim=AsyncMock(return_value=True))
        other = SimpleNamespace(can_claim=False, claim=AsyncMock())
        gui = SimpleNamespace(
            _manual_claim_task=None,
            session_bar=Mock(),
            _twitch=SimpleNamespace(
                inventory=[SimpleNamespace(drops=[available, other])]
            ),
        )
        GUIManager.claim_ready_rewards(gui)
        first = gui._manual_claim_task
        GUIManager.claim_ready_rewards(gui)
        self.assertIs(first, gui._manual_claim_task)
        await first
        available.claim.assert_awaited_once()
        other.claim.assert_not_awaited()
        self.assertIn("1/1", gui.session_bar.notify.call_args.args[0])

    async def test_pause_interrupts_current_observer_and_resume_restarts_once(self):
        gate = asyncio.Event()
        t = SimpleNamespace(
            _state=State.IDLE,
            _auth_state=SimpleNamespace(_logged_in=gate),
            stop_watching=Mock(),
            change_state=Mock(),
            observer_paused=False,
        )
        t._watch_loop = lambda: asyncio.sleep(30)
        task = t._watching_task = asyncio.create_task(t._watch_loop())
        Twitch.pause_observer(t)
        await asyncio.gather(task, return_exceptions=True)
        self.assertTrue(task.cancelled())
        self.assertTrue(t.observer_paused)
        Twitch.watch(t, object())
        Twitch.start_observer(t)
        self.assertIsNone(t._watching_task)
        gate.set()
        Twitch.start_observer(t)
        resumed = t._watching_task
        Twitch.start_observer(t)
        self.assertIs(resumed, t._watching_task)
        self.assertFalse(t.observer_paused)
        t.change_state.assert_called_with(State.INVENTORY_FETCH)
        resumed.cancel()
        await asyncio.gather(resumed, return_exceptions=True)


class WorkspaceUITests(TestCase):
    def setUp(self):
        fixture = test_close_behavior.CloseBehaviorUITest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.gui = fixture.gui

    def test_navigation_directory_search_and_account(self):
        g = self.gui
        c = SimpleNamespace(
            id="123",
            name="Winter",
            game=SimpleNamespace(name="Starfall"),
            active=True,
            total_drops=3,
            progress=0.5,
            remaining_minutes=22,
            expired=False,
            finished=False,
            upcoming=False,
            eligible=True,
            remaining_drops=2,
            claimed_drops=1,
        )
        g._twitch.inventory = [c]
        g.tabs.select_tab(6)
        directory = g.campaign_directory
        self.assertIn("50%", directory.table.item("123", "values"))
        directory.query.set("missing")
        self.assertFalse(directory.table.get_children())
        directory.query.set("FALL")
        self.assertEqual(directory.table.get_children(), ("123",))
        second = SimpleNamespace(**{**vars(c), "id": "456"})
        g._twitch.inventory = [second, c]
        directory.refresh()
        directory.table.selection_set("123")
        g._twitch.inventory.reverse()
        directory.refresh()
        self.assertEqual(directory.table.get_children(), ("123", "456"))
        self.assertEqual(directory.table.selection(), ("123",))
        g.session_bar.profile_button.invoke()
        self.assertEqual(g.session_bar.title.cget("text"), "Conta")
        g.tabs._nav_buttons[2].invoke()
        self.assertEqual(g.session_bar.title.cget("text"), "Configurações")

    def test_sidebar_diagnostics_and_selected_reward_progress(self):
        g = self.gui
        g.tabs.diagnostics_nav.invoke()
        g._root.update()
        self.assertTrue(g._diagnostics_window.winfo_viewable())
        g._diagnostics_window.destroy()
        campaign = SimpleNamespace(
            game=SimpleNamespace(name="Game"), name="Campaign", active=True,
            total_drops=2, finished=False, progress=.25, remaining_minutes=90,
            eligible=True, remaining_drops=2, claimed_drops=0,
        )
        g._twitch.inventory = [campaign]
        g._twitch.settings.priority_mode = PriorityMode.PRIORITY_ONLY
        g._twitch.settings.priority = []
        g.overview.refresh()
        self.assertIsNone(g.overview._featured)
        g._twitch.inventory = [
            SimpleNamespace(**{**vars(campaign), "game": SimpleNamespace(name=str(i)), "progress": 0})
            for i in range(3)
        ] + [campaign]
        g._twitch.settings.priority = ["Game"]
        g.overview.refresh()
        self.assertIs(g.overview._featured, campaign)
        drop = SimpleNamespace(campaign=campaign, progress=.5, remaining_minutes=30,
                               real_current_minutes=30, required_minutes=60,
                               rewards_text=lambda: "Reward")
        g.progress._drop = drop
        for progress, expected in [(.5, "50%"), (.52, "52%")]:
            drop.progress = progress
            g.overview.refresh()
            labels = [g.overview.itemcget(i, "text") for i in g.overview.find_all()
                      if g.overview.type(i) == "text"]
            self.assertIn(expected, labels)
            self.assertIn("25%", labels)
            self.assertIs(g._twitch.inventory[-1], campaign)
            self.assertIn("Reward", labels)

    def test_dashboard_keeps_one_button_command_across_redraws(self):
        view = self.gui.overview
        view.refresh()
        original = {key: button.cget("command") for key, button in view._buttons.items()}
        self.assertIn("observer", original)
        self.gui.status.update("Changed")
        view.refresh()
        for key, command in original.items():
            self.assertEqual(view._buttons[key].cget("command"), command)
        view._buttons["account"].invoke()
        self.assertEqual(self.gui.settings._active_section, "account")

    def test_real_notification_feed_and_empty_claim_feedback(self):
        g = self.gui
        g.tray.notify("Teste de notificação")
        self.assertEqual(g.session_bar.unread, 1)
        g.session_bar.bell.invoke()
        self.assertIn("Teste de notificação", g.session_bar.feed.get("1.0", "end"))
        self.assertEqual(g.session_bar.unread, 0)
        g.claim_ready_rewards()
        self.assertIn("Nenhuma recompensa", g.session_bar.feed.get("1.0", "end"))

    def test_shared_header_and_footer_fit_each_page_in_both_themes(self):
        gui = self.gui
        gui._root.minsize(1080, 720)
        gui._root.geometry("1080x720")
        for dark in (False, True):
            gui._twitch.settings.dark_mode = dark
            gui.apply_theme(dark)
            for index in range(7):
                gui.tabs.select_tab(index)
                gui._root.update()
                for widget in (
                    gui.session_bar.title,
                    gui.session_bar.profile_button,
                    gui.session_bar.usage,
                ):
                    self.assertTrue(widget.winfo_viewable())
                    self.assertLessEqual(
                        widget.winfo_rootx() + widget.winfo_width(),
                        gui._root.winfo_rootx() + gui._root.winfo_width(),
                    )
                self.assertGreater(gui.tabs._pages[index].winfo_height(), 250)
