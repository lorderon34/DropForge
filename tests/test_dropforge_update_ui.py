import asyncio
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import dropforge_update
from gui import SettingsPanel


class InAppUpdateTests(unittest.IsolatedAsyncioTestCase):
    async def test_check_shows_version_and_requires_install_confirmation(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        settings = SettingsPanel.__new__(SettingsPanel)
        settings._manager = SimpleNamespace(close=Mock())
        release = dropforge_update.Release("dropforge-2026.12.09.2", "2026.12.09.2", 4096)
        stage = Path("simulated-staging")
        check = AsyncMock(return_value=release)
        prepare = AsyncMock(return_value=stage)
        with patch.object(dropforge_update, "is_supported_install", return_value=True), patch.object(
            dropforge_update, "check_update", check
        ), patch.object(dropforge_update, "prepare_update", prepare), patch.object(
            dropforge_update, "start_installer"
        ) as installer, patch("tkinter.messagebox.askyesno", side_effect=[False, True]):
            settings._build_updates(ttk.Frame(root))
            settings._update_button.invoke()
            await asyncio.wait_for(settings._update_task, 3)
            self.assertIn(release.version, settings._update_status.get())
            prepare.assert_not_awaited()
            settings._update_button.invoke()
            prepare.assert_not_awaited()
            settings._manager.close.assert_not_called()
            settings._update_button.invoke()
            await asyncio.wait_for(settings._update_task, 3)
            prepare.assert_awaited_once_with(release)
            installer.assert_called_once()
            self.assertEqual(installer.call_args.args, (stage,))
            settings._manager.close.assert_called_once()

    async def test_invalid_package_never_closes_running_application(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        settings = SettingsPanel.__new__(SettingsPanel)
        settings._manager = SimpleNamespace(close=Mock())
        release = dropforge_update.Release("dropforge-2026.12.09.2", "2026.12.09.2", 4096)
        with patch.object(dropforge_update, "is_supported_install", return_value=True), patch.object(
            dropforge_update, "prepare_update", AsyncMock(side_effect=dropforge_update.UpdateError("integrity"))
        ), patch.object(dropforge_update, "start_installer") as installer, patch(
            "tkinter.messagebox.askyesno", return_value=True
        ):
            settings._build_updates(ttk.Frame(root))
            settings._pending_release = release
            settings._update_button.invoke()
            await asyncio.wait_for(settings._update_task, 3)
            self.assertEqual(settings._update_status.get(), settings._update_text("integrity"))
            self.assertTrue(settings._update_button.instate(["!disabled"]))
            installer.assert_not_called()
            settings._manager.close.assert_not_called()
