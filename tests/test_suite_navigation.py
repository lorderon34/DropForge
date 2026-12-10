import unittest
from unittest.mock import patch
import test_close_behavior
from dropforge_local_views import app_cpu, elapsed_label, own_rss_bytes


class SuiteNavigationTests(unittest.TestCase):
    def setUp(self):
        self.fixture=test_close_behavior.CloseBehaviorUITest()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.gui=self.fixture.gui
        self.root=self.fixture.root
        self.links={item[0]:item for item in self.gui.tabs._suite_links}

    def test_all_sidebar_routes_open_native_pages_at_minimum_size(self):
        self.root.geometry("1080x720")
        self.root.update()
        self.assertEqual(len(self.links),12)
        for key,(name,indices,section,button) in self.links.items():
            with self.subTest(page=key):
                self.assertTrue(button.winfo_viewable())
                self.assertLessEqual(button.winfo_rooty()+button.winfo_height(),self.root.winfo_rooty()+self.root.winfo_height())
                button.invoke()
                self.root.update()
                self.assertIn(self.gui.tabs.current_tab(),indices)
                self.assertEqual(button.cget("style"),"SuiteNavActive.TButton")
                if section is not None:
                    self.assertEqual(self.gui.settings._active_section,section)

    def test_legacy_routes_and_sidebar_auth_are_preserved(self):
        self.gui.open_legacy_inventory()
        self.assertEqual(self.gui.tabs.current_tab(),1)
        self.gui.open_legacy_help()
        self.assertEqual(self.gui.tabs.current_tab(),3)
        self.gui.login.update("Login de exemplo", 123)
        self.assertIn("conectada",self.gui.tabs._connection["text"])
        self.gui.login.update("Sem login", None)
        self.assertIn("desconectada",self.gui.tabs._connection["text"])

    def test_monitor_samples_only_while_it_is_visible(self):
        self.gui.open_monitoring()
        self.root.update()
        with patch("dropforge_local_views.own_rss_bytes",return_value=32*1024**2):
            header=self.gui.monitor_header
            header._unmap(type("E",(),{"widget":header.parent})())
            header._tick()
            self.assertEqual(header._values["memory"].get(),"32 MiB")
            self.assertEqual(header._values["channels"].get(),"0")
        self.gui.tabs.select_tab(0)
        self.root.update()
        self.assertIsNone(header._timer)

    def test_metrics_math_is_measured_and_bounded(self):
        self.assertEqual(app_cpu((1,0),(2,1),4),25)
        self.assertIsNone(app_cpu((1,0),(1,1),4))
        self.assertEqual(elapsed_label(3610),"01:00:10")
        memory=own_rss_bytes()
        if memory is not None:
            self.assertGreater(memory,1024)
