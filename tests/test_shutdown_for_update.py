import asyncio
import unittest
from collections import OrderedDict
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from constants import State
from translate import _
from twitch import Twitch


class UpdateShutdownTest(unittest.IsolatedAsyncioTestCase):
    def make_client(self, tray):
        client = object.__new__(Twitch)
        client.gui = SimpleNamespace(
            start=Mock(), tray=tray, status=Mock(), set_games=Mock(),
        )
        client.settings = SimpleNamespace(dump=False)
        client.get_auth = AsyncMock(return_value=SimpleNamespace(user_id=123))
        client.websocket = SimpleNamespace(start=AsyncMock(), add_topics=Mock())
        client.fetch_inventory = AsyncMock()
        client.save = Mock()
        client._watch_loop = AsyncMock()
        client.observer_paused = False
        client._watching_task = None
        client.channels = OrderedDict()
        client.inventory = []
        client._state = State.IDLE
        client._state_change = asyncio.Event()
        return client

    async def run_until_closed(self, client):
        try:
            await asyncio.wait_for(client.run(), timeout=3)
        finally:
            if client._watching_task is not None:
                client._watching_task.cancel()
                await asyncio.gather(client._watching_task, return_exceptions=True)
        self.assertIs(client._state, State.EXIT)
        client.gui.status.update.assert_called_with(_("gui", "status", "exiting"))

    async def test_close_during_authenticated_inventory_refresh(self):
        def set_icon(icon):
            if icon != "maint":
                raise ValueError(f"Unknown tray icon: {icon}")

        tray = SimpleNamespace(change_icon=Mock(side_effect=set_icon))
        client = self.make_client(tray)

        async def finish_inventory_after_upgrade_requests_close():
            client.close()

        client.fetch_inventory.side_effect = finish_inventory_after_upgrade_requests_close
        await self.run_until_closed(client)
        client.get_auth.assert_awaited_once()
        client.fetch_inventory.assert_awaited_once()
        tray.change_icon.assert_called_once_with("maint")

    async def test_close_works_even_if_tray_is_unavailable(self):
        client = self.make_client(None)
        client.close()
        await self.run_until_closed(client)
        client.fetch_inventory.assert_not_awaited()
