Developers Guide
========================================================================

Here you will find information related to developing the slackv3 backend.

Errbot uses external libraries for most backends, which may offer additional
functionality not exposed by Errbot in a generic, backend-agnostic fashion.

It is possible to access the underlying client used by the backend you are
using in order to provide functionality that isn't otherwise available.
Additionally, interacting directly with the bot internals gives you the freedom
to control Errbot in highly specific ways that may not be officially supported.

.. warning::

    The following instructions describe how to interface directly with the underlying bot object and clients of backends.
    We offer no guarantees that these internal APIs are stable or that a given backend will continue to use a given client in the future.
    The following information is provided **as-is** without any official support.
    We can give **no** guarantees about API stability on the topics described below.


Getting to the bot object
------------------------------------------------------------------------

From within a plugin, you may access `self._bot` in order to get to the instance of the currently running bot class.
For example, with the Telegram backend this would be an instance of :class:`~errbot.backends.telegram.TelegramBackend`:

.. code-block:: python

    >>> type(self._bot)
    <class 'errbot.backends.TelegramBackend'>

To find out what methods each bot backend has, you can take a look at the documentation of the various backends in the :mod:`errbot.backends` package.

Plugins may use the `self._bot` object to offer tailored, backend-specific functionality on specific backends.
To determine which backend is being used, a plugin can inspect the `self._bot.mode` property.
The following table lists all the values for `mode` for the official backends:

============================================  ==========
Backend                                       Mode value
============================================  ==========
:class:`~errbot.backends.irc`                 irc
:class:`~errbot.backends.slackv3`             slackv3
:class:`~errbot.backends.telegram_messenger`  telegram
:class:`~errbot.backends.test`                test
:class:`~errbot.backends.text`                text
:class:`~errbot.backends.xmpp`                xmpp
============================================  ==========

Here's an example of using a backend-specific feature. In Slack, emoji reactions can be added to messages the bot
receives using the `add_reaction` and `remove_reaction` methods. For example, you could add an hourglass to messages
that will take a long time to reply fully to.

.. code-block:: python

    from errbot import BotPlugin, botcmd

    class PluginExample(BotPlugin):
        @botcmd
        def longcompute(self, mess, args):
            if self._bot.mode == "slack":
                self._bot.add_reaction(mess, "hourglass")
            else:
                yield "Finding the answer..."

            time.sleep(10)

            yield "The answer is: 42"
            if self._bot.mode == "slack":
                self._bot.remove_reaction(mess, "hourglass")


Detecting Edited Messages
------------------------------------------------------------------------

When a Slack user edits an existing message (without Slack auto-expanding a link attachment),
Slack emits a ``message_changed`` event and the backend dispatches it again to plugins.
``slackv3`` sets ``msg.extras["is_edit"]`` to ``True`` on edited messages (``False`` on new
messages), and attaches the raw Slack payload under ``msg.extras["slack_event"]``.

Using ``msg.extras.get("is_edit")`` is safe across all Errbot backends (returning ``None`` on
backends that do not set it):

.. code-block:: python

    import re
    from errbot import BotPlugin, re_botcmd


    class TicketPlugin(BotPlugin):
        @re_botcmd(pattern=r"ticket #(\d+)", prefixed=False)
        def show_ticket(self, msg, match):
            # Skip edited messages to avoid duplicate replies
            if msg.extras.get("is_edit"):
                return
            return f"Details for ticket #{match.group(1)}..."

If a plugin needs to compare the edited text against the previous message, inspect
``msg.extras["slack_event"].get("previous_message")``:

.. code-block:: python

    if msg.extras.get("is_edit"):
        prev_text = msg.extras.get("slack_event", {}).get("previous_message", {}).get("text", "")
        if prev_text == msg.body:
            return


API Cache and Plugin Behavior
------------------------------------------------------------------------

The ``slackv3`` backend shares a thread-safe LRU TTL cache across ``SlackPerson``, ``SlackRoom``,
and ``SlackRoomOccupant`` lookups and attaches ``slack_sdk``'s ``RateLimitErrorRetryHandler`` to the
``WebClient``.

Effects on Plugins
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

- **Direct ``self._bot.slack_web`` calls bypass the cache:** Plugins calling Slack Web API methods
  directly (for example, ``self._bot.slack_web.users_info(...)``) always receive fresh responses
  from Slack, while still benefiting automatically from HTTP ``429`` retries.
- **Lazy ``SlackPerson`` metadata loading:** ``userid``, ``aclattr``, ``person``, and ``channelid``
  require no API calls. User profile fields (``username``, ``nick``, ``fullname``, ``email``, and
  ``domain``) are fetched lazily on first property access and served from the shared cache when
  available.
- **Metadata staleness window:** External changes made directly in Slack may lag up to ``cache_ttl``
  seconds (default ``300.0``) if the corresponding Slack event is not subscribed. Set
  ``BOT_IDENTITY["cache_ttl"] = 0`` to disable caching.
- **Blocking on HTTP ``429``:** With ``rate_limit_retries > 0`` (default ``3``), ``slack_sdk``
  sleeps synchronously on the calling thread for ``Retry-After`` seconds and retries instead of
  immediately raising ``SlackApiError``. Plugins that want to fail fast on rate limits can set
  ``BOT_IDENTITY["rate_limit_retries"] = 0``.

Manually Invalidating the Cache
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Plugins that know a cached Slack object has changed can invalidate a single entry, an entire
namespace, or the full cache via ``self._bot``:

.. code-block:: python

    # Invalidate a single channel, user, or bot entry
    self._bot.invalidate_api_cache("conversations_info", channel_id)
    self._bot.invalidate_api_cache("users_info", user_id)
    self._bot.invalidate_api_cache("bots_info", bot_id)

    # Invalidate all entries in a namespace (for example, team_info)
    self._bot.invalidate_api_cache("team_info")

    # Clear the entire API cache (including channel name and IM channel lookup caches)
    self._bot.clear_api_cache()

Invalidating ``conversations_info`` (manually or via Slack channel events) also clears the backend's
``channelid_to_channelname`` and ``channelname_to_channelid`` caches so renamed channels resolve
immediately. You can also force a fresh lookup on an existing ``SlackPerson`` instance by calling
``person._cache_user_info(refresh=True)`` or ``person._cache_channel_info(refresh=True)``.


Getting to the underlying client library
------------------------------------------------------------------------

Most of the backends use a third-party library in order to connect to their respective network.
These libraries often support additional features which Errbot doesn't expose in a generic
way so you may wish to make use of these in order to access advanced functionality.

Backends set their own attribute(s) to point to the underlying libraries' client instance(s).
The following table lists these attributes for the official backends, along with the library used by the backend:


============================================  ===============================  ====================================================
Backend                                       Library                          Attribute(s)
============================================  ===============================  ====================================================
:class:`~errbot.backends.irc`                 `irc`_                           ``self._bot.conn`` ``self._bot.conn.connection``
:class:`~errbot.backends.slackv3`             `slacksdk`_, `slackeventsapi`_   ``self._bot.slack_web``
:class:`~errbot.backends.telegram_messenger`  `telegram-python-bot`_           ``self._bot.telegram``
:class:`~errbot.backends.xmpp`                `slixmpp`_                       ``self._bot.conn``
============================================  ===============================  ====================================================

.. _irc: https://pypi.org/project/irc/
.. _`telegram-python-bot`: https://pypi.org/project/python-telegram-bot
.. _slacksdk: https://slack.dev/python-slack-sdk/
.. _slackeventsapi: https://github.com/slackapi/python-slack-events-api
.. _slixmpp: https://pypi.org/project/slixmpp


Using Slack Bookmarks
------------------------------------------------------------------------

Slack's channel bookmark endpoints are available directly on the underlying
``slack_sdk.WebClient`` exposed at ``self._bot.slack_web``:

- ``bookmarks_add(channel_id=..., title=..., type="link", link=..., emoji=...)``
- ``bookmarks_list(channel_id=...)``
- ``bookmarks_edit(bookmark_id=..., channel_id=..., title=..., link=..., emoji=...)``
- ``bookmarks_remove(bookmark_id=..., channel_id=...)``

Your Slack app must have the ``bookmarks:read`` and/or ``bookmarks:write`` bot
OAuth scopes, and the bot must be a member of the target channel.

.. code-block:: python

    from errbot import BotPlugin, botcmd


    class BookmarkPlugin(BotPlugin):
        @botcmd
        def add_bookmark(self, msg, args):
            """Add a link bookmark to the current channel."""
            if self._bot.mode != "slackv3":
                return "Bookmarks are only supported on Slack."

            channel_id = msg.to.id if msg.is_group else msg.frm.channelid
            resp = self._bot.slack_web.bookmarks_add(
                channel_id=channel_id,
                title="Errbot Docs",
                type="link",
                link="https://errbot.readthedocs.io/",
            )
            bookmark_id = resp["bookmark"]["id"]
            return f"Added bookmark `{bookmark_id}`."

        @botcmd
        def list_bookmarks(self, msg, args):
            """List bookmarks in the current channel."""
            if self._bot.mode != "slackv3":
                return "Bookmarks are only supported on Slack."

            channel_id = msg.to.id if msg.is_group else msg.frm.channelid
            resp = self._bot.slack_web.bookmarks_list(channel_id=channel_id)
            bookmarks = resp.get("bookmarks", [])
            if not bookmarks:
                return "No bookmarks found."
            return "\n".join(f"- {b['title']}: {b.get('link', '')}" for b in bookmarks)
