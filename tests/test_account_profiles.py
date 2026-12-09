
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import account_profiles as profiles
import constants


class AccountProfilesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def test_default_profile_reads_legacy_location_without_moving_any_files(self):
        cookie = self.base / "cookies.jar"
        history = self.base / "drop-history.json"
        cookie.write_bytes(b"fake-cookie")
        history.write_bytes(b"fake-history")
        store = profiles.AccountProfiles(self.base)
        self.assertEqual(store.active.profile_id, "default")
        self.assertEqual(store.active_data_directory(), self.base.resolve())
        self.assertFalse(store.root.exists())
        self.assertEqual(cookie.read_bytes(), b"fake-cookie")
        self.assertEqual(history.read_bytes(), b"fake-history")

    def test_approval_then_restart_keeps_each_accounts_session_and_history(self):
        main_cookie = self.base / "cookies.jar"
        main_history = self.base / "drop-history.json"
        main_cookie.write_bytes(b"first")
        main_history.write_text("first history", encoding="utf-8")
        store = profiles.AccountProfiles(self.base)
        second = store.add("Outra conta")
        self.assertEqual(store.active.profile_id, "default")
        self.assertTrue(store.request_switch(second.profile_id))
        self.assertEqual(profiles.AccountProfiles(self.base).active.profile_id, "default")
        self.assertEqual(store.active_data_directory(), self.base.resolve())
        self.assertTrue(store.commit_switch())
        reopened = profiles.AccountProfiles(self.base)
        self.assertEqual(reopened.active, second)
        account_dir = reopened.active_data_directory()
        self.assertNotEqual(account_dir, self.base.resolve())
        self.assertFalse((account_dir / "cookies.jar").exists())
        self.assertFalse((account_dir / "drop-history.json").exists())
        (account_dir / "cookies.jar").write_bytes(b"second")
        (account_dir / "drop-history.json").write_text("second history", encoding="utf-8")
        self.assertTrue(reopened.request_switch("default"))
        self.assertTrue(reopened.commit_switch())
        self.assertEqual(profiles.AccountProfiles(self.base).active.profile_id, "default")
        self.assertEqual(main_cookie.read_bytes(), b"first")
        self.assertEqual(main_history.read_text(encoding="utf-8"), "first history")
        self.assertEqual((account_dir / "cookies.jar").read_bytes(), b"second")
        self.assertEqual(
            (account_dir / "drop-history.json").read_text(encoding="utf-8"), "second history"
        )

    def test_new_profile_seeds_appearance_but_not_credentials_or_game_settings(self):
        store = profiles.AccountProfiles(self.base)
        other = store.add("Perfil alternativo", preferences={
            "language": "Portugu\u00eas",
            "dark_mode": True,
            "close_behavior": "tray",
            "tray_notifications": False,
            "autostart_tray": True,
            "proxy": "http://fake:password@local.invalid",
            "oauth_token": "not-copied",
            "preferred_streamers": ["not-copied"],
        })
        data = json.loads((store.root / other.profile_id / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(data, {
            "language": "Portugu\u00eas",
            "dark_mode": True,
            "close_behavior": "tray",
            "tray_notifications": False,
            "autostart_tray": True,
        })
        index = json.loads(store.index.read_text(encoding="utf-8"))
        self.assertEqual(index["profiles"], [{"id": other.profile_id, "label": "Perfil alternativo"}])
        self.assertFalse((store.root / other.profile_id / "cookies.jar").exists())

    def test_invalid_duplicate_and_unknown_profiles(self):
        store = profiles.AccountProfiles(self.base)
        saved = store.add(" Conta A ")
        self.assertEqual(saved.label, "Conta A")
        for bad in (" ", "conta\x00nome", "x" * 41):
            with self.subTest(name=bad), self.assertRaises(profiles.AccountProfilesError) as err:
                store.add(bad)
            self.assertEqual(err.exception.code, "invalid_name")
        with self.assertRaises(profiles.AccountProfilesError) as err:
            store.add("conta a")
        self.assertEqual(err.exception.code, "duplicate_name")
        self.assertFalse(store.request_switch("default"))
        with self.assertRaises(profiles.AccountProfilesError) as err:
            store.request_switch("../outside")
        self.assertEqual(err.exception.code, "invalid_profile")
        self.assertTrue(store.request_switch(saved.profile_id))
        self.assertFalse(store.request_switch(saved.profile_id))

    def test_corrupt_index_cannot_silently_fall_back_to_another_logged_in_account(self):
        store = profiles.AccountProfiles(self.base)
        store.add("Conta B")
        data = json.loads(store.index.read_text(encoding="utf-8"))
        data["active"] = "unknown"
        store.index.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(profiles.AccountProfilesError) as err:
            profiles.AccountProfiles(self.base)
        self.assertEqual(err.exception.code, "storage")

    def test_path_rejection_and_failed_save_leave_legacy_selected(self):
        store = profiles.AccountProfiles(self.base)
        added = store.add("Perfil")
        store.request_switch(added.profile_id)
        with patch.object(store, "_write_index", side_effect=PermissionError()):
            with self.assertRaises(profiles.AccountProfilesError) as err:
                store.commit_switch()
        self.assertEqual(err.exception.code, "storage")
        self.assertEqual(profiles.AccountProfiles(self.base).active.profile_id, "default")
        self.assertEqual(store.active.profile_id, "default")
        self.assertEqual(store.pending, added)
        # A file at the expected directory location cannot be treated as an account.
        (store.root / added.profile_id).rmdir()
        (store.root / added.profile_id).write_text("not a directory", encoding="utf-8")
        with self.assertRaises(profiles.AccountProfilesError) as err:
            profiles.AccountProfiles(self.base).request_switch(added.profile_id)
        self.assertEqual(err.exception.code, "storage")

    def test_activation_keeps_executable_and_global_lock_outside_profile(self):
        pre_data = constants.ACCOUNT_DATA_DIR
        pre_lock, pre_executable = constants.LOCK_PATH, constants.SELF_PATH
        self.addCleanup(constants.configure_account_data_dir, pre_data)
        store = profiles.AccountProfiles(self.base)
        other = store.add("Another")
        store.request_switch(other.profile_id)
        store.commit_switch()
        root = store.active_data_directory()
        constants.configure_account_data_dir(root)
        for path in (
            constants.COOKIES_PATH, constants.SETTINGS_PATH, constants.LOG_PATH,
            constants.DUMP_PATH, constants.DROP_HISTORY_PATH, constants.GAME_PROFILES_PATH,
        ):
            self.assertEqual(path.parent, root)
        self.assertEqual(constants.LOCK_PATH, pre_lock)
        self.assertEqual(constants.SELF_PATH, pre_executable)

    def test_install_lock_prevents_second_process_and_works_after_release(self):
        self._verify_lock_conflict(legacy=False)

    def test_lock_is_compatible_with_legacy_dropforge(self):
        self._verify_lock_conflict(legacy=True)

    def test_new_build_cannot_start_when_legacy_owns_the_lock(self):
        path = self.base / "lock.file"
        marker = self.base / "ready"
        holding_process = """from pathlib import Path
import sys
from utils import lock_file
success, lock = lock_file(Path(sys.argv[1]))
if not success:
    sys.exit(3)
with lock:
    Path(sys.argv[2]).touch()
    sys.stdin.readline()
"""
        with subprocess.Popen(
            [sys.executable, "-B", "-c", holding_process, str(path), str(marker)],
            cwd=Path(profiles.__file__).parent, stdin=subprocess.PIPE,
        ) as child:
            try:
                end = time.monotonic() + 6
                while not marker.is_file() and child.poll() is None and time.monotonic() < end:
                    time.sleep(0.03)
                self.assertTrue(marker.is_file())
                self.assertIsNone(profiles.acquire_install_lock(path))
            finally:
                child.communicate(b"quit\n", timeout=8)
        self.assertEqual(child.returncode, 0)

    def _verify_lock_conflict(self, *, legacy: bool):
        lock_path = self.base / "lock.file"
        old_child = '''from pathlib import Path
import sys
from utils import lock_file
try:
    success, lock = lock_file(Path(sys.argv[1]))
except PermissionError:  # Windows can reject the legacy writer before it locks.
    sys.exit(3)
lock.close()
sys.exit(0 if success else 3)
'''
        new_child = '''from pathlib import Path
import sys
from account_profiles import acquire_install_lock
lock = acquire_install_lock(Path(sys.argv[1]))
if lock is None:
    sys.exit(3)
lock.close()
'''
        command = [sys.executable, "-B", "-c", old_child if legacy else new_child, str(lock_path)]
        source_dir = Path(profiles.__file__).parent
        owner = profiles.acquire_install_lock(lock_path)
        self.assertIsNotNone(owner)
        with owner:
            self.assertEqual(subprocess.run(command, cwd=source_dir, timeout=10).returncode, 3)
        self.assertEqual(subprocess.run(command, cwd=source_dir, timeout=10).returncode, 0)

    def test_restart_points_to_the_same_executable_without_tray_or_debug_capture(self):
        exe = self.base / "DropForge.exe"
        with (
            patch.dict(os.environ, {"DROPFORGE_FINISHED_UPDATE": "test"}),
            patch("account_profiles.subprocess.Popen") as launch,
        ):
            profiles.restart_for_profile(exe, ["-v", "--tray", "--dump"], packaged=True)
        args, kwargs = launch.call_args
        self.assertEqual(args[0], [str(exe), "-v"])
        self.assertEqual(kwargs["cwd"], exe.parent)
        self.assertNotIn("DROPFORGE_FINISHED_UPDATE", kwargs["env"])
        self.assertEqual(kwargs["env"]["PYINSTALLER_RESET_ENVIRONMENT"], "1")
