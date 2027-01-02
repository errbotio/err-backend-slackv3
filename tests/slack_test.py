import concurrent.futures
import io
import json
import logging
import os
import sys
import threading
import unittest
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from tempfile import mkdtemp
from urllib.parse import parse_qs, urlparse

from errbot.backends.base import STREAM_ERROR, STREAM_SUCCESSFULLY_TRANSFERED, Card, Message, Stream
from errbot.bootstrap import bot_config_defaults
from mock import MagicMock
from slack_sdk.web import WebClient

from slackv3.person import SlackPerson
from slackv3.room import SlackRoom, SlackRoomOccupant

log = logging.getLogger(__name__)

try:
    import slackv3 as slack

    class MockedSlackBackend(slack.SlackBackend):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.test_msgs = []
            self.bot_identifier = MagicMock()
            self.bot_identifier.userid.return_value = "ULxxzzz00"
            self.slack_web = MagicMock()

        def callback_message(self, msg):
            self.test_msgs.append(msg)

        def find_user(self, user):
            m = MagicMock()
            m.name = user
            m.channelid = "C123456"
            return m

except SystemExit:
    log.exception("Can't import backends.slack for testing")


USER_INFO_OK = json.loads(
    """
    {
        "ok": true,
        "user": {
            "id": "W012A3CDE",
            "team_id": "T012AB3C4",
            "name": "spengler",
            "deleted": false,
            "color": "9f69e7",
            "real_name": "Egon Spengler",
            "tz": "America/Los_Angeles",
            "tz_label": "Pacific Daylight Time",
            "tz_offset": -25200,
            "profile": {
                "avatar_hash": "ge3b51ca72de",
                "status_text": "Print is dead",
                "status_emoji": ":books:",
                "real_name": "Egon Spengler",
                "display_name": "spengler",
                "real_name_normalized": "Egon Spengler",
                "display_name_normalized": "spengler",
                "email": "spengler@ghostbusters.example.com",
                "image_original": "https://.../avatar/e3b51ca72dee4ef87916ae2b9240df50.jpg",
                "image_24": "https://.../avatar/e3b51ca72dee4ef87916ae2b9240df50.jpg",
                "image_32": "https://.../avatar/e3b51ca72dee4ef87916ae2b9240df50.jpg",
                "image_48": "https://.../avatar/e3b51ca72dee4ef87916ae2b9240df50.jpg",
                "image_72": "https://.../avatar/e3b51ca72dee4ef87916ae2b9240df50.jpg",
                "image_192": "https://.../avatar/e3b51ca72dee4ef87916ae2b9240df50.jpg",
                "image_512": "https://.../avatar/e3b51ca72dee4ef87916ae2b9240df50.jpg",
                "team": "T012AB3C4"
            },
            "is_admin": true,
            "is_owner": false,
            "is_primary_owner": false,
            "is_restricted": false,
            "is_ultra_restricted": false,
            "is_bot": false,
            "updated": 1502138686,
            "is_app_user": false,
            "has_2fa": false
        }
    }
"""
)

CONVERSATION_INFO_PUBLIC_OK = json.loads(
    """
    {
        "ok": true,
        "channel": {
            "id": "C012AB3CD",
            "name": "general",
            "is_channel": true,
            "is_group": false,
            "is_im": false,
            "created": 1449252889,
            "creator": "W012A3BCD",
            "is_archived": false,
            "is_general": true,
            "unlinked": 0,
            "name_normalized": "general",
            "is_read_only": false,
            "is_shared": false,
            "parent_conversation": null,
            "is_ext_shared": false,
            "is_org_shared": false,
            "pending_shared": [],
            "is_pending_ext_shared": false,
            "is_member": true,
            "is_private": false,
            "is_mpim": false,
            "last_read": "1502126650.228446",
            "topic": {
                "value": "For public discussion of generalities",
                "creator": "W012A3BCD",
                "last_set": 1449709364
            },
            "purpose": {
                "value": "This part of the workspace is for fun. Make fun here.",
                "creator": "W012A3BCD",
                "last_set": 1449709364
            },
            "previous_names": [
                "specifics",
                "abstractions",
                "etc"
            ],
            "locale": "en-US"
        }
    }
"""
)

CHANNEL_INFO_DIRECT_1TO1_OK = json.loads(
    """
{
    "ok": true,
    "channel": {
        "id": "C012AB3CD",
        "created": 1507235627,
        "is_im": true,
        "is_org_shared": false,
        "user": "U27FFLNF4",
        "last_read": "1513718191.000038",
        "latest": {
            "type": "message",
            "user": "U5R3PALPN",
            "text": "Psssst!",
            "ts": "1513718191.000038"
        },
        "unread_count": 0,
        "unread_count_display": 0,
        "is_open": true,
        "locale": "en-US",
        "priority": 0.043016851216706
    }
}
"""
)

CONVERSATION_OPEN_OK = json.loads(
    """
{
    "ok": true,
    "channel": {
        "id": "C012AB3CD"
    }
}
"""
)

MOCKED_PERSON = MagicMock(userid="123456")

EXAMPLE_MESSAGE = Message(
    body="Here's a message for you",
    to=MOCKED_PERSON,
    parent=Message(
        body="Here's a message for you",
        to="C012AB3CD",
    ),
)

# https://api.slack.com/methods/chat.postMessage#examples
SUCCESSFUL_MESSAGE_RESPONSE = json.loads(
    """
{
    "ok": true,
    "channel": "C012AB3CD",
    "ts": "1503435956.000247",
    "message": {
        "text": "Here's a message for you",
        "username": "ecto1",
        "bot_id": "B123456",
        "type": "message",
        "subtype": "bot_message",
        "ts": "1503435956.000247"
    }
}
    """
)


EXAMPLE_EPHEMERAL_MESSAGE = Message(
    body="Here's a message for you",
    to=MOCKED_PERSON,
    extras={
        "ephemeral": True,
    },
)

# https://api.slack.com/methods/chat.postEphemeral#examples
SUCCESSFUL_EPHEMERAL_MESSAGE_RESPONSE = json.loads(
    """
{
    "ok": true,
    "message_ts": "1502210682.580145"
}
    """
)

EXAMPLE_UPDATE_MESSAGE = Message(
    body="Here's a message for you",
    to=MOCKED_PERSON,
    extras={
        "ts": ["1401383885.000061"],
    },
)

# https://api.slack.com/methods/chat.postEphemeral#examples
SUCCESSFUL_UPDATE_MESSAGE_RESPONSE = json.loads(
    """
{
    "ok": true,
    "channel": "C024BE91L",
    "ts": "1502210682.580145",
    "text": "Updated text you carefully authored",
    "message": {
        "text": "Updated text you carefully authored",
        "user": "U34567890"
    }
}
    """
)


class SlackTests(unittest.TestCase):
    def setUp(self):
        # make up a config.
        tempdir = mkdtemp()
        # reset the config every time
        sys.modules.pop("errbot.config-template", None)
        __import__("errbot.config-template")
        config = sys.modules["errbot.config-template"]
        bot_config_defaults(config)
        config.BOT_DATA_DIR = tempdir
        config.BOT_LOG_FILE = os.path.join(tempdir, "log.txt")
        config.BOT_EXTRA_PLUGIN_DIR = []
        config.BOT_LOG_LEVEL = logging.DEBUG
        config.BOT_IDENTITY = {"username": "err@localhost", "token": "___"}
        config.BOT_ASYNC = False
        config.BOT_PREFIX = "!"
        config.CHATROOM_FN = "blah"

        self.slack = MockedSlackBackend(config)

    def testBotMessageWithAttachments(self):
        attachment = {
            "title": "sometitle",
            "id": 1,
            "fallback": " *Host:* host-01",
            "color": "daa038",
            "fields": [{"title": "Metric", "value": "1", "short": True}],
            "title_link": "https://xx.com",
        }
        bot_id = "B04HMXXXX"
        bot_msg = {
            "channel": "C0XXXXY6P",
            "icons": {"emoji": ":warning:", "image_64": "https://xx.com/26a0.png"},
            "ts": "1444416645.000641",
            "type": "message",
            "text": "",
            "bot_id": bot_id,
            "username": "riemann",
            "subtype": "bot_message",
            "attachments": [attachment],
        }
        mocked_webclient = MagicMock()
        mocked_webclient.conversations_info.return_value = CONVERSATION_INFO_PUBLIC_OK

        self.slack._handle_message(mocked_webclient, bot_msg)
        msg = self.slack.test_msgs.pop()

        self.assertEqual(msg.extras["attachments"], [attachment])

    def testSlackEventObjectAddedToExtras(self):
        bot_id = "B04HMXXXX"
        bot_msg = {
            "channel": "C0XXXXY6P",
            "icons": {"emoji": ":warning:", "image_64": "https://xx.com/26a0.png"},
            "ts": "1444416645.000641",
            "type": "message",
            "text": "",
            "bot_id": bot_id,
            "username": "riemann",
            "subtype": "bot_message",
        }

        self.slack._handle_message(MagicMock(), bot_msg)
        msg = self.slack.test_msgs.pop()

        self.assertEqual(msg.extras["slack_event"], bot_msg)

    def testPrepareMessageBody(self):
        test_body = """
        hey, this is some code:
            ```
            foobar
            ```
        """
        parts = self.slack.prepare_message_body(test_body, 10000)
        assert parts == [test_body]

        test_body = """this block is unclosed: ``` foobar """
        parts = self.slack.prepare_message_body(test_body, 10000)
        assert parts == [test_body + "\n```\n"]

        test_body = """``` foobar """
        parts = self.slack.prepare_message_body(test_body, 10000)
        assert parts == [test_body + "\n```\n"]

        test_body = """closed ``` foobar ``` not closed ```"""
        # ---------------------------------^ 21st char
        parts = self.slack.prepare_message_body(test_body, 21)
        assert len(parts) == 2
        assert parts[0].count("```") == 2
        assert parts[0].endswith("```")
        assert parts[1].count("```") == 2
        assert parts[1].endswith("```\n")

    def test_extract_identifiers(self):
        extract_from = self.slack.extract_identifiers_from_string

        self.assertEqual(extract_from("<@U12345>"), (None, "U12345", None, None))

        self.assertEqual(extract_from("<@B12345>"), (None, "B12345", None, None))

        self.assertEqual(extract_from("<#C12345>"), (None, None, None, "C12345"))

        self.assertEqual(extract_from("<#G12345>"), (None, None, None, "G12345"))

        self.assertEqual(extract_from("<#D12345>"), (None, None, None, "D12345"))

        self.assertEqual(extract_from("@person"), ("person", None, None, None))

        self.assertEqual(extract_from("#general/someuser"), ("someuser", None, "general", None))

        self.assertEqual(extract_from("#general"), (None, None, "general", None))

        with self.assertRaises(ValueError):
            extract_from("<@U12345|UName>")

        with self.assertRaises(ValueError):
            extract_from("")

        with self.assertRaises(ValueError):
            extract_from("general")

        with self.assertRaises(ValueError):
            extract_from("<>")

        with self.assertRaises(ValueError):
            extract_from("<C12345>")

        with self.assertRaises(ValueError):
            extract_from("<@I12345>")

    def test_build_identifier(self):
        self.slack.slack_web = MagicMock()
        self.slack.slack_web.conversations_info.return_value = CONVERSATION_INFO_PUBLIC_OK
        self.slack.slack_web.users_info.return_value = USER_INFO_OK
        self.slack.slack_web.conversations_open.return_value = CONVERSATION_OPEN_OK

        build_from = self.slack.build_identifier

        def check_person(person, expected_uid, expected_cid):
            return person.userid == expected_uid and person.channelid == expected_cid

        assert build_from("<#C0XXXXY6P>").name == "general"
        assert check_person(build_from("<@W012A3CDE>"), "W012A3CDE", "C012AB3CD")

        # FIXME: These tests require self.slack.auth to be mocked, but mocking this object
        #        causes an infinite loop.
        # ~ assert check_person(build_from("@spengler"), "W012A3CDE", "C012AB3CD")
        # ~ assert build_from("#general").name == "general"

        # ~ self.assertEqual(
        # ~ build_from("#general/spengler"),
        # ~ slack.SlackRoomOccupant(None, "W012A3CDE", "C012AB3CD", self.slack),
        # ~ )

    def test_uri_sanitization(self):
        sanitize = self.slack.sanitize_uris

        self.assertEqual(
            sanitize("The email is <mailto:test@example.org|test@example.org>."),
            "The email is test@example.org.",
        )

        self.assertEqual(
            sanitize("Pretty URL Testing: <http://example.org|example.org> with more text"),
            "Pretty URL Testing: example.org with more text",
        )

        self.assertEqual(sanitize("URL <http://example.org>"), "URL http://example.org")

        self.assertEqual(
            sanitize("Normal &lt;text&gt; that shouldn't be affected"),
            "Normal &lt;text&gt; that shouldn't be affected",
        )

        self.assertEqual(
            sanitize(
                "Multiple uris <mailto:test@example.org|test@example.org>, "
                "<mailto:other@example.org|other@example.org> and "
                "<http://www.example.org>, <https://example.com> and "
                "<http://subdomain.example.org|subdomain.example.org>."
            ),
            "Multiple uris test@example.org, other@example.org and "
            "http://www.example.org, https://example.com and subdomain.example.org.",
        )

    def test_slack_markdown_link_preprocessor(self):
        convert = self.slack.md.convert
        self.assertEqual(
            "This is <http://example.com/|a link>.",
            convert("This is [a link](http://example.com/)."),
        )
        self.assertEqual(
            "This is <https://example.com/|a link> and <mailto:me@comp.org|an email address>.",
            convert("This is [a link](https://example.com/) and [an email address](mailto:me@comp.org)."),
        )
        self.assertEqual(
            "This is <http://example.com/|a link> and a manual URL: https://example.com/.",
            convert("This is [a link](http://example.com/) and a manual URL: https://example.com/."),
        )
        self.assertEqual(
            "<http://example.com/|This is a link>",
            convert("[This is a link](http://example.com/)"),
        )
        self.assertEqual(
            "This is http://example.com/image.png.",
            convert("This is ![an image](http://example.com/image.png)."),
        )
        self.assertEqual(
            "This is [some text] then <http://example.com|a link>",
            convert("This is [some text] then [a link](http://example.com)"),
        )

    def test_mention_processing(self):
        self.slack.slack_web.conversations_info.return_value = CHANNEL_INFO_DIRECT_1TO1_OK
        self.slack.slack_web.conversations_open.return_value = CHANNEL_INFO_DIRECT_1TO1_OK

        mentions = self.slack.process_mentions

        self.assertEqual(
            mentions("<@U1><@U2><@U3>"),
            (
                "<@U1><@U2><@U3>",
                [
                    self.slack.build_identifier("<@U1>"),
                    self.slack.build_identifier("<@U2>"),
                    self.slack.build_identifier("<@U3>"),
                ],
            ),
        )

        self.assertEqual(
            mentions("Is <@U12345>: here?"),
            ("Is <@U12345>: here?", [self.slack.build_identifier("<@U12345>")]),
        )

        self.assertEqual(
            mentions("<@U12345> told me about @a and <@U56789> told me about @b"),
            (
                "<@U12345> told me about @a and <@U56789> told me about @b",
                [
                    self.slack.build_identifier("<@U12345>"),
                    self.slack.build_identifier("<@U56789>"),
                ],
            ),
        )

        self.assertEqual(
            mentions("!these!<@UABCDE>!mentions! will !still!<@UFGHIJ>!work!"),
            (
                "!these!<@UABCDE>!mentions! will !still!<@UFGHIJ>!work!",
                [
                    self.slack.build_identifier("<@UABCDE>"),
                    self.slack.build_identifier("<@UFGHIJ>"),
                ],
            ),
        )

    def test_send_message(self):
        self.slack.slack_web = MagicMock()
        self.slack.slack_web.chat_postMessage.return_value = SUCCESSFUL_MESSAGE_RESPONSE

        # Mock an empty plugin manager (we're not testing plugins here)
        mocked_plugin_manager = MagicMock()
        mocked_plugin_manager.get_all_active_plugins.return_value = []
        self.slack.attach_plugin_manager(mocked_plugin_manager)

        resp = self.slack.send_message(EXAMPLE_MESSAGE)

        self.assertEqual(resp.body, EXAMPLE_MESSAGE.body)
        self.assertEqual(len(resp.extras["ts"]), 1)

    def test_send_ephemeral_message(self):
        self.slack.slack_web = MagicMock()
        self.slack.slack_web.chat_postEphemeral.return_value = SUCCESSFUL_EPHEMERAL_MESSAGE_RESPONSE

        # Mock an empty plugin manager (we're not testing plugins here)
        mocked_plugin_manager = MagicMock()
        mocked_plugin_manager.get_all_active_plugins.return_value = []
        self.slack.attach_plugin_manager(mocked_plugin_manager)

        resp = self.slack.send_message(EXAMPLE_EPHEMERAL_MESSAGE)

        self.assertEqual(resp.extras["ephemeral"], True)

        # Ephemeral messages can't be updated, so should have no timestamps
        self.assertEqual(resp.extras["ts"], [])

    def test_update_message(self):
        self.slack.slack_web = MagicMock()
        self.slack.slack_web.chat_update.return_value = SUCCESSFUL_UPDATE_MESSAGE_RESPONSE

        # Mock an empty plugin manager (we're not testing plugins here)
        mocked_plugin_manager = MagicMock()
        mocked_plugin_manager.get_all_active_plugins.return_value = []
        self.slack.attach_plugin_manager(mocked_plugin_manager)

        resp = self.slack.update_message(EXAMPLE_UPDATE_MESSAGE)

        self.assertEqual(resp.body, EXAMPLE_UPDATE_MESSAGE.body)
        self.assertEqual(len(resp.extras["ts"]), 1)

    def test_slack_upload_to_room_uses_raw_channel_id(self):
        self.slack.slack_web = MagicMock()
        self.slack.slack_web.conversations_info.return_value = {
            "ok": True,
            "channel": {
                "id": "C012AB3CD",
                "name": "general",
                "topic": {"value": ""},
                "purpose": {"value": ""},
                "is_private": False,
                "is_im": False,
                "is_mpim": False,
            },
        }
        self.slack.slack_web.files_upload_v2.return_value = {"ok": True}

        room = SlackRoom(webclient=self.slack.slack_web, channelid="C012AB3CD", bot=self.slack)
        # SlackRoom.channelid is formatted as "<#C012AB3CD|general>", which Slack's files_upload_v2 rejects.
        self.assertEqual(room.channelid, "<#C012AB3CD|general>")

        stream = Stream(room, io.BytesIO(b"hello"), name="test.txt")
        self.slack._slack_upload(stream)

        self.slack.slack_web.files_upload_v2.assert_called_once_with(
            channel="C012AB3CD", filename="test.txt", file=stream
        )
        self.assertEqual(stream.status, STREAM_SUCCESSFULLY_TRANSFERED)

    def test_slack_upload_to_room_occupant(self):
        self.slack.slack_web = MagicMock()
        self.slack.slack_web.users_info.return_value = USER_INFO_OK
        self.slack.slack_web.team_info.return_value = {"ok": True, "team": {"domain": "example"}}
        self.slack.slack_web.conversations_info.return_value = {
            "ok": True,
            "channel": {
                "id": "C012AB3CD",
                "name": "general",
                "topic": {"value": ""},
                "purpose": {"value": ""},
                "is_private": False,
                "is_im": False,
                "is_mpim": False,
            },
        }
        self.slack.slack_web.files_upload_v2.return_value = {"ok": True}

        occupant = SlackRoomOccupant(self.slack.slack_web, "W012A3CDE", "C012AB3CD", bot=self.slack)
        stream = Stream(occupant, io.BytesIO(b"hello"), name="log.txt")
        self.slack._slack_upload(stream)

        self.slack.slack_web.files_upload_v2.assert_called_once_with(
            channel="C012AB3CD", filename="log.txt", file=stream
        )
        self.assertEqual(stream.status, STREAM_SUCCESSFULLY_TRANSFERED)

    def test_slack_upload_to_person_with_and_without_channelid(self):
        self.slack.get_im_channel.cache_clear()
        self.slack.slack_web = MagicMock()
        self.slack.slack_web.users_info.return_value = USER_INFO_OK
        self.slack.slack_web.team_info.return_value = {"ok": True, "team": {"domain": "example"}}
        self.slack.slack_web.conversations_info.return_value = {
            "ok": True,
            "channel": {"id": "D012AB3CD", "user": "W012A3CDE", "is_im": True, "is_mpim": False},
        }
        self.slack.slack_web.conversations_open.return_value = {"ok": True, "channel": {"id": "D99999999"}}
        self.slack.slack_web.files_upload_v2.return_value = {"ok": True}

        dm_person = SlackPerson(self.slack.slack_web, userid="W012A3CDE", channelid="D012AB3CD")
        stream_dm = Stream(dm_person, io.BytesIO(b"dm"), name="dm.txt")
        self.slack._slack_upload(stream_dm)
        self.slack.slack_web.files_upload_v2.assert_called_with(channel="D012AB3CD", filename="dm.txt", file=stream_dm)
        self.assertEqual(stream_dm.status, STREAM_SUCCESSFULLY_TRANSFERED)

        person_no_channel = SlackPerson(self.slack.slack_web, userid="W012A3CDE")
        stream_im = Stream(person_no_channel, io.BytesIO(b"im"), name="im.txt")
        self.slack._slack_upload(stream_im)
        self.slack.slack_web.files_upload_v2.assert_called_with(channel="D99999999", filename="im.txt", file=stream_im)
        self.assertEqual(stream_im.status, STREAM_SUCCESSFULLY_TRANSFERED)

    def test_slack_upload_sets_stream_error_on_exception(self):
        self.slack.get_im_channel.cache_clear()
        self.slack.slack_web = MagicMock()
        self.slack.slack_web.users_info.return_value = USER_INFO_OK
        self.slack.slack_web.team_info.return_value = {"ok": True, "team": {"domain": "example"}}
        self.slack.slack_web.conversations_open.return_value = {"ok": True, "channel": {"id": "D99999999"}}
        self.slack.slack_web.files_upload_v2.side_effect = RuntimeError("slack error")

        person_no_channel = SlackPerson(self.slack.slack_web, userid="W012A3CDE")
        stream = Stream(person_no_channel, io.BytesIO(b"fail"), name="fail.txt")
        self.slack._slack_upload(stream)
        self.assertEqual(stream.status, STREAM_ERROR)

    def test_send_stream_request_with_in_reply_to_top_level_message(self):
        self.slack.slack_web = MagicMock()
        self.slack.slack_web.conversations_info.return_value = {
            "ok": True,
            "channel": {
                "id": "C012AB3CD",
                "name": "general",
                "topic": {"value": ""},
                "purpose": {"value": ""},
                "is_private": False,
                "is_im": False,
                "is_mpim": False,
            },
        }
        self.slack.slack_web.files_upload_v2.return_value = {"ok": True}
        self.slack.thread_pool = MagicMock()

        room = SlackRoom(webclient=self.slack.slack_web, channelid="C012AB3CD", bot=self.slack)
        parent = Message("please upload", extras={"slack_event": {"channel": "C012AB3CD", "ts": "1700000000.000100"}})

        stream = self.slack.send_stream_request(room, io.BytesIO(b"report"), name="report.txt", in_reply_to=parent)
        self.slack.thread_pool.apply_async.assert_called_once_with(self.slack._slack_upload, (stream,))
        self.slack._slack_upload(stream)

        self.slack.slack_web.files_upload_v2.assert_called_once_with(
            channel="C012AB3CD",
            filename="report.txt",
            file=stream,
            thread_ts="1700000000.000100",
        )
        self.assertEqual(stream.status, STREAM_SUCCESSFULLY_TRANSFERED)

    def test_send_stream_request_with_in_reply_to_threaded_and_edited_messages(self):
        self.slack.slack_web = MagicMock()
        self.slack.slack_web.conversations_info.return_value = {
            "ok": True,
            "channel": {
                "id": "C012AB3CD",
                "name": "general",
                "topic": {"value": ""},
                "purpose": {"value": ""},
                "is_private": False,
                "is_im": False,
                "is_mpim": False,
            },
        }
        self.slack.slack_web.files_upload_v2.return_value = {"ok": True}
        self.slack.thread_pool = MagicMock()

        room = SlackRoom(webclient=self.slack.slack_web, channelid="C012AB3CD", bot=self.slack)

        # Reply to a message already inside a thread -> keeps root thread_ts
        threaded_parent = Message(
            "in thread",
            extras={
                "slack_event": {
                    "channel": "C012AB3CD",
                    "ts": "1700000000.000200",
                    "thread_ts": "1700000000.000100",
                }
            },
        )
        s1 = self.slack.send_stream_request(room, io.BytesIO(b"a"), name="a.txt", in_reply_to=threaded_parent)
        self.slack._slack_upload(s1)
        self.slack.slack_web.files_upload_v2.assert_called_with(
            channel="C012AB3CD", filename="a.txt", file=s1, thread_ts="1700000000.000100"
        )

        # Reply to an edited message (message_changed) -> uses nested message ts
        edited_parent = Message(
            "edited",
            extras={"slack_event": {"channel": "C012AB3CD", "message": {"ts": "1700000000.000300"}}},
        )
        s2 = self.slack.send_stream_request(room, io.BytesIO(b"b"), name="b.txt", in_reply_to=edited_parent)
        self.slack._slack_upload(s2)
        self.slack.slack_web.files_upload_v2.assert_called_with(
            channel="C012AB3CD", filename="b.txt", file=s2, thread_ts="1700000000.000300"
        )

    def test_send_stream_request_with_non_slack_in_reply_to_uploads_without_thread_ts(self):
        self.slack.slack_web = MagicMock()
        self.slack.slack_web.conversations_info.return_value = {
            "ok": True,
            "channel": {
                "id": "C012AB3CD",
                "name": "general",
                "topic": {"value": ""},
                "purpose": {"value": ""},
                "is_private": False,
                "is_im": False,
                "is_mpim": False,
            },
        }
        self.slack.slack_web.files_upload_v2.return_value = {"ok": True}
        self.slack.thread_pool = MagicMock()

        room = SlackRoom(webclient=self.slack.slack_web, channelid="C012AB3CD", bot=self.slack)
        non_slack_parent = Message("plain message")

        stream = self.slack.send_stream_request(
            room, io.BytesIO(b"plain"), name="plain.txt", in_reply_to=non_slack_parent
        )
        self.slack._slack_upload(stream)
        self.slack.slack_web.files_upload_v2.assert_called_once_with(
            channel="C012AB3CD", filename="plain.txt", file=stream
        )
        self.assertEqual(stream.status, STREAM_SUCCESSFULLY_TRANSFERED)

    def test_send_card_renders_markdown(self):
        self.slack.slack_web = MagicMock()
        self.slack.slack_web.conversations_info.return_value = {
            "ok": True,
            "channel": {
                "id": "C012AB3CD",
                "name": "general",
                "topic": {"value": ""},
                "purpose": {"value": ""},
                "is_private": False,
                "is_im": False,
                "is_mpim": False,
            },
        }
        room = SlackRoom(webclient=self.slack.slack_web, channelid="C012AB3CD", bot=self.slack)
        card = Card(
            summary="**Summary**",
            body="`some text` and **bold** [link](https://example.com)",
            fields=(("Code", "`inline`"), ("Link", "[docs](https://errbot.io)")),
            to=room,
        )

        self.slack.send_card(card)

        self.slack.slack_web.chat_postMessage.assert_called_once()
        kwargs = self.slack.slack_web.chat_postMessage.call_args.kwargs
        attachments = kwargs["attachments"]
        self.assertIsInstance(attachments, list)
        self.assertEqual(len(attachments), 1)
        attachment = attachments[0]
        self.assertEqual(attachment["mrkdwn_in"], ["text", "pretext", "fields"])
        self.assertEqual(attachment["pretext"], "*Summary*")
        self.assertEqual(attachment["fallback"], "**Summary**")
        self.assertEqual(attachment["text"], "`some text` and *bold* <https://example.com|link>")
        self.assertEqual(
            attachment["fields"],
            [
                {"title": "Code", "value": "`inline`", "short": True},
                {"title": "Link", "value": "<https://errbot.io|docs>", "short": True},
            ],
        )

    def test_send_card_empty_body(self):
        self.slack.slack_web = MagicMock()
        self.slack.slack_web.conversations_info.return_value = {
            "ok": True,
            "channel": {
                "id": "C012AB3CD",
                "name": "general",
                "topic": {"value": ""},
                "purpose": {"value": ""},
                "is_private": False,
                "is_im": False,
                "is_mpim": False,
            },
        }
        room = SlackRoom(webclient=self.slack.slack_web, channelid="C012AB3CD", bot=self.slack)
        card = Card(body="", to=room)

        self.slack.send_card(card)

        self.slack.slack_web.chat_postMessage.assert_called_once()
        kwargs = self.slack.slack_web.chat_postMessage.call_args.kwargs
        attachments = kwargs["attachments"]
        self.assertIsInstance(attachments, list)
        self.assertEqual(len(attachments), 1)
        attachment = attachments[0]
        self.assertEqual(attachment["mrkdwn_in"], ["text", "pretext", "fields"])
        self.assertEqual(attachment["text"], "")
        self.assertNotIn("fallback", attachment)

    def test_send_card_markdown_edge_cases(self):
        self.slack.slack_web = MagicMock()
        self.slack.slack_web.conversations_info.return_value = {
            "ok": True,
            "channel": {
                "id": "C012AB3CD",
                "name": "general",
                "topic": {"value": ""},
                "purpose": {"value": ""},
                "is_private": False,
                "is_im": False,
                "is_mpim": False,
            },
        }
        room = SlackRoom(webclient=self.slack.slack_web, channelid="C012AB3CD", bot=self.slack)
        cases = [
            ("plain text", "plain text"),
            ("foo_bar_baz", "foo_bar_baz"),
            ("<@U12345> <#C12345|general>", "<@U12345> <#C12345|general>"),
            (
                "**bold** _italic_ `code` [link](https://example.com)",
                "*bold* _italic_ `code` <https://example.com|link>",
            ),
            ("*already slack bold*", "_already slack bold_"),
            (
                "<https://example.com|Slack link>",
                "https://example.com|Slack link (https://example.com|Slack link)",
            ),
            ("```\ncode\n```", "code"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.slack.slack_web.chat_postMessage.reset_mock()
                self.slack.send_card(Card(body=raw, to=room))
                self.slack.slack_web.chat_postMessage.assert_called_once()
                kwargs = self.slack.slack_web.chat_postMessage.call_args.kwargs
                attachments = kwargs["attachments"]
                self.assertEqual(len(attachments), 1)
                self.assertEqual(attachments[0]["mrkdwn_in"], ["text", "pretext", "fields"])
                self.assertEqual(attachments[0]["text"], expected)
                self.assertEqual(attachments[0]["fallback"], expected)

    def test_send_card_none_field_value_preserved(self):
        self.slack.slack_web = MagicMock()
        self.slack.slack_web.conversations_info.return_value = {
            "ok": True,
            "channel": {
                "id": "C012AB3CD",
                "name": "general",
                "topic": {"value": ""},
                "purpose": {"value": ""},
                "is_private": False,
                "is_im": False,
                "is_mpim": False,
            },
        }
        room = SlackRoom(webclient=self.slack.slack_web, channelid="C012AB3CD", bot=self.slack)
        card = Card(
            body="Details",
            to=room,
            fields=(("Owner", None), ("Count", 0), ("Status", "**ok**")),
        )

        self.slack.send_card(card)

        self.slack.slack_web.chat_postMessage.assert_called_once()
        kwargs = self.slack.slack_web.chat_postMessage.call_args.kwargs
        attachment = kwargs["attachments"][0]
        self.assertEqual(
            attachment["fields"],
            [
                {"title": "Owner", "value": None, "short": True},
                {"title": "Count", "value": "0", "short": True},
                {"title": "Status", "value": "*ok*", "short": True},
            ],
        )

    def test_markdown_reset_prevents_footnote_and_reference_leakage(self):
        self.slack.slack_web = MagicMock()
        self.slack.slack_web.conversations_info.return_value = {
            "ok": True,
            "channel": {
                "id": "C012AB3CD",
                "name": "general",
                "topic": {"value": ""},
                "purpose": {"value": ""},
                "is_private": False,
                "is_im": False,
                "is_mpim": False,
            },
        }
        room = SlackRoom(webclient=self.slack.slack_web, channelid="C012AB3CD", bot=self.slack)

        first = Card(
            body="Hello[^1] and [secret][1]\n\n[^1]: Secret footnote\n[1]: https://secret.internal/private",
            to=room,
        )
        second = Card(body="Unrelated card referencing [foo][1]", to=room)

        self.slack.send_card(first)
        self.slack.slack_web.chat_postMessage.reset_mock()
        self.slack.send_card(second)

        kwargs = self.slack.slack_web.chat_postMessage.call_args.kwargs
        attachment = kwargs["attachments"][0]
        self.assertEqual(attachment["text"], "Unrelated card referencing [foo][1]")
        self.assertNotIn("Secret footnote", attachment["text"])
        self.assertNotIn("secret.internal", attachment["text"])

    def test_send_card_fallback_precedence_and_multipart_isolation(self):
        self.slack.slack_web = MagicMock()
        self.slack.slack_web.conversations_info.return_value = {
            "ok": True,
            "channel": {
                "id": "C012AB3CD",
                "name": "general",
                "topic": {"value": ""},
                "purpose": {"value": ""},
                "is_private": False,
                "is_im": False,
                "is_mpim": False,
            },
        }
        room = SlackRoom(webclient=self.slack.slack_web, channelid="C012AB3CD", bot=self.slack)

        cases = [
            (Card(summary="Sum", title="Title", body="Body", to=room), "Sum"),
            (Card(title="Title", body="Body", to=room), "Title"),
            (Card(body="Body text", to=room), "Body text"),
            (
                Card(body="", fields=(("Host", "web-01"), ("Owner", None), ("Status", "UP")), to=room),
                "Host: web-01, Status: UP",
            ),
            (Card(body="", link="https://example.com", to=room), "https://example.com"),
            (Card(body="", image="https://example.com/img.png", to=room), "https://example.com/img.png"),
        ]
        for card, expected_fallback in cases:
            with self.subTest(expected_fallback=expected_fallback):
                self.slack.slack_web.chat_postMessage.reset_mock()
                self.slack.send_card(card)
                attachment = self.slack.slack_web.chat_postMessage.call_args.kwargs["attachments"][0]
                self.assertEqual(attachment["fallback"], expected_fallback)

        # Multi-part card must not alias/mutate earlier attachment dicts
        self.slack.slack_web.chat_postMessage.reset_mock()
        orig_limit = self.slack.bot_config.MESSAGE_SIZE_LIMIT
        try:
            self.slack.bot_config.MESSAGE_SIZE_LIMIT = 12
            self.slack.send_card(Card(body="aaaaaaaaaa\n\nbbbbbbbbbb", to=room))
        finally:
            self.slack.bot_config.MESSAGE_SIZE_LIMIT = orig_limit

        calls = self.slack.slack_web.chat_postMessage.call_args_list
        self.assertEqual(len(calls), 2)
        att0 = calls[0].kwargs["attachments"][0]
        att1 = calls[1].kwargs["attachments"][0]
        self.assertIsNot(att0, att1)
        self.assertEqual(att0["text"].strip(), "aaaaaaaaaa")
        self.assertEqual(att0["fallback"], "aaaaaaaaaa")
        self.assertEqual(att0["footer"], " [1/2]")
        self.assertEqual(att1["text"].strip(), "bbbbbbbbbb")
        self.assertEqual(att1["fallback"], "bbbbbbbbbb")
        self.assertEqual(att1["footer"], " [2/2]")

    def test_send_card_real_webclient_emits_no_slack_sdk_warning(self):
        captured = []

        class MockSlackHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_POST(self):
                parsed = urlparse(self.path)
                clen = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(clen).decode("utf-8") if clen else ""
                if "application/json" in self.headers.get("Content-Type", ""):
                    payload = json.loads(raw)
                else:
                    payload = {k: v[0] for k, v in parse_qs(raw).items()}
                method = parsed.path.removeprefix("/api/")
                if method == "conversations.info":
                    body = json.dumps(
                        {
                            "ok": True,
                            "channel": {
                                "id": "C012AB3CD",
                                "name": "general",
                                "topic": {"value": ""},
                                "purpose": {"value": ""},
                                "is_private": False,
                                "is_im": False,
                                "is_mpim": False,
                            },
                        }
                    ).encode("utf-8")
                else:
                    captured.append((method, payload))
                    body = json.dumps({"ok": True, "ts": "123.456"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST

        server = ThreadingHTTPServer(("127.0.0.1", 0), MockSlackHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.slack.slack_web = WebClient(token="xoxb-test-token", base_url=f"http://127.0.0.1:{port}/api/")
            room = SlackRoom(webclient=self.slack.slack_web, channelid="C012AB3CD", bot=self.slack)
            card = Card(
                summary="**Deploy**",
                title="Release v1",
                body="Deployed **v1** [notes](https://example.com)",
                fields=(("Env", "prod"), ("Owner", None)),
                to=room,
            )
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                self.slack.send_card(card)

            self.assertEqual(caught, [])
            self.assertEqual(len(captured), 1)
            method, payload = captured[0]
            self.assertEqual(method, "chat.postMessage")
            wire_attachments = payload["attachments"]
            if isinstance(wire_attachments, str):
                wire_attachments = json.loads(wire_attachments)
            self.assertEqual(len(wire_attachments), 1)
            self.assertEqual(wire_attachments[0]["fallback"], "**Deploy**")
            self.assertEqual(wire_attachments[0]["pretext"], "*Deploy*")
            self.assertEqual(wire_attachments[0]["text"], "Deployed *v1* <https://example.com|notes>")
            self.assertNotIn("text", payload)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_convert_markdown_thread_safe(self):
        def worker(i):
            return self.slack._convert_markdown(f"**msg {i}** [link](https://example.com/{i})")

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(worker, range(100)))

        for i, result in enumerate(results):
            self.assertEqual(result, f"*msg {i}* <https://example.com/{i}|link>")

    def test_handle_message_sets_is_edit_extra(self):
        webclient = MagicMock()
        webclient.conversations_info.side_effect = lambda channel: {
            "ok": True,
            "channel": {**CONVERSATION_INFO_PUBLIC_OK["channel"], "id": channel},
        }
        webclient.users_info.return_value = USER_INFO_OK
        webclient.team_info.return_value = {"ok": True, "team": {"domain": "example"}}
        self.slack.slack_web = webclient
        self.slack.bot_identifier = MagicMock(userid="UBOT")
        self.slack.callback_message = MagicMock()
        self.slack.callback_mention = MagicMock()

        # Regular channel message -> is_edit is False
        normal_event = {
            "type": "message",
            "channel": "C0XXXXY6P",
            "user": "W012A3CDE",
            "text": "ticket #1234",
            "ts": "1627072090.000100",
        }
        self.slack._handle_message(webclient, normal_event)
        normal_msg = self.slack.callback_message.call_args.args[0]
        self.assertIs(normal_msg.extras["is_edit"], False)
        self.assertEqual(normal_msg.body, "ticket #1234")

        # Edited channel message -> is_edit is True (preserved on clone)
        self.slack.callback_message.reset_mock()
        edit_event = {
            "type": "message",
            "subtype": "message_changed",
            "channel": "C0XXXXY6P",
            "ts": "1627072096.001000",
            "message": {
                "type": "message",
                "user": "W012A3CDE",
                "text": "ticket #1235",
                "ts": "1627072090.000100",
            },
            "previous_message": {
                "type": "message",
                "user": "W012A3CDE",
                "text": "ticket #1234",
                "ts": "1627072090.000100",
            },
        }
        self.slack._handle_message(webclient, edit_event)
        edit_msg = self.slack.callback_message.call_args.args[0]
        self.assertIs(edit_msg.extras["is_edit"], True)
        self.assertIs(edit_msg.clone().extras["is_edit"], True)
        self.assertEqual(edit_msg.body, "ticket #1235")
        self.assertEqual(edit_msg.extras["slack_event"]["previous_message"]["text"], "ticket #1234")

        # Edited DM message -> is_edit is True
        self.slack.callback_message.reset_mock()
        dm_edit_event = {
            "type": "message",
            "subtype": "message_changed",
            "channel": "D012AB3CD",
            "ts": "1627072099.001000",
            "message": {
                "type": "message",
                "user": "W012A3CDE",
                "text": "edited dm",
                "ts": "1627072095.000100",
            },
        }
        self.slack._handle_message(webclient, dm_edit_event)
        dm_msg = self.slack.callback_message.call_args.args[0]
        self.assertIs(dm_msg.extras["is_edit"], True)
        self.assertEqual(dm_msg.body, "edited dm")

        # Link-unfurl message_changed with attachments is still ignored
        self.slack.callback_message.reset_mock()
        unfurl_event = {
            "type": "message",
            "subtype": "message_changed",
            "channel": "C0XXXXY6P",
            "ts": "1627072100.001000",
            "message": {
                "type": "message",
                "user": "W012A3CDE",
                "text": "https://example.com",
                "ts": "1627072090.000100",
                "attachments": [{"title": "Example"}],
            },
        }
        self.slack._handle_message(webclient, unfurl_event)
        self.slack.callback_message.assert_not_called()
