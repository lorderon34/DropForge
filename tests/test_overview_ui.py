import math
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from dropforge_overview import progress_value, remaining_text, time_label
import test_close_behavior


class OverviewUITest(unittest.TestCase):
    def setUp(self):
        fixture=test_close_behavior.CloseBehaviorUITest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.gui=fixture.gui
        self.root=fixture.root
        self.twitch=fixture.twitch
        self.view=self.gui.overview

    def add_data(self):
        self.reward=NS(can_claim=True,progress=0.35,remaining_minutes=39)
        self.campaign=NS(game=NS(name="Overwatch 2"), name="Campanha de teste",
                         progress=0.41,remaining_minutes=48,active=True,
                         finished=False,eligible=True,drops=[self.reward])
        self.reward.campaign=self.campaign
        self.reward.rewards_text=lambda:"Recompensa de teste"
        self.campaign.claimed_drops=0
        self.campaign.total_drops=1
        self.twitch.inventory=[self.campaign]

    def test_blank_data_is_not_misreported(self):
        self.assertEqual(self.view._values['active']['text'],"—")
        self.assertEqual(self.view._values['available']['text'],"—")
        self.assertEqual(self.view.hero_percent['text'],"—")
        self.assertIn("disabled",self.view._actions['view_campaign'].state())
        self.assertEqual(self.view.account_status['text'],"Desconectada")

    def test_live_ui_updates_read_only_metrics_and_progress(self):
        self.add_data()
        self.gui.progress.display(self.reward,countdown=False)
        self.gui.login.update("Conectado",123)
        self.gui.history._store.records=("sample 1","sample 2")
        self.view._sync()
        self.assertEqual(self.view._values['active']['text'],"1")
        self.assertEqual(self.view._values['available']['text'],"1")
        self.assertEqual(self.view._values['collected']['text'],"2")
        self.assertEqual(self.view.hero_percent['text'],"35%")
        self.assertEqual(self.view.hero_time['text'],"Restam 00:39:00")
        self.assertEqual(self.view._rows[0][5]['text'],"41%")
        self.assertEqual(self.view.account_status['text'],"Conectada")

    def test_buttons_open_the_existing_views(self):
        actions=self.view._actions
        campaigns = self.gui._suite_id["campaigns"]
        for key,index in (("manage_campaigns",campaigns),("view_all",campaigns),("manage_account",2),("activity",5)):
            with self.subTest(action=key):
                self.gui.tabs.select_tab(0)
                actions[key].invoke()
                self.root.update()
                self.assertEqual(self.gui.tabs.current_tab(),index)
                if index==2:
                    self.assertEqual(self.gui.settings._active_section,"account")
        self.gui.tabs.select_tab(0)
        actions["diagnostics"].invoke()
        self.root.update()
        self.assertTrue(self.gui._diagnostics_window.winfo_viewable())
        self.gui._diagnostics_window.destroy()
        with patch.object(self.gui.tray,"minimize") as minimize:
            actions["minimize"].invoke()
            minimize.assert_called_once()

    def test_open_featured_routes_to_existing_inventory_focus(self):
        self.add_data()
        # Inventory hash keys are real campaigns; a stand-in with identity is enough here.
        class Campaign(NS):
            __hash__ = object.__hash__
        self.campaign=Campaign(**vars(self.campaign))
        self.twitch.inventory=[self.campaign]
        self.view._sync()
        campaigns = self.gui._suite_views["campaigns"]
        with patch.object(campaigns, "show_details") as reveal:
            self.view._actions["view_campaign"].invoke()
            reveal.assert_called_once_with(self.campaign)
        self.assertEqual(self.gui.tabs.current_tab(),self.gui._suite_id["campaigns"])

    def test_themes_fit_two_sizes_and_timer_stops_off_tab(self):
        self.add_data()
        for dark,size in ((True,"1080x720"),(False,"1080x720"),(True,"1320x800")):
            with self.subTest(dark=dark,size=size):
                self.gui.apply_theme(dark)
                self.root.geometry(size)
                self.root.update()
                p=self.view.parent
                for item in (self.view.hero_game,self.view.account_status,
                             self.view._values["session"],self.view._actions["minimize"],self.view.footer):
                    self.assertTrue(item.winfo_viewable())
                    self.assertLessEqual(item.winfo_rootx()+item.winfo_width(),p.winfo_rootx()+p.winfo_width())
                    self.assertLessEqual(item.winfo_rooty()+item.winfo_height(),p.winfo_rooty()+p.winfo_height())
        self.assertIsNotNone(self.view._timer)
        self.gui.tabs.select_tab(1)
        self.root.update()
        self.assertIsNone(self.view._timer)

    def test_invalid_progress_and_remaining_show_unavailable(self):
        self.assertIsNone(progress_value(NS(progress=math.nan)))
        self.assertIsNone(progress_value(NS(progress=1.1)))
        self.assertEqual(remaining_text(NS(remaining_minutes=-1)),"—")
        self.assertEqual(time_label(86401),"24:00:01")
