import asyncio
import base64
import hashlib
import json
import os
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import call, patch
from urllib.parse import urlsplit, parse_qs

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
import youtube_account as yt
from gui import LoginForm, SettingsPanel, filedialog


class YouTubeLoginTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.reference = Path(directory.name, "youtube-account.json")
        self.add_patch(patch.object(yt, "CLIENT_REFERENCE", self.reference))
        self.config = config = Path(directory.name, "client.json")
        config.write_text(json.dumps({"installed": {"client_id": "test", "client_secret": "fixture"}}))
        self.add_patch(patch.dict(os.environ, DROPFORGE_YOUTUBE_CLIENT_FILE=str(config)))
        self.opened = asyncio.get_running_loop().create_future()
        loop = asyncio.get_running_loop()

        def open_browser(address):
            opened = self.opened
            loop.call_soon_threadsafe(opened.set_result, address)
            return True

        self.add_patch(patch.object(yt.webbrowser, "open", open_browser))
        self.challenge = ""
        self.granted = False
        self.channel_items = [{"snippet": {"title": "Demo channel"}}]
        app = web.Application()
        app.router.add_post("/token", self.token)
        app.router.add_get("/channels", self.channels)
        server = TestServer(app, host="127.0.0.1")
        await server.start_server()
        self.addAsyncCleanup(server.close)
        for name in ("TOKEN", "CHANNELS"):
            self.add_patch(patch.object(yt, name, str(server.make_url("/" + name.lower()))))

    def add_patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    async def token(self, request):
        data = await request.post()
        digest = hashlib.sha256(data["code_verifier"].encode()).digest()
        self.assertEqual(base64.urlsafe_b64encode(digest).decode().rstrip("="), self.challenge)
        self.assertEqual(data["code"], "test-code")
        self.granted = True
        return web.json_response({"access_token": "temporary-token", "expires_in": 3600})

    async def channels(self, request):
        self.assertEqual(request.headers["Authorization"], "Bearer temporary-token")
        self.assertEqual(request.query["mine"], "true")
        return web.json_response({"items": self.channel_items})

    async def authorize(self, **result):
        query = parse_qs(urlsplit(await asyncio.wait_for(self.opened, 3)).query)
        self.assertEqual(query["scope"], [yt.SCOPE])
        self.challenge = query["code_challenge"][0]
        url = query["redirect_uri"][0]
        self.assertEqual(urlsplit(url).hostname, "127.0.0.1")
        async with aiohttp.ClientSession(trust_env=False) as client:
            async with client.get(url, params={"code": "invalid", "state": "wrong"}) as reply:
                self.assertEqual(reply.status, 400)
            async with client.get(url, params=dict(state=query["state"][0], **result)) as reply:
                self.assertEqual(reply.status, 200)
        return url

    async def test_two_accounts_in_settings_and_local_disconnect(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        panel = SettingsPanel.__new__(SettingsPanel)
        login = LoginForm(SimpleNamespace(), ttk.Frame(root))
        panel._manager = SimpleNamespace(login=login)
        panel._build_account(ttk.Frame(root))
        login.update("Twitch demo", 12345)
        previous = login._settings_status.get()
        panel._youtube_button.invoke()
        url = await self.authorize(code="test-code")
        async def wait_connected():
            while panel._youtube_session is None:
                await asyncio.sleep(0.01)
        await asyncio.wait_for(wait_connected(), 3)
        self.assertIn("Demo channel", panel._youtube_status.get())
        self.assertFalse(hasattr(panel._youtube_session, "token"))
        self.assertTrue(login._account_connected)
        task = panel._youtube_task
        panel._youtube_button.invoke()
        await asyncio.gather(task, return_exceptions=True)
        self.assertIsNone(panel._youtube_session)
        self.assertTrue(login._account_connected)
        self.assertEqual(login._settings_status.get(), previous)
        async with aiohttp.ClientSession() as client:
            with self.assertRaises(aiohttp.ClientConnectorError):
                await client.get(url)

    async def test_cancel_pending_login_then_reconnect(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        panel = SettingsPanel.__new__(SettingsPanel)
        login = LoginForm(SimpleNamespace(), ttk.Frame(root))
        panel._manager = SimpleNamespace(login=login)
        panel._build_account(ttk.Frame(root))
        login.update("Twitch demo", 12345)
        twitch_status = login._settings_status.get()

        panel._youtube_button.invoke()
        first = panel._youtube_task
        query = parse_qs(urlsplit(await asyncio.wait_for(self.opened, 3)).query)
        old_callback = query["redirect_uri"][0]
        panel._youtube_button.invoke()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(first, 3)
        self.assertIsNone(panel._youtube_task)
        self.assertIsNone(panel._youtube_session)
        self.assertEqual(panel._youtube_status.get(), panel._yt("idle"))
        self.assertFalse(self.granted)
        async with aiohttp.ClientSession(trust_env=False) as client:
            with self.assertRaises(aiohttp.ClientConnectorError):
                await client.get(old_callback)

        self.opened = asyncio.get_running_loop().create_future()
        panel._youtube_button.invoke()
        retry = panel._youtube_task
        try:
            await self.authorize(code="test-code")

            async def wait_for_channel():
                while panel._youtube_session is None:
                    await asyncio.sleep(0.01)

            await asyncio.wait_for(wait_for_channel(), 3)
            self.assertEqual(panel._youtube_session.title, "Demo channel")
            self.assertTrue(login._account_connected)
            self.assertEqual(login._settings_status.get(), twitch_status)
        finally:
            panel._stop_youtube()
            await asyncio.gather(retry, return_exceptions=True)

    def panel(self, root):
        panel = SettingsPanel.__new__(SettingsPanel)
        panel._manager = SimpleNamespace(login=LoginForm(SimpleNamespace(), ttk.Frame(root)))
        panel._build_account(ttk.Frame(root))
        return panel

    async def test_browser_mode_needs_no_credentials_and_keeps_twitch(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with patch.dict(os.environ, DROPFORGE_YOUTUBE_CLIENT_FILE=""), patch("gui.webopen", return_value=None) as browser:
            panel = self.panel(root)
            login = panel._manager.login
            login.update("Twitch demo", 12345)
            twitch_status = login._settings_status.get()
            self.assertEqual(panel._youtube_advanced.winfo_manager(), "")
            panel._youtube_browser_button.invoke()
            panel._youtube_partner_button.invoke()
            browser.assert_has_calls([call("https://www.youtube.com/"),
                                      call("https://www.youtube.com/account_sharing")])
            self.assertIsNone(panel._youtube_task)
            self.assertIsNone(panel._youtube_session)
            self.assertFalse(self.reference.exists())
            self.assertTrue(login._account_connected)
            self.assertEqual(login._settings_status.get(), twitch_status)
            panel._youtube_advanced_toggle.invoke()
            self.assertEqual(panel._youtube_advanced.winfo_manager(), "grid")
            panel._youtube_advanced_toggle.invoke()
            self.assertEqual(panel._youtube_advanced.winfo_manager(), "")

    async def test_first_use_picker_then_reuse_without_picker(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with patch.dict(os.environ, DROPFORGE_YOUTUBE_CLIENT_FILE=""):
            panel = self.panel(root)
            self.assertIn(panel._yt("first_use"), panel._youtube_status.get())
            panel._youtube_advanced_toggle.invoke()
            with patch.object(filedialog, "askopenfilename", side_effect=["", str(self.reference), str(self.config)]) as picker:
                panel._youtube_button.invoke()
                self.assertFalse(self.opened.done())
                self.assertFalse(self.reference.exists())
                panel._youtube_button.invoke()
                self.assertEqual(panel._youtube_status.get(), panel._yt("setup"))
                self.assertFalse(self.opened.done())
                panel._youtube_button.invoke()
                saved = json.loads(self.reference.read_text())
                self.assertEqual(saved, {"path": str(self.config)})
                self.assertEqual(picker.call_count, 3)
            try:
                await self.authorize(code="test-code")
                async def wait_connected():
                    while panel._youtube_session is None:
                        await asyncio.sleep(0.01)
                await asyncio.wait_for(wait_connected(), 3)
                self.assertEqual(panel._youtube_session.title, "Demo channel")
            finally:
                task = panel._youtube_task
                panel._stop_youtube()
                if task is not None:
                    await asyncio.gather(task, return_exceptions=True)
            self.opened = asyncio.get_running_loop().create_future()
            reopened = self.panel(root)
            with patch.object(filedialog, "askopenfilename") as picker:
                reopened._youtube_button.invoke()
                try:
                    await asyncio.wait_for(self.opened, 3)
                    picker.assert_not_called()
                finally:
                    task = reopened._youtube_task
                    reopened._stop_youtube()
                    if task is not None:
                        await asyncio.gather(task, return_exceptions=True)

    async def test_move_file_prompts_to_select_again(self):
        yt.remember_client_file(self.config)
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with patch.dict(os.environ, DROPFORGE_YOUTUBE_CLIENT_FILE=""):
            panel = self.panel(root)
            self.config.unlink()
            panel._youtube_button.invoke()
            await asyncio.wait_for(panel._youtube_task, 3)
            self.assertIn(panel._yt("setup"), panel._youtube_status.get())
            with patch.object(filedialog, "askopenfilename", return_value="") as picker:
                panel._youtube_button.invoke()
                picker.assert_called_once()
            self.assertFalse(self.opened.done())

    async def test_denied_before_exchange(self):
        task = asyncio.create_task(yt.connect())
        await self.authorize(error="access_denied")
        with self.assertRaisesRegex(yt.LoginError, "denied"):
            await task
        self.assertFalse(self.granted)

    async def test_account_without_channel(self):
        self.channel_items = []
        task = asyncio.create_task(yt.connect())
        await self.authorize(code="test-code")
        with self.assertRaisesRegex(yt.LoginError, "no_channel"):
            await task

    async def test_missing_configuration(self):
        with patch.dict(os.environ, DROPFORGE_YOUTUBE_CLIENT_FILE=""):
            with self.assertRaisesRegex(yt.LoginError, "setup"):
                await yt.connect()
        self.assertFalse(self.opened.done())
