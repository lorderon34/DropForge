import unittest

import test_settings_ui
from dropforge_settings_views import enhance_settings


class SettingsPresentationTests(unittest.TestCase):
    """Use the real GUI and mock its original storage/network boundaries."""

    def setUp(self):
        self.fixture = test_settings_ui.SettingsUITest()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.root = self.fixture.root
        self.panel = self.fixture.panel
        self.gui = self.fixture.gui
        host = self.panel._sections["account"].master.master
        self.gui.tabs.select_tab(self.gui.tabs._pages.index(host))
        self.view = enhance_settings(self.panel)
        self.root.update()

    def _preferences(self, name):
        self.panel._show_section("preferences")
        self.view.preference_buttons[name].invoke()
        self.root.update()

    def test_original_pages_share_the_header_and_keep_original_input(self):
        self.assertIs(enhance_settings(self.panel), self.view)
        expected = {
            "games": ("Jogos", self.panel._game_search),
            "account": ("Conta", self.gui.login._settings_button),
            "preferences": ("Configurações", self.panel._close_choice_combo),
        }
        for key, (title, control) in expected.items():
            with self.subTest(key=key):
                self.panel._section_buttons[key].invoke()
                self.root.update()
                self.assertEqual(self.view.title.cget("text"), title)
                self.assertTrue(control.winfo_viewable())
                self.assertGreater(control.winfo_width(), 12)

    def test_preferences_map_only_their_real_controls_and_keep_general_expansion(self):
        self._preferences("general")
        self.panel._advanced_button.invoke()
        self.root.update()
        self.assertTrue(self.panel._advanced_options.winfo_viewable())
        self.assertTrue(self.panel._proxy.winfo_viewable())
        self._preferences("drops")
        self.assertTrue(all(button.winfo_viewable() for button in self.view._drop_checks))
        self.assertFalse(self.panel._proxy.winfo_viewable())
        self.assertFalse(self.panel._close_choice_combo.winfo_viewable())
        self._preferences("notifications")
        self.assertTrue(self.view._notice.winfo_viewable())
        self.assertFalse(any(button.winfo_viewable() for button in self.view._drop_checks))
        self._preferences("advanced")
        self.assertTrue(self.panel._proxy.winfo_viewable())
        self.assertTrue(self.panel._update_card.winfo_viewable())
        self.assertFalse(any(button.winfo_viewable() for button in self.view._drop_checks))
        self._preferences("general")
        self.assertTrue(self.panel._advanced_options.winfo_viewable())
        self.assertTrue(self.panel._close_choice_combo.winfo_viewable())

    def test_switch_reuses_real_setting_and_label_in_dark_and_light_themes(self):
        self._preferences("notifications")
        notice = self.view._notice
        for dark in (True, False, True):
            with self.subTest(dark=dark):
                self.gui.apply_theme(dark)
                self.view.apply_theme(dark)
                self.root.update()
                self.assertTrue(notice.winfo_viewable())
                self.assertTrue(any("label" in notice.identify(x, notice.winfo_height() // 2).lower()
                                    for x in range(notice.winfo_width())))
                old = self.fixture.data.tray_notifications
                notice.invoke()
                self.assertEqual(notice.instate(("selected",)), not old)
                self.assertIs(self.fixture.data.tray_notifications, not old)
                self.assertFalse(self.panel._proxy.winfo_viewable())

    def test_unavailable_controls_are_explicit_and_do_not_change_preferences(self):
        old = {key: variable.get() for key, variable in self.panel._vars.items()}
        for name in ("observer", "performance"):
            self._preferences(name)
            self.assertTrue(self.view._hint.winfo_viewable())
            self.assertIn("não", self.view._hint_copy.cget("text").lower())
        self.assertEqual(old, {key: variable.get() for key, variable in self.panel._vars.items()})

    def test_dragging_reuses_underlying_priority_move_and_persists_in_order(self):
        self.panel._show_section("games")
        self.root.update()
        for name in ("Overwatch", "Warframe", "Rust"):
            self.panel.add_priority_game(name)
        self.fixture.data.alter.reset_mock()
        box = self.panel._priority_list
        self.root.update()
        first = box.bbox(0)
        last = box.bbox(2)
        self.assertIsNotNone(first)
        self.assertIsNotNone(last)
        start = first[1] + first[3] // 2
        end = last[1] + last[3] // 2
        x = first[0] + 5
        box.event_generate("<ButtonPress-1>", x=x, y=start)
        box.event_generate("<B1-Motion>", x=x, y=end)
        box.event_generate("<ButtonRelease-1>", x=x, y=end)
        self.root.update()
        self.assertEqual(list(box.get(0, "end")), ["Warframe", "Rust", "Overwatch"])
        self.assertEqual(self.fixture.data.priority, ["Warframe", "Rust", "Overwatch"])
        self.fixture.data.alter.assert_called_once()
