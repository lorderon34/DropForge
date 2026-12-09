import asyncio
import sys
import tempfile
import unittest
from copy import deepcopy
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tkinter import ttk

from game_profiles import GameProfilesStore
from gui import GUIManager, SettingsPanel
from settings import Settings, default_settings
from translate import _

if sys.platform == "win32":
    import win32con
    import win32gui
    from pystray._util import win32 as tray_win32


class CloseBehaviorSettingsTest(unittest.TestCase):
    def test_old_settings_default_to_ask_and_the_choice_survives_reload(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "settings.json")
            path.write_text('{"dark_mode": true}', encoding="utf-8")
            with patch("settings.SETTINGS_PATH", path):
                settings = Settings(SimpleNamespace())
                self.assertEqual(settings.close_behavior, "ask")
                settings.close_behavior = "tray"
                settings.save()
                self.assertEqual(Settings(SimpleNamespace()).close_behavior, "tray")


class CloseBehaviorUITest(unittest.TestCase):
    def setUp(self):
        previous_language = _.current
        _.set_language("Portugu\u00eas")
        self.addCleanup(_.set_language, previous_language)
        self.data = SimpleNamespace(
            **deepcopy(default_settings), tray=False, alter=Mock(), save=Mock(),
        )
        self.twitch = SimpleNamespace(
            settings=self.data, inventory=[], change_state=Mock(), close=Mock(),
        )
        self.twitch.state_change = lambda state: partial(self.twitch.change_state, state)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        profile_store = GameProfilesStore(Path(self.temp.name, "game-profiles.json"))
        source = Path(__file__).resolve().parents[1]
        with (
            patch("gui.resource_path", side_effect=lambda path: source / path),
            patch("gui.ImageCache"),
            patch("gui.GameProfilesStore", return_value=profile_store),
            patch("gui.ClaimHistoryStore"),
            patch.object(SettingsPanel, "_query_autostart", return_value=False),
        ):
            self.gui = GUIManager(self.twitch)
        self.addCleanup(self.gui.close_window)
        self.root = self.gui._root
        self.root.update()

    def _send_close(self):
        if sys.platform == "win32":
            # Send the same Windows command as clicking X, only to this isolated test window.
            win32gui.SendMessage(self.gui._handle, win32con.WM_SYSCOMMAND, win32con.SC_CLOSE, 0)
        else:
            self.root.tk.call(self.root.protocol("WM_DELETE_WINDOW"))
        self.root.update()

    def _find(self, parent, cls, label):
        for child in parent.winfo_children():
            if isinstance(child, cls) and child.cget("text") == label:
                return child
            found = self._find(child, cls, label)
            if found is not None:
                return found
        return None

    def _click(self, dialog, key, cls=ttk.Button):
        widget = self._find(dialog, cls, _("gui", "close_window", key))
        self.assertIsNotNone(widget, key)
        widget.invoke()
        self.root.update()

    def test_native_close_shows_a_single_modal_and_cancel_does_not_save(self):
        self._send_close()
        dialog = self.gui._close_dialog
        self.assertIsNotNone(dialog)
        self.assertTrue(dialog.winfo_viewable())
        self.assertIs(self.root.grab_current(), dialog)
        self._send_close()
        self.assertIs(self.gui._close_dialog, dialog)
        self._click(dialog, "remember", ttk.Checkbutton)
        self._click(dialog, "cancel")
        self.assertIsNone(self.gui._close_dialog)
        self.assertIsNone(self.root.grab_current())
        self.assertEqual(self.data.close_behavior, "ask")
        self.data.save.assert_not_called()
        self.twitch.close.assert_not_called()

    def test_remembered_tray_choice_updates_preferences_and_next_close_bypasses_prompt(self):
        self._send_close()
        dialog = self.gui._close_dialog
        self._click(dialog, "remember", ttk.Checkbutton)
        with patch.object(self.gui, "_minimize_for_close") as minimize:
            self._click(dialog, "minimize" if sys.platform == "darwin" else "tray")
            self.assertEqual(self.data.close_behavior, "tray")
            self.assertEqual(self.gui.settings._close_choice.get(), self.gui._minimize_label())
            self.data.save.assert_called_once_with()
            self._send_close()
            self.assertIsNone(self.gui._close_dialog)
            self.assertEqual(minimize.call_count, 2)
        self.twitch.close.assert_not_called()

    def test_tray_minimize_hides_and_restore_recovers_the_test_window(self):
        if sys.platform == "darwin":
            self.skipTest("macOS uses the Dock fallback")
        fake_icon = Mock()
        self.gui.tray.icon = fake_icon
        self._send_close()
        self._click(self.gui._close_dialog, "tray")
        self.assertEqual(self.root.state(), "withdrawn")
        self.assertTrue(fake_icon.visible)
        self.twitch.close.assert_not_called()
        self.gui.tray.restore()
        self.root.update()
        self.assertEqual(self.root.state(), "normal")
        self.assertFalse(fake_icon.visible)
        self.assertEqual(self.data.close_behavior, "ask")

    @unittest.skipUnless(sys.platform == "win32", "Windows notification area")
    def test_real_tray_appears_and_native_icon_click_restores_window(self):
        if not win32gui.FindWindow("Shell_TrayWnd", None):
            self.skipTest("Windows Explorer notification area is not running")
        async def wait_for(predicate):
            for _ in range(150):
                self.root.update()
                if predicate():
                    return
                await asyncio.sleep(.02)
            self.fail("Windows tray did not reach expected state")

        async def run():
            try:
                self._send_close()
                self._click(self.gui._close_dialog, "remember", ttk.Checkbutton)
                self._click(self.gui._close_dialog, "tray")
                await wait_for(lambda: self.root.state() == "withdrawn")
                icon = self.gui.tray.icon
                self.assertTrue(icon.visible)
                for index in range(2):
                    self.gui.grab_attention(sound=False, preserve_tray=True)
                    self.assertEqual(self.root.state(), "withdrawn")
                    win32gui.PostMessage(icon._hwnd, tray_win32.WM_NOTIFY, 0, win32con.WM_LBUTTONUP)
                    await wait_for(lambda: self.root.state() == "normal" and not icon.visible)
                    if index == 0:
                        self._send_close()
                        self.assertIsNone(self.gui._close_dialog)
                        await wait_for(lambda: self.root.state() == "withdrawn")
            finally:
                self.gui.tray.stop()

        asyncio.run(run())

    @unittest.skipUnless(sys.platform == "win32", "Windows notification area")
    def test_if_windows_rejects_the_icon_the_window_stays_on_the_taskbar(self):
        if not win32gui.FindWindow("Shell_TrayWnd", None):
            self.skipTest("Windows Explorer notification area is not running")
        async def run():
            try:
                self.data.close_behavior = "tray"
                real_notify = tray_win32.Shell_NotifyIcon

                def reject_add(code, data):
                    return False if code == tray_win32.NIM_ADD else real_notify(code, data)

                with patch.object(tray_win32, "Shell_NotifyIcon", side_effect=reject_add):
                    self._send_close()
                    for _ in range(150):
                        self.root.update()
                        self.assertNotEqual(self.root.state(), "withdrawn")
                        if self.root.state() == "iconic":
                            break
                        await asyncio.sleep(.02)
                    self.assertEqual(self.root.state(), "iconic")
                    self.assertFalse(self.gui.tray.icon.visible)
                self.gui.tray.restore()
                self.root.update()
                self._send_close()
                self.assertEqual(self.root.state(), "withdrawn")
            finally:
                self.gui.tray.stop()

        asyncio.run(run())

    def test_preferences_can_switch_between_all_three_choices(self):
        panel = self.gui.settings
        self.gui.tabs.select_tab(2)
        panel._show_section("preferences")
        self.root.update()
        combo = panel._close_choice_combo
        self.assertTrue(combo.winfo_viewable())
        self.assertEqual(str(combo.cget("state")), "readonly")
        for dark in (True, False):
            self.gui.apply_theme(dark)
            self.root.update()
            self.assertGreater(combo.winfo_width(), 200)
        for index, choice in ((1, "tray"), (2, "quit"), (0, "ask"), (2, "quit")):
            combo.current(index)
            combo.event_generate("<<ComboboxSelected>>")
            self.root.update()
            self.assertEqual(self.data.close_behavior, choice)
        self._send_close()
        self.assertTrue(self.gui.close_requested)
        self.twitch.close.assert_called_once_with()
        self.assertIsNone(self.gui._close_dialog)

    def test_quit_with_remember_saves_and_closes_only_the_test_window(self):
        self._send_close()
        dialog = self.gui._close_dialog
        self._click(dialog, "remember", ttk.Checkbutton)
        self._click(dialog, "quit")
        self.assertEqual(self.data.close_behavior, "quit")
        self.data.save.assert_called_once_with()
        self.twitch.close.assert_called_once_with()
        self.assertTrue(self.gui.close_requested)
        self.assertIsNone(self.gui._close_dialog)

    def test_tray_explicit_quit_bypasses_the_dialog_and_the_saved_tray_preference(self):
        self.data.close_behavior = "tray"
        self.gui.tray.quit()
        self.assertTrue(self.gui.close_requested)
        self.twitch.close.assert_called_once_with()
        self.assertIsNone(self.gui._close_dialog)

    def test_macos_minimizes_to_the_dock_without_withdrawing_the_window(self):
        with (
            patch("gui.sys.platform", "darwin"),
            patch.object(self.root, "iconify") as iconify,
            patch.object(self.gui.tray, "minimize") as tray_minimize,
        ):
            self.gui.request_window_close()
            self.root.update()
            dialog = self.gui._close_dialog
            self._click(dialog, "minimize")
            iconify.assert_called_once_with()
            tray_minimize.assert_not_called()
        self.twitch.close.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Windows session messages")
    def test_windows_shutdown_never_prompts_or_vetoes_the_shutdown(self):
        events = self.gui._message_map
        self.assertEqual(events[win32con.WM_QUERYENDSESSION](0, 0), 1)
        self.assertEqual(events[win32con.WM_ENDSESSION](0, 0), 0)
        self.assertFalse(self.gui.close_requested)
        self.assertEqual(events[win32con.WM_ENDSESSION](1, 0), 0)
        self.assertTrue(self.gui.close_requested)
        self.twitch.close.assert_called_once_with()
        self.assertIsNone(self.gui._close_dialog)


if __name__ == "__main__":
    unittest.main()
