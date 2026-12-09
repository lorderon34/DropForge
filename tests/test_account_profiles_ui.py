import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_close_behavior


class TwitchProfilesUITest(unittest.TestCase):
    def setUp(self):
        self.primary = SimpleNamespace(profile_id="default", label="Primary account")
        self.other = SimpleNamespace(profile_id="test-profile", label="Outra conta")
        self.store = SimpleNamespace(active=self.primary, profiles=(self.primary,), pending=None)

        def add(label, *, preferences):
            self.store.profiles = (self.primary, self.other)
            return self.other

        self.store.add = Mock(side_effect=add)

        def request_switch(profile_id):
            self.store.pending = self.other
            return True

        self.store.request_switch = Mock(side_effect=request_switch)
        self.fixture = test_close_behavior.CloseBehaviorUITest()
        self.addCleanup(self.fixture.doCleanups)
        with patch("gui.get_account_profiles", return_value=self.store):
            self.fixture.setUp()
        gui = self.fixture.gui
        self.panel = gui.settings
        gui.tabs.select_tab(2)
        self.panel._show_section("account")
        self.fixture.root.update()

    def _add(self, name="Outra conta"):
        with patch("gui.simpledialog.askstring", return_value=name):
            self.panel._account_profile_add.invoke()

    def test_add_requires_explicit_activation_and_preserves_login_controls(self):
        self.assertTrue(self.panel._account_profile_combo.winfo_viewable())
        self.assertEqual(self.panel._account_profile_combo.get(), "Conta principal")
        self.assertIn("Ativo: Conta principal", self.panel._account_profile_status.get())
        self._add()
        self.assertEqual(self.panel._account_profile_combo.get(), "Outra conta")
        self.store.request_switch.assert_not_called()
        self.fixture.twitch.close.assert_not_called()
        with patch("gui.messagebox.askyesno", return_value=False):
            self.panel._account_profile_switch.invoke()
        self.store.request_switch.assert_not_called()
        with patch("gui.messagebox.askyesno", return_value=True):
            self.panel._account_profile_switch.invoke()
        self.store.request_switch.assert_called_once_with("test-profile")
        self.fixture.twitch.close.assert_called_once_with()
        self.assertEqual(str(self.panel._account_profile_combo.cget("state")), "disabled")
        self.assertIsNone(self.fixture.gui._close_dialog)

    def test_waits_for_updater_and_disallows_confusing_label(self):
        self._add("Conta principal")
        self.store.add.assert_not_called()
        self._add()
        self.panel._update_task = object()
        self.panel._account_profile_switch.invoke()
        self.store.request_switch.assert_not_called()
        self.assertIn("Aguarde", self.panel._account_profile_status.get())
