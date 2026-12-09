
from __future__ import annotations

import asyncio
import unittest
from collections import OrderedDict
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from channel import Channel, Stream
from constants import State
from exceptions import ExitRequest, GQLException
from preferred_streamer import (
    MAX_PREFERRED_STREAMERS,
    get_preferred_streamers,
    normalize_preferred_streamer,
    normalize_preferred_streamers,
)
from twitch import Twitch
from utils import AwaitableValue, Game


GAME_A = {"id": 5001, "name": "Game A"}
GAME_B = {"id": 5002, "name": "Game B"}
GAME_OTHER = {"id": 5003, "name": "Game C"}


def stream_response(game=GAME_B, *, channel_id=123, login="favorite", online=True):
    return {
        "data": {"user": {
            "id": str(channel_id),
            "displayName": "Favorite",
            "login": login,
            "stream": {"id": "789", "viewersCount": 17} if online else None,
            "broadcastSettings": {"game": game, "title": "Test stream"},
        }},
    }


def drops_response(*ids):
    return {"data": {"channel": {"id": "123", "viewerDropCampaigns": [{"id": key} for key in ids]}}}


def make_client():
    client = object.__new__(Twitch)
    client.settings = SimpleNamespace(preferred_streamer="favorite", available_drops_check=False)
    client.gui = SimpleNamespace(channels=Mock(), status=Mock())
    client.wanted_games = [Game(GAME_A), Game(GAME_B)]
    client.inventory = []
    for game in client.wanted_games:
        client.inventory.append(SimpleNamespace(
            id=str(game.id),
            game=game,
            remaining_minutes=game.id,
            can_earn=lambda channel, ignore_channel_status=False, *, game=game: (
                ignore_channel_status or channel.game == game
            ),
        ))
    client._campaigns = {str(c.game.id): c for c in client.inventory}
    client.watching_channel = AwaitableValue()
    client.channels = OrderedDict()
    client._state = State.IDLE
    client._state_change = asyncio.Event()
    client._manual_channel_id = None
    client.gql_request = AsyncMock()
    client.print = Mock()
    return client


def make_channel(client, cid, login, game=GAME_A, *, drops=True, acl=False):
    channel = Channel(client, id=cid, login=login, acl_based=acl)
    stream = Stream(channel, id=5, game=game, viewers=10, title="Fixture")
    stream.drops_enabled = drops
    stream.confirmed_campaigns = frozenset({str(game["id"])}) if drops else frozenset()
    channel._stream = stream
    client.channels[cid] = channel
    return channel


class PreferredLoginTest(unittest.TestCase):
    def test_names_and_channel_links(self):
        for value in (
            "Favorite", " @FaVoRiTe ", "https://www.twitch.tv/Favorite/",
            "https://m.twitch.tv/Favorite?tt_content=test", "twitch.tv/Favorite",
        ):
            with self.subTest(value=value):
                self.assertEqual(normalize_preferred_streamer(value), "favorite")
        self.assertEqual(normalize_preferred_streamer(" \t"), "")

    def test_bad_names_and_third_party_urls(self):
        for value in (
            None, True, {}, "stream name", "@", "a" * 26, "bad-name", "bad\u0130",
            "https://bad.example/favorite", "https://twitch.tv.evil.test/favorite",
            "https://twitch.tv@evil.test/favorite", "https://evil.test@twitch.tv/favorite",
            "https://twitch.tv:443/favorite", "https://twitch.tv/favorite/clip",
            "https://twitch.tv/fav%6frite", "https://twitch.tv/../favorite",
            "https://twitch.tv/fa\nvorite", "https://twitch.tv//favorite",
        ):
            with self.subTest(value=value):
                self.assertIsNone(normalize_preferred_streamer(value))

    def test_list_normalizes_deduplicates_and_caps_in_input_order(self):
        names = [
            "@Second", "https://www.twitch.tv/First", "", "second",
            "https://wrong.example/badname", 42, "Third",
            *(f"stream{i}" for i in range(15)),
        ]
        normalized = normalize_preferred_streamers(names)
        self.assertEqual(len(normalized), MAX_PREFERRED_STREAMERS)
        self.assertEqual(normalized[:4], ("second", "first", "third", "stream0"))
        self.assertEqual(normalized[-1], "stream6")

    def test_legacy_setting_is_only_used_when_canonical_setting_is_absent(self):
        settings = SimpleNamespace(preferred_streamer=" @OldFavorite ")
        self.assertEqual(get_preferred_streamers(settings), ("oldfavorite",))
        self.assertEqual(normalize_preferred_streamers(settings.preferred_streamer), ("oldfavorite",))
        settings.preferred_streamers = []
        self.assertEqual(get_preferred_streamers(settings), ())
        settings.preferred_streamers = ["@NewFavorite"]
        self.assertEqual(get_preferred_streamers(settings), ("newfavorite",))


class PreferredChoiceTest(unittest.TestCase):
    def setUp(self):
        self.client = make_client()
        self.primary = make_channel(self.client, 1, "primary", acl=True)
        self.favorite = make_channel(self.client, 123, "FaVoRiTe", GAME_B)

    def test_eligible_preference_beats_ordinary_game_and_acl_order(self):
        self.assertIs(self.client._pick_channel(), self.favorite)
        self.client.watching_channel.set(self.primary)
        self.assertTrue(self.client.should_switch(self.favorite))
        self.client.watching_channel.set(self.favorite)
        self.assertFalse(self.client.should_switch(self.primary))

    def test_fallback_if_favorite_is_offline_or_not_earning(self):
        self.favorite._stream.confirmed_campaigns = frozenset()
        self.assertIs(self.client._pick_channel(), self.primary)
        self.favorite._stream.confirmed_campaigns = frozenset({"5002"})
        self.favorite._stream.drops_enabled = False
        self.assertIs(self.client._pick_channel(), self.primary)
        self.favorite._stream.drops_enabled = True
        self.favorite._stream.game = Game(GAME_OTHER)
        self.assertIs(self.client._pick_channel(), self.primary)
        self.favorite._stream = None
        self.assertIs(self.client._pick_channel(), self.primary)

    def test_fallback_preserves_ordinary_game_and_acl_order(self):
        self.client.settings.preferred_streamer = ""
        non_acl = make_channel(self.client, 3, "third")
        self.client.watching_channel.set(non_acl)
        self.assertIs(self.client._pick_channel(), self.primary)
        self.client.watching_channel.set(self.primary)
        self.assertIsNone(self.client._pick_channel())

    def test_uses_first_eligible_favorite_and_restores_it_after_return(self):
        backup = make_channel(self.client, 124, "backup", GAME_A, acl=True)
        self.client.settings.preferred_streamers = ["favorite", "backup"]
        self.assertIs(self.client._pick_channel(), self.favorite)
        fresh = self.favorite._stream
        self.favorite._stream = None
        self.assertIs(self.client._pick_channel(), backup)
        self.client.watching_channel.set(backup)
        self.client.watch = Mock()
        self.favorite._stream = fresh
        self.client.on_channel_update(self.favorite, None, fresh)
        self.client.watch.assert_called_once_with(self.favorite)
        self.client.watching_channel.set(self.favorite)
        self.assertFalse(self.client.should_switch(backup))
        self.client.settings.preferred_streamers = ["backup", "favorite"]
        self.assertTrue(self.client.should_switch(backup))
        self.favorite._stream = None
        backup._stream = None
        self.assertIs(self.client._pick_channel(), self.primary)

    def test_removed_preferences_drop_only_preference_exclusive_channels(self):
        backup = make_channel(self.client, 124, "backup")
        was_independently_discovered = make_channel(self.client, 125, "old_regular")
        obsolete = make_channel(self.client, 126, "old_extra")
        backup.preferred_only = True
        obsolete.preferred_only = True
        self.client.settings.preferred_streamers = ["backup"]
        self.assertEqual(
            self.client._removed_preferred_channels(set(self.client.channels.values())),
            {obsolete},
        )
        self.client.settings.preferred_streamers = []
        self.assertEqual(
            self.client._removed_preferred_channels({backup, obsolete, was_independently_discovered}),
            {backup, obsolete},
        )
        self.client.watch = Mock()
        self.client.channels.pop(obsolete.id)
        self.client.on_channel_update(obsolete, None, obsolete._stream)
        self.client.watch.assert_not_called()

    def test_manual_switch_is_one_selection_not_a_persistent_override(self):
        self.client.gui.channels.get_selection.return_value = self.primary
        self.client.request_channel_switch()
        self.assertEqual(self.client._manual_channel_id, self.primary.id)
        self.assertIs(self.client._state, State.CHANNEL_SWITCH)
        self.assertIs(self.client._pick_channel(selected=self.primary), self.primary)
        self.assertIs(self.client._pick_channel(), self.favorite)

    def test_twitch_notification_reconnects_and_drops_ineligible_channel(self):
        self.client.watch = Mock()
        self.client.watching_channel.set(self.primary)
        fresh = self.favorite._stream
        self.client.on_channel_update(self.favorite, None, fresh)
        self.client.watch.assert_called_once_with(self.favorite)
        self.client.watching_channel.set(self.favorite)
        self.favorite._stream = None
        self.client.on_channel_update(self.favorite, fresh, None)
        self.assertIs(self.client._state, State.CHANNEL_SWITCH)
        self.assertIs(self.client._pick_channel(), self.primary)

    def test_setting_change_refreshes_without_starting_a_second_client(self):
        self.client.refresh_preferred_streamer()
        self.assertIs(self.client._state, State.CHANNELS_FETCH)
        self.client._state = State.INVENTORY_FETCH
        self.client.refresh_preferred_streamer()
        self.assertIs(self.client._state, State.INVENTORY_FETCH)


class PreferredDiscoveryTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = make_client()
        self.primary = make_channel(self.client, 1, "primary")

    async def test_direct_lookup_outside_directory_and_verified_drops(self):
        self.client.gql_request.side_effect = [stream_response(), drops_response("5002")]
        candidates = {self.primary}
        self.assertFalse(await self.client._include_preferred_streamers(candidates))
        favorite = next(ch for ch in candidates if ch.login == "favorite")
        self.assertTrue(self.client.can_watch(favorite))
        self.assertEqual(self.client.gql_request.await_count, 2)
        self.assertEqual(self.client.gql_request.await_args_list[0].args[0]["variables"]["channel"], "favorite")
        self.assertEqual(self.client.gql_request.await_args_list[1].args[0]["variables"]["channelID"], "123")

    async def test_multi_discovery_concurrency_and_limit(self):
        self.client.settings.preferred_streamers = [f"stream{i}" for i in range(14)]
        active = 0
        peak = 0

        async def query(op):
            nonlocal active, peak
            active += 1
            peak = max(active, peak)
            try:
                await asyncio.sleep(.01)
                login = op["variables"]["channel"]
                return stream_response(login=login, channel_id=500+int(login[6:]), online=False)
            finally:
                active -= 1

        self.client.gql_request.side_effect = query
        candidates = {self.primary}
        self.assertFalse(await self.client._include_preferred_streamers(candidates))
        self.assertGreater(peak, 1)
        self.assertLessEqual(peak, self.client.PREFERRED_LOOKUP_CONCURRENCY)
        self.assertEqual(self.client.gql_request.await_count, MAX_PREFERRED_STREAMERS)
        self.assertEqual(len(candidates), MAX_PREFERRED_STREAMERS+1)
        self.assertTrue(all(c.preferred_only for c in candidates if c is not self.primary))

    async def test_batch_timeout_retains_quick_favorite_and_cancels_hung_lookup(self):
        self.client.settings.preferred_streamers = ["favorite", "backup"]
        self.client.PREFERRED_BATCH_TIMEOUT = .04
        self.client.PREFERRED_LOOKUP_TIMEOUT = 4
        cancelled = asyncio.Event()
        old = make_channel(self.client, 123, "favorite", GAME_B)

        async def query(op):
            variables = op["variables"]
            if "channelID" in variables:
                return drops_response("5002")
            if variables["channel"] == "backup":
                return stream_response(login="backup", channel_id=124)
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        self.client.gql_request.side_effect = query
        candidates = {self.primary, old}
        await self.client._include_preferred_streamers(candidates)
        self.assertTrue(cancelled.is_set())
        self.assertFalse(self.client.can_watch(old))
        backup = next(c for c in candidates if c.login == "backup")
        self.client.channels[backup.id] = backup
        self.assertIs(self.client._pick_channel(), backup)
        backup._stream = None
        self.assertIs(self.client._pick_channel(), self.primary)

    async def test_does_not_resolve_favorites_when_there_are_no_wanted_games(self):
        self.client.settings.preferred_streamers = ["favorite", "backup"]
        self.client.wanted_games = []
        self.assertFalse(await self.client._include_preferred_streamers({self.primary}))
        self.client.gql_request.assert_not_called()

    async def test_keeps_offline_favorite_with_no_drops_request(self):
        self.client.gql_request.return_value = stream_response(online=False)
        candidates = {self.primary}
        await self.client._include_preferred_streamers(candidates)
        favorite = next(ch for ch in candidates if ch.login == "favorite")
        self.assertTrue(favorite.offline)
        self.assertFalse(self.client.can_watch(favorite))
        self.assertEqual(sorted(candidates, key=self.client._channel_priority_key)[0], favorite)
        self.client.gql_request.assert_awaited_once()

    async def test_available_drops_for_another_game_do_not_confirm_favorite(self):
        self.client.gql_request.side_effect = [stream_response(), drops_response("5001")]
        candidates = {self.primary}
        await self.client._include_preferred_streamers(candidates)
        favorite = next(ch for ch in candidates if ch.login == "favorite")
        self.assertTrue(favorite.online)
        self.assertFalse(self.client.can_watch(favorite))

    async def test_update_after_go_live_still_requires_confirmed_drops(self):
        self.client.gql_request.side_effect = [stream_response(), drops_response()]
        favorite = Channel(self.client, id=123, login="favorite")
        self.client.watch = Mock()
        await favorite.update_stream()
        self.assertTrue(favorite.online)
        self.assertFalse(self.client.can_watch(favorite))
        self.client.watch.assert_not_called()

    async def test_already_live_favorite_regains_eligible_drops_and_switches(self):
        favorite = make_channel(self.client, 123, "favorite", GAME_B, drops=False)
        self.client.watching_channel.set(self.primary)
        self.client.watch = Mock()
        self.client.gql_request.side_effect = [stream_response(), drops_response("5002")]
        await favorite.update_stream()
        self.client.watch.assert_called_once_with(favorite)
        self.assertEqual(favorite.confirmed_campaigns, frozenset({"5002"}))

    async def test_active_campaign_requires_the_specific_available_campaign(self):
        favorite = make_channel(self.client, 123, "favorite", GAME_B)
        confirmed = self.client._campaigns["5002"]
        unavailable = SimpleNamespace(
            id="unauthorized", game=confirmed.game, remaining_minutes=1,
            can_earn=lambda channel: True,
        )
        self.client.inventory.append(unavailable)
        self.assertIs(self.client.get_active_campaign(favorite), confirmed)
        confirmed.can_earn = lambda channel: False
        self.assertFalse(self.client.can_watch(favorite))
        self.assertIsNone(self.client.get_active_campaign(favorite))

    async def test_failed_lookup_defers_to_ordinary_selector_without_interrupting(self):
        favorite = make_channel(self.client, 123, "favorite", GAME_B)
        self.client.gql_request.side_effect = GQLException("test network error")
        await self.client._include_preferred_streamers({self.primary, favorite})
        self.assertIs(self.client._pick_channel(), self.primary)
        self.client.gql_request.side_effect = ExitRequest()
        with self.assertRaises(ExitRequest):
            await self.client._include_preferred_streamers(set())

    async def test_empty_preference_uses_no_new_lookup(self):
        self.client.settings.preferred_streamer = ""
        self.assertFalse(await self.client._include_preferred_streamers({self.primary}))
        self.client.gql_request.assert_not_called()

    async def test_change_during_lookup_does_not_add_stale_favorite(self):
        async def resolve(*args):
            self.client.settings.preferred_streamer = "other"
            return stream_response(online=False)

        self.client.gql_request.side_effect = resolve
        candidates = {self.primary}
        self.assertTrue(await self.client._include_preferred_streamers(candidates))
        self.assertEqual(candidates, {self.primary})
