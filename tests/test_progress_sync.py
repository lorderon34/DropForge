import asyncio
from time import monotonic
from collections import deque
from datetime import datetime, timezone
from exceptions import GQLException
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from inventory import TimedDrop
from twitch import Twitch


class ProgressSyncTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.twitch = Twitch.__new__(Twitch)
        self.channel = Mock(online=True, send_watch=AsyncMock(return_value=True))
        self.twitch.watching_channel = Mock(get_with_default=Mock(return_value=self.channel),
                                           get=AsyncMock(return_value=self.channel))
        self.twitch._progress_revision = 0
        self.twitch._last_progress_advance = monotonic()
        self.twitch.progress_waiting = True
        self.twitch.gui = Mock(close_requested=False)
        self.twitch._drops = {}
        for key in ("a", "b"):
            drop = TimedDrop.__new__(TimedDrop)
            drop.real_current_minutes = 1
            drop.required_minutes = 10
            drop.extra_current_minutes = 0
            drop.is_claimed = False
            drop._on_state_changed = Mock()
            drop.can_earn = Mock(return_value=True)
            drop.display = Mock()
            drop.name = key
            drop.campaign = SimpleNamespace(game="game")
            self.twitch._drops[key] = drop

    async def test_event_updates_only_its_reward(self):
        t = self.twitch
        await t.process_drops(1, {"type": "drop-progress", "data": {
            "drop_id": "b", "current_progress_min": 6, "required_progress_min": 10}})
        self.assertEqual([d.current_minutes for d in t._drops.values()], [1, 6])
        t._drops["b"].display.assert_called_once()
        self.assertFalse(t.progress_waiting)

    async def poll(self, response):
        t = self.twitch
        t.gql_request = AsyncMock(return_value={"data": {"currentUser": response}})
        t._watch_sleep = AsyncMock(side_effect=asyncio.CancelledError)
        with patch("twitch.asyncio.sleep", new_callable=AsyncMock), self.assertRaises(asyncio.CancelledError):
            await t._watch_loop()

    async def test_absent_session_preserves_progress_and_recovers_on_next_response(self):
        t = self.twitch
        await self.poll(None)
        self.assertEqual(t._drops["b"].current_minutes, 1)
        self.assertTrue(t.progress_waiting)
        await self.poll({"dropCurrentSession": {"dropID": "b", "currentMinutesWatched": 4}})
        self.assertEqual(t._drops["b"].current_minutes, 4)
        self.assertFalse(t.progress_waiting)

    async def test_inventory_advances_selected_reward_when_current_session_is_empty(self):
        t = self.twitch
        await self.poll({"dropCurrentSession": None, "inventory": {
            "dropCampaignsInProgress": [{"timeBasedDrops": [
                {"id": "b", "self": {"currentMinutesWatched": 5}},
                {"id": "a", "self": {"currentMinutesWatched": 0}},
            ]}]}})
        self.assertEqual([d.current_minutes for d in t._drops.values()], [1, 5])
        self.assertFalse(t.progress_waiting)
        t._drops["b"].display.assert_called_once()

    async def test_catalog_service_error_keeps_inventory_and_schedules_retry(self):
        t = self.twitch
        record = {"id": "a", "game": {"name": "Game"}}
        t.gql_request = AsyncMock(side_effect=[
            {"data": {"currentUser": {"inventory": {
                "dropCampaignsInProgress": [record], "gameEventDrops": []}}}},
            GQLException("service error"),
        ])
        t.settings = SimpleNamespace(dump=False)
        t._campaigns = {}
        t._mnt_triggers = deque()
        t._mnt_task = None
        t.inventory = []
        t._maintenance_task = AsyncMock()
        campaign = Mock(id="a", drops=[], eligible=True, upcoming=False,
                        ends_at=datetime.now(timezone.utc))
        campaign.can_earn_within.return_value = False
        with patch("twitch.DropsCampaign", return_value=campaign):
            await t.fetch_inventory()
        await t._mnt_task
        self.assertEqual(t.inventory, [campaign])
        self.assertTrue(t._catalog_incomplete)
        t.gui.inv.set_catalog.assert_called_once_with([campaign])

