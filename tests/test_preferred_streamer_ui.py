import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_close_behavior
from settings import Settings


class PreferredStreamerSettingsTest(unittest.TestCase):
    def test_older_config_defaults_to_automatic_and_saved_login_survives_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "settings.json")
            path.write_text('{"dark_mode": true}', encoding="utf-8")
            with patch("settings.SETTINGS_PATH", path):
                settings = Settings(SimpleNamespace())
                self.assertEqual(settings.preferred_streamer, "")
                settings.preferred_streamer = "some_streamer"
                settings.save()
                self.assertEqual(Settings(SimpleNamespace()).preferred_streamer, "some_streamer")


class PreferredStreamerUITest(unittest.TestCase):
    def setUp(self):
        fixture = test_close_behavior.CloseBehaviorUITest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.gui, self.root, self.twitch = fixture.gui, fixture.root, fixture.twitch
        self.twitch.refresh_preferred_streamer = Mock()
        self.twitch.request_channel_switch = Mock()
        self.data = fixture.data
        self.panel = self.gui.settings

    def test_save_and_clear_the_preference_from_the_games_tab(self):
        self.gui.tabs.select_tab(2)
        self.panel._show_section("games")
        self.root.update()
        self.assertTrue(self.panel._preferred_entry.winfo_viewable())
        self.panel._preferred_input.set("@Some_Streamer")
        self.panel._preferred_save.invoke()
        self.root.update()
        self.assertEqual(self.data.preferred_streamer, "some_streamer")
        self.assertEqual(self.panel._preferred_input.get(), "some_streamer")
        self.assertIn("@some_streamer", self.gui.channels._favorite_label.cget("text"))
        self.data.save.assert_called_once_with()
        self.twitch.refresh_preferred_streamer.assert_called_once_with()
        self.panel._preferred_clear.invoke()
        self.assertEqual(self.data.preferred_streamer, "")
        self.assertEqual(self.gui.channels._favorite_label.winfo_manager(), "")
        self.assertEqual(self.twitch.refresh_preferred_streamer.call_count, 2)

    def test_invalid_input_and_disk_errors_do_not_change_the_preference(self):
        self.data.preferred_streamer = "kept"
        self.assertFalse(self.panel.set_preferred_streamer("bad login?"))
        self.data.save.assert_not_called()
        self.data.save.side_effect = OSError("Disk error")
        self.assertFalse(self.panel.set_preferred_streamer("other_streamer"))
        self.assertEqual(self.data.preferred_streamer, "kept")
        self.twitch.refresh_preferred_streamer.assert_not_called()

    def test_prefer_selected_channel_without_triggering_manual_switch(self):
        channels = self.gui.channels
        channels._table.insert("", "end", iid="123")
        channels._channel_map["123"] = SimpleNamespace(login="streamer_123")
        channels._table.selection_set("123")
        self.root.update()
        channels._favorite_button.invoke()
        self.assertEqual(self.data.preferred_streamer, "streamer_123")
        self.twitch.request_channel_switch.assert_not_called()
        channels._buttons["switch"].invoke()
        self.twitch.request_channel_switch.assert_called_once_with()
