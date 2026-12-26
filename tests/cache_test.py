import json
import logging
import os
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from tempfile import mkdtemp
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlparse

from errbot.bootstrap import bot_config_defaults
from slack_sdk.http_retry.builtin_handlers import ConnectionErrorRetryHandler, RateLimitErrorRetryHandler
from slack_sdk.web import WebClient

from slackv3 import SlackBackend
from slackv3.lib import DEFAULT_CACHE_MAXSIZE, DEFAULT_CACHE_TTL, TTLCache
from slackv3.person import SlackPerson
from slackv3.room import SlackRoom, SlackRoomOccupant


def _channel_info_ok(channel_id="C012AB3CD", name="general", topic="initial topic", purpose="initial purpose"):
    return {
        "ok": True,
        "channel": {
            "id": channel_id,
            "name": name,
            "topic": {"value": topic},
            "purpose": {"value": purpose},
            "is_private": False,
            "is_im": False,
            "is_mpim": False,
        },
    }


def _user_info_ok(user_id="U012AB3CD", display_name="alice", team_id="T012AB3C4"):
    return {
        "ok": True,
        "user": {
            "id": user_id,
            "team_id": team_id,
            "profile": {
                "real_name": f"User {user_id}",
                "display_name": display_name,
                "email": f"{display_name}@example.com",
            },
        },
    }


def _make_config(**identity_overrides):
    config = type("BotConfig", (), {})()
    tempdir = mkdtemp()
    config.BOT_DATA_DIR = tempdir
    config.BOT_LOG_FILE = os.path.join(tempdir, "errbot.log")
    config.BOT_EXTRA_PLUGIN_DIR = None
    config.BOT_LOG_LEVEL = logging.DEBUG
    config.BOT_ASYNC = False
    config.BOT_PREFIX = "!"
    config.BOT_ADMINS = ("U012AB3CD",)
    config.BOT_IDENTITY = {"token": "xoxb-test-token", **identity_overrides}
    bot_config_defaults(config)
    return config


class TestTTLCache:
    def test_get_set_and_expiry(self):
        now = 100.0
        cache = TTLCache(maxsize=4, ttl=10.0, clock=lambda: now)

        assert cache.get("missing") is None
        cache.set("a", {"v": 1})
        assert cache.get("a") == {"v": 1}

        now = 109.9
        assert cache.get("a") == {"v": 1}

        now = 110.0
        assert cache.get("a") is None

    def test_lru_eviction(self):
        now = 0.0
        cache = TTLCache(maxsize=2, ttl=60.0, clock=lambda: now)
        cache.set("a", 1)
        cache.set("b", 2)
        assert cache.get("a") == 1  # Touch "a" so "b" is oldest
        cache.set("c", 3)

        assert cache.get("a") == 1
        assert cache.get("b") is None
        assert cache.get("c") == 3

    def test_invalidate_and_clear(self):
        cache = TTLCache(maxsize=4, ttl=60.0)
        cache.set("a", 1)
        cache.set("b", 2)
        cache.invalidate("a")
        assert cache.get("a") is None
        assert cache.get("b") == 2

        cache.clear()
        assert cache.get("b") is None

    def test_invalidate_prefix(self):
        cache = TTLCache(maxsize=8, ttl=60.0)
        cache.set(("team_info", "T1"), {"domain": "one"})
        cache.set(("team_info", "T2"), {"domain": "two"})
        cache.set(("users_info", "U1"), {"name": "alice"})
        cache.set("plain_key", "keep")

        cache.invalidate_prefix("team_info")
        assert cache.get(("team_info", "T1")) is None
        assert cache.get(("team_info", "T2")) is None
        assert cache.get(("users_info", "U1")) == {"name": "alice"}
        assert cache.get("plain_key") == "keep"

    def test_disabled_when_ttl_zero(self):
        cache = TTLCache(maxsize=4, ttl=0)
        cache.set("a", 1)
        assert cache.get("a") is None


class TestSharedApiCache:
    def _make_cached_client(self, ttl=300.0):
        client = MagicMock()
        client._errbot_cache = TTLCache(maxsize=DEFAULT_CACHE_MAXSIZE, ttl=ttl)
        return client

    def test_shared_cache_avoids_duplicate_conversations_info_for_occupants(self):
        client = self._make_cached_client()
        client.conversations_info.return_value = _channel_info_ok()
        client.users_info.side_effect = lambda user: _user_info_ok(user_id=user, display_name=user.lower())
        client.team_info.return_value = {"ok": True, "team": {"domain": "example"}}
        bot = MagicMock()

        SlackRoom(webclient=client, channelid="C012AB3CD", bot=bot)
        occupants = [
            SlackRoomOccupant(client, uid, "C012AB3CD", bot=bot) for uid in ("U00000001", "U00000002", "U00000003")
        ]
        # Re-creating an occupant for the same user reuses users_info too
        occupants.append(SlackRoomOccupant(client, "U00000001", "C012AB3CD", bot=bot))

        # Lazy SlackPerson: no user/team lookups occur until profile properties are accessed
        assert client.users_info.call_count == 0
        assert client.team_info.call_count == 0
        client.conversations_info.assert_called_once_with(channel="C012AB3CD")

        assert [occ.username for occ in occupants] == ["u00000001", "u00000002", "u00000003", "u00000001"]
        assert [occ.domain for occ in occupants] == ["example", "example", "example", "example"]

        client.conversations_info.assert_called_once_with(channel="C012AB3CD")
        client.team_info.assert_called_once_with(team="T012AB3C4")
        assert client.users_info.call_count == 3

    def test_topic_and_purpose_updates_invalidate_cache(self):
        client = self._make_cached_client()
        client.conversations_info.side_effect = [
            _channel_info_ok(topic="old topic", purpose="old purpose"),
            _channel_info_ok(topic="new topic", purpose="old purpose"),
            _channel_info_ok(topic="new topic", purpose="new purpose"),
        ]
        client.conversations_setTopic.return_value = {"ok": True}
        client.conversations_setPurpose.return_value = {"ok": True}
        bot = MagicMock()

        room = SlackRoom(webclient=client, channelid="C012AB3CD", bot=bot)
        room.topic = "new topic"
        refreshed = SlackRoom(webclient=client, channelid="C012AB3CD", bot=bot)
        assert refreshed.topic == "new topic"

        refreshed.purpose = "new purpose"
        refreshed2 = SlackRoom(webclient=client, channelid="C012AB3CD", bot=bot)
        assert refreshed2.purpose == "new purpose"
        assert client.conversations_info.call_count == 3

    def test_join_and_leave_invalidate_cache(self):
        client = self._make_cached_client()
        client.conversations_info.return_value = _channel_info_ok()
        client.conversations_join.return_value = {"ok": True}
        client.conversations_leave.return_value = {"ok": True}
        bot = MagicMock()
        bot.slack_web = client

        room = SlackRoom(webclient=client, channelid="C012AB3CD", bot=bot)
        assert client.conversations_info.call_count == 1

        room.join()
        assert client._errbot_cache.get(("conversations_info", "C012AB3CD")) is None
        SlackRoom(webclient=client, channelid="C012AB3CD", bot=bot)
        assert client.conversations_info.call_count == 2

        room.leave()
        assert client._errbot_cache.get(("conversations_info", "C012AB3CD")) is None
        SlackRoom(webclient=client, channelid="C012AB3CD", bot=bot)
        assert client.conversations_info.call_count == 3

    def test_channel_topic_event_invalidates_cache(self):
        backend = SlackBackend(_make_config())
        client = self._make_cached_client()
        client.conversations_info.return_value = _channel_info_ok()
        backend._api_cache = client._errbot_cache

        SlackRoom(webclient=client, channelid="C012AB3CD", bot=backend)
        assert client.conversations_info.call_count == 1

        backend._handle_message(client, {"channel": "C012AB3CD", "subtype": "channel_topic"})
        SlackRoom(webclient=client, channelid="C012AB3CD", bot=backend)
        assert client.conversations_info.call_count == 2

    def test_event_driven_cache_invalidation(self):
        backend = SlackBackend(_make_config())
        client = self._make_cached_client()
        backend._api_cache = client._errbot_cache
        backend.slack_web = client

        # channel_rename (dict channel)
        backend._api_cache.set(("conversations_info", "C012AB3CD"), _channel_info_ok())
        backend._generic_wrapper({"event": {"type": "channel_rename", "channel": {"id": "C012AB3CD", "name": "new"}}})
        assert backend._api_cache.get(("conversations_info", "C012AB3CD")) is None

        # group_rename (dict channel)
        backend._api_cache.set(("conversations_info", "G012AB3CD"), _channel_info_ok(channel_id="G012AB3CD"))
        backend._generic_wrapper({"event": {"type": "group_rename", "channel": {"id": "G012AB3CD", "name": "new-grp"}}})
        assert backend._api_cache.get(("conversations_info", "G012AB3CD")) is None

        # channel_archive (string channel)
        backend._api_cache.set(("conversations_info", "C012AB3CD"), _channel_info_ok())
        backend._generic_wrapper({"event": {"type": "channel_archive", "channel": "C012AB3CD"}})
        assert backend._api_cache.get(("conversations_info", "C012AB3CD")) is None

        # user_change (dict user)
        backend._api_cache.set(("users_info", "U012AB3CD"), _user_info_ok())
        backend._generic_wrapper({"event": {"type": "user_change", "user": {"id": "U012AB3CD"}}})
        assert backend._api_cache.get(("users_info", "U012AB3CD")) is None

        # team_domain_change and team_rename invalidate all team_info entries
        for event_type in ("team_domain_change", "team_rename"):
            backend._api_cache.set(("team_info", "T1"), {"ok": True, "team": {"domain": "a"}})
            backend._api_cache.set(("team_info", "T2"), {"ok": True, "team": {"domain": "b"}})
            backend._generic_wrapper({"event": {"type": event_type}})
            assert backend._api_cache.get(("team_info", "T1")) is None
            assert backend._api_cache.get(("team_info", "T2")) is None

        # message subtypes via _handle_message (channel_purpose and channel_name)
        backend.bot_identifier = SlackPerson(client, userid="U_BOT")
        backend.callback_message = MagicMock()
        for subtype in ("channel_purpose", "channel_name"):
            backend._api_cache.set(("conversations_info", "C012AB3CD"), _channel_info_ok())
            backend._handle_message(client, {"channel": "C012AB3CD", "subtype": subtype, "user": "U_BOT", "text": "x"})
            assert backend._api_cache.get(("conversations_info", "C012AB3CD")) is None

    def test_manual_invalidation_and_clear_api(self):
        backend = SlackBackend(_make_config())
        backend._api_cache.set(("conversations_info", "C1"), {"ok": True})
        backend._api_cache.set(("conversations_info", "C2"), {"ok": True})
        backend._api_cache.set(("team_info", "T1"), {"ok": True})
        backend._api_cache.set(("team_info", "T2"), {"ok": True})
        backend._api_cache.set(("users_info", "U1"), {"ok": True})

        backend.invalidate_api_cache("conversations_info", "C1")
        assert backend._api_cache.get(("conversations_info", "C1")) is None
        assert backend._api_cache.get(("conversations_info", "C2")) == {"ok": True}

        backend.invalidate_api_cache("team_info")
        assert backend._api_cache.get(("team_info", "T1")) is None
        assert backend._api_cache.get(("team_info", "T2")) is None
        assert backend._api_cache.get(("users_info", "U1")) == {"ok": True}

        backend.clear_api_cache()
        assert backend._api_cache.get(("conversations_info", "C2")) is None
        assert backend._api_cache.get(("users_info", "U1")) is None

    def test_non_ok_responses_are_not_cached(self):
        client = self._make_cached_client()
        client.users_info.return_value = {"ok": False, "error": "user_not_found"}

        p1 = SlackPerson(client, userid="U99999999")
        assert p1.username == ""
        assert p1.username == ""
        assert client.users_info.call_count == 1

        p2 = SlackPerson(client, userid="U99999999")
        assert p2.username == ""
        assert client.users_info.call_count == 2

    def test_configure_webclient_attaches_cache_and_rate_limit_retry_handler(self):
        backend = SlackBackend(_make_config())
        assert DEFAULT_CACHE_MAXSIZE == 4096
        assert backend.cache_ttl == DEFAULT_CACHE_TTL
        assert backend.cache_maxsize == 4096
        assert backend.rate_limit_retries == 3

        webclient = backend._configure_webclient(WebClient(token="xoxb-test-token"))
        assert webclient._errbot_cache is backend._api_cache
        assert any(isinstance(h, ConnectionErrorRetryHandler) for h in webclient.retry_handlers)
        rate_handlers = [h for h in webclient.retry_handlers if isinstance(h, RateLimitErrorRetryHandler)]
        assert len(rate_handlers) == 1
        assert rate_handlers[0].max_retry_count == 3

        # Calling twice does not duplicate the handler
        backend._configure_webclient(webclient)
        assert sum(isinstance(h, RateLimitErrorRetryHandler) for h in webclient.retry_handlers) == 1

    def test_configure_webclient_respects_custom_options_and_disable(self):
        backend = SlackBackend(_make_config(cache_ttl=0, cache_maxsize=2048, rate_limit_retries=0))
        webclient = backend._configure_webclient(WebClient(token="xoxb-test-token"))
        assert webclient._errbot_cache.ttl == 0
        assert webclient._errbot_cache.maxsize == 2048
        assert not any(isinstance(h, RateLimitErrorRetryHandler) for h in webclient.retry_handlers)

    def test_none_config_options_fall_back_to_defaults(self):
        backend = SlackBackend(_make_config(cache_ttl=None, cache_maxsize=None, rate_limit_retries=None))
        assert backend.cache_ttl == DEFAULT_CACHE_TTL
        assert backend.cache_maxsize == DEFAULT_CACHE_MAXSIZE
        assert backend.rate_limit_retries == 3

    def test_lazy_person_retries_after_transient_exception(self):
        client = self._make_cached_client()
        attempts = {"count": 0}

        def flaky_users_info(user):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RuntimeError("transient network failure")
            return _user_info_ok(user_id=user, display_name="recovered")

        client.users_info.side_effect = flaky_users_info
        client.team_info.return_value = {"ok": True, "team": {"domain": "example"}}

        person = SlackPerson(client, userid="U12345678")
        try:
            _ = person.username
            raise AssertionError("Expected RuntimeError on first attempt")
        except RuntimeError:
            pass

        assert person.username == "recovered"
        assert attempts["count"] == 2

    def test_channel_rename_and_clear_sync_lru_helper_caches(self):
        backend = SlackBackend(_make_config())
        client = self._make_cached_client()
        backend._api_cache = client._errbot_cache
        backend.slack_web = client

        channel_state = {"name": "general"}
        client.conversations_info.side_effect = lambda channel: _channel_info_ok(
            channel_id=channel, name=channel_state["name"]
        )
        client.conversations_open.return_value = {"ok": True, "channel": {"id": "D012AB3CD"}}

        assert backend.channelid_to_channelname("C012AB3CD") == "general"
        assert backend.get_im_channel("U012AB3CD") == "D012AB3CD"

        channel_state["name"] = "renamed-general"
        backend._generic_wrapper(
            {"event": {"type": "channel_rename", "channel": {"id": "C012AB3CD", "name": "renamed-general"}}}
        )
        assert backend.channelid_to_channelname("C012AB3CD") == "renamed-general"

        channel_state["name"] = "manual-general"
        backend.invalidate_api_cache("conversations_info", "C012AB3CD")
        assert backend.channelid_to_channelname("C012AB3CD") == "manual-general"

        client.conversations_open.return_value = {"ok": True, "channel": {"id": "D99999999"}}
        backend.clear_api_cache()
        assert backend.get_im_channel("U012AB3CD") == "D99999999"

    def test_rtm_handle_open_configures_webclient(self):
        backend = SlackBackend(_make_config())
        rtm_client = MagicMock()
        rtm_client.web_client = WebClient(token="xoxb-test-token")

        backend._rtm_handle_open(rtm_client, {"self": {"id": "UBOT12345"}})
        assert backend.slack_web is rtm_client.web_client
        assert rtm_client.web_client._errbot_cache is backend._api_cache
        assert any(isinstance(h, RateLimitErrorRetryHandler) for h in rtm_client.web_client.retry_handlers)
        assert backend.bot_identifier.userid == "UBOT12345"


class TestLargeRoomHttpSimulation:
    def test_1200_user_room_lazy_loading_cache_and_429_retry(self):
        user_ids = [f"U{i:06d}" for i in range(1200)]
        counts = Counter()
        injected_429 = False
        lock = threading.Lock()

        class MockSlackHandler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def _read_params(self):
                parsed = urlparse(self.path)
                params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
                content_length = int(self.headers.get("Content-Length", 0))
                if content_length:
                    raw = self.rfile.read(content_length).decode("utf-8")
                    if "application/json" in self.headers.get("Content-Type", ""):
                        params.update(json.loads(raw))
                    else:
                        params.update({k: v[0] for k, v in parse_qs(raw).items()})
                return parsed.path.removeprefix("/api/"), params

            def _send_json(self, status, payload, extra_headers=None):
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                if extra_headers:
                    for key, value in extra_headers.items():
                        self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                nonlocal injected_429
                method, params = self._read_params()
                with lock:
                    counts[method] += 1
                    should_429 = False
                    if method == "users.info" and not injected_429:
                        injected_429 = True
                        should_429 = True

                if should_429:
                    self._send_json(429, {"ok": False, "error": "ratelimited"}, {"Retry-After": "1"})
                    return

                if method == "conversations.info":
                    self._send_json(200, _channel_info_ok(channel_id=params.get("channel", "C012AB3CD")))
                elif method == "conversations.members":
                    cursor = params.get("cursor", "")
                    if not cursor:
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "members": user_ids[:1000],
                                "response_metadata": {"next_cursor": "page2"},
                            },
                        )
                    else:
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "members": user_ids[1000:],
                                "response_metadata": {"next_cursor": ""},
                            },
                        )
                elif method == "users.info":
                    uid = params["user"]
                    self._send_json(200, _user_info_ok(user_id=uid, display_name=uid.lower()))
                elif method == "team.info":
                    self._send_json(200, {"ok": True, "team": {"domain": "example"}})
                else:
                    self._send_json(404, {"ok": False, "error": f"unknown_method:{method}"})

            do_GET = do_POST

        server = ThreadingHTTPServer(("127.0.0.1", 0), MockSlackHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        try:
            backend = SlackBackend(_make_config())
            client = backend._configure_webclient(
                WebClient(token="xoxb-test-token", base_url=f"http://127.0.0.1:{port}/api/")
            )
            room = SlackRoom(webclient=client, channelid="C012AB3CD", bot=backend)

            # Pass 1a: cold room.occupants with lazy SlackPerson
            t0 = time.monotonic()
            occupants = room.occupants
            t1 = time.monotonic()
            assert len(occupants) == 1200
            pass1a_counts = dict(counts)
            assert pass1a_counts == {"conversations.info": 1, "conversations.members": 2}

            # Pass 1b: read .username on all 1,200 occupants (triggers 1 injected HTTP 429 retry)
            names = [occ.username for occ in occupants]
            t2 = time.monotonic()
            assert len(names) == 1200
            assert names[0] == "u000000"
            assert names[-1] == "u001199"
            pass1b_counts = dict(counts)
            assert pass1b_counts == {
                "conversations.info": 1,
                "conversations.members": 2,
                "users.info": 1201,
                "team.info": 1,
            }

            # Verify cached entries store plain dicts (not SlackResponse wrappers with _client/headers)
            assert type(backend._api_cache.get(("conversations_info", "C012AB3CD"))) is dict
            assert type(backend._api_cache.get(("users_info", "U000000"))) is dict
            assert type(backend._api_cache.get(("team_info", "T012AB3C4"))) is dict

            # Pass 2: warm cache with DEFAULT_CACHE_MAXSIZE = 4096 (no LRU thrashing)
            with lock:
                counts.clear()
            t3 = time.monotonic()
            occupants2 = room.occupants
            names2 = [occ.username for occ in occupants2]
            t4 = time.monotonic()
            assert len(names2) == 1200
            assert names2[0] == "u000000"
            pass2_counts = dict(counts)
            assert pass2_counts == {"conversations.members": 2}

            print(
                f"\n1200-user HTTP simulation:"
                f"\n  Pass 1a (cold occupants, lazy): {t1 - t0:.2f}s -> {pass1a_counts}"
                f"\n  Pass 1b (+ read all usernames, 1x429): {t2 - t1:.2f}s -> {pass1b_counts}"
                f"\n  Pass 2  (warm occupants + all usernames): {t4 - t3:.2f}s -> {pass2_counts}"
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
