import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_close_behavior
from settings import Settings


class PreferredStreamerSettingsTest(unittest.TestCase):
    def test_migrates_a_single_preference_and_explicit_empty_list_stays_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "settings.json")
            path.write_text('{"preferred_streamer": "@Original"}', encoding="utf-8")
            with patch("settings.SETTINGS_PATH", path):
                settings = Settings(SimpleNamespace())
                self.assertEqual(settings.preferred_streamers, ["original"])
                settings.preferred_streamers = ["second", "original"]
                settings.save()
                self.assertEqual(Settings(SimpleNamespace()).preferred_streamers, ["second", "original"])
                settings.preferred_streamers = []
                settings.save()
                self.assertEqual(Settings(SimpleNamespace()).preferred_streamers, [])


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

    def test_add_reorder_and_remove(self):
        self.gui.tabs.select_tab(2)
        self.panel._show_section("games")
        self.root.update()
        self.assertTrue(self.panel._preferred_entry.winfo_viewable())
        for value in ("@Some_Streamer", "https://www.twitch.tv/second"):
            self.panel._preferred_input.set(value)
            self.panel._preferred_save.invoke()
        self.assertEqual(self.data.preferred_streamers, ["some_streamer", "second"])
        self.assertIn("@some_streamer +1", self.gui.channels._favorite_label.cget("text"))
        self.assertFalse(self.panel.add_preferred_streamer("SECOND"))
        self.assertEqual(self.twitch.refresh_preferred_streamer.call_count, 2)
        self.panel._preferred_manage.invoke()
        self.root.update()
        box = self.panel._preferred_list
        self.assertEqual(box.get(0, "end"), ("1. @some_streamer", "2. @second"))
        box.selection_set(1)
        self.panel._edit_preferred_order(-1)
        self.assertEqual(self.data.preferred_streamers, ["second", "some_streamer"])
        self.assertEqual(self.data.preferred_streamer, "second")
        self.panel._edit_preferred_order(None)
        self.assertEqual(self.data.preferred_streamers, ["some_streamer"])
        self.panel._edit_preferred_order(None)
        self.assertEqual(self.data.preferred_streamers, [])
        self.assertEqual(self.gui.channels._favorite_label.winfo_manager(), "")

    def test_invalid_input_disk_errors_and_limit_do_not_change_list(self):
        self.data.preferred_streamers = ["kept"]
        self.assertFalse(self.panel.add_preferred_streamer("bad login?"))
        self.data.save.assert_not_called()
        self.data.save.side_effect = OSError("Disk error")
        self.assertFalse(self.panel.add_preferred_streamer("other_streamer"))
        self.assertEqual(self.data.preferred_streamers, ["kept"])
        self.data.preferred_streamers = [f"favorite_{i}" for i in range(10)]
        self.assertFalse(self.panel.add_preferred_streamer("too_many"))
        self.assertEqual(len(self.data.preferred_streamers), 10)
        self.twitch.refresh_preferred_streamer.assert_not_called()

    def test_add_selected_channel_without_triggering_manual_switch(self):
        channels = self.gui.channels
        self.assertTrue(self.panel.add_preferred_streamer("existing"))
        channels._table.insert("", "end", iid="123")
        channels._channel_map["123"] = SimpleNamespace(login="streamer_123")
        channels._table.selection_set("123")
        self.root.update()
        channels._favorite_button.invoke()
        self.assertEqual(self.data.preferred_streamers, ["existing", "streamer_123"])
        self.twitch.request_channel_switch.assert_not_called()
        channels._buttons["switch"].invoke()
        self.twitch.request_channel_switch.assert_called_once_with()
