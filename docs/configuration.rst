Configuration
========================================================================

It is simple to configure errbot to use the slackv3 backend, however care must be taken when creating your
bot tokens and applying the correct information to errbot's configuration file.

.. note::
   The use of the Real-time messaging protocol is not recommended by Slack and they urge people to
   move to the Event based protocol. https://api.slack.com/changelog/2021-10-rtm-start-to-stop

To select this backend, set `BACKEND = 'SlackV3'`.

Connection Methods
------------------------------------------------------------------------

Slack's OAuth and API architecture has evolved and caused some confusion.  No matter which OAuth bot token you're using or the API architecture in your environment, slackv3 will support it.

The backend will automatically detect which token and architecture you have and start listening for Slack events in the right way:

 - Legacy tokens (OAuthv1) with Real Time Messaging (RTM) API
 - Current token (OAuthv2) with Event API using the Event Subscriptions and Request URL.
 - Current token (Oauthv2) with Event API using the Socket-mode client.

Legacy tokens (OAuthv1) with Real Time Messaging (RTM) API
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

When the following oauth scopes are detected, the RTM protocol will be used.  These scopes are automatically present when using a legacy token.

.. code::

    "apps"
    "bot"
    "bot:basic"
    "client"
    "files:write:user"
    "identify"
    "post"
    "read"

- Current token (OAuthv2) with Event API using the Event Subscriptions and Request URL.
- Current token (OAuthv2) with Event API using the Socket-mode client.

Backend Installation
------------------------------------------------------------------------

These instructions are for errbot running inside a Python virtual environment.  You will need to adapt these steps to your own errbot instance setup.
The virtual environment is created in `/opt/errbot/virtualenv` and errbot initialised in `/opt/errbot`.  The extra backend directory is in `/opt/errbot/backend`.

1. Create the errbot virtual environment

.. code::

    mkdir -p /opt/errbot/backend
    python3 -m venv /opt/errbot/virtualenv

2. Install and initialise errbot. `See here for details <https://errbot.readthedocs.io/en/latest/user_guide/setup.html>`_

.. code::

    source /opt/errbot/virtualenv/bin/activate
    pip install errbot
    cd /opt/errbot
    errbot --init

3. Configure the slackv3 backend in ``/opt/errbot/config.py``:

.. code:: python

    BACKEND = "SlackV3"
    # Only required if running from a cloned directory without `pip install`:
    # BOT_EXTRA_BACKEND_DIR = "/opt/errbot/backend/err-backend-slackv3"

4. Clone ``err-backend-slackv3`` into the backend directory and install the package and its dependencies:

.. code:: bash

    cd /opt/errbot/backend
    git clone https://github.com/errbotio/err-backend-slackv3
    # Or, to get a specific release, use `--branch <release-tag>`, e.g.:
    # git clone --depth 1 --branch v0.3.2 https://github.com/errbotio/err-backend-slackv3
    cd err-backend-slackv3
    pip install .

5. Configure the slack bot token, signing secret (Events API with Request URLs) and/or app token (Events API with Socket-mode).  Located in `/opt/errbot/config.py`

.. code::

    BOT_IDENTITY = {
        'token': 'xoxb-...',
        'signing_secret': "<hexadecimal value>",
        'app_token': "xapp-..."
    }


Setting up Slack application
------------------------------------------------------------------------

Legacy token with RTM
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

This was the original method for connecting a bot to Slack.  Create a bot token, configure errbot with it and start using Slack.
Pay attention when reading `real time messaging <https://github.com/slackapi/python-slack-sdk/blob/main/docs-src/real_time_messaging.rst>`_ explaining how to create a "classic slack application".  Slack does not allow Legacy bot tokens to use the Events API.

Current token with Events Request URLs
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

This is by far the most complex method of having errbot communicate with Slack.  The architecture involves server to client communication over HTTP.  This means the Slack server must be able to reach errbot's `/slack/events` endpoint via the internet using a valid SSL connection.
How to set up such an architecture is outside the scope of this readme and is left as an exercise for the reader.  Read `slack events api document <https://github.com/slackapi/python-slack-events-api>`_ for details on how to configure the Slack app and request URL.

Current token with Events Socket-mode client
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Create a current bot token, enable socket mode.  Configure errbot to use the bot and app tokens and start using Slack.
Read `socket-mode <https://github.com/slackapi/python-slack-sdk/blob/main/docs-src/socket-mode/index.rst>`_ for instructions on setting up Socket-mode.

Ensure the bot is also subscribed to the following events:

- `file_created`
- `file_public`
- `message.channels`
- `message.groups`
- `message.im`

API Caching and Rate-Limit Retry
------------------------------------------------------------------------

``slackv3`` caches repeated read-only Slack Web API lookups (``conversations.info``, ``users.info``,
``bots.info``, and ``team.info``) in an in-memory, thread-safe LRU TTL cache and attaches
``slack_sdk``'s ``RateLimitErrorRetryHandler`` to automatically retry HTTP ``429`` responses using
Slack's ``Retry-After`` header.

You can tune or disable these behaviors with optional keys in ``BOT_IDENTITY``:

.. code-block:: python

    BOT_IDENTITY = {
        "token": "xoxb-...",
        "signing_secret": "<hexadecimal value>",
        "app_token": "xapp-...",
        # Optional caching & retry tuning (defaults shown):
        "cache_ttl": 300.0,       # Seconds to keep cached responses (0 disables caching)
        "cache_maxsize": 4096,    # Maximum number of cached API responses (LRU eviction)
        "rate_limit_retries": 3,  # Max automatic retries on HTTP 429 (0 disables retries)
    }

Memory Estimates for ``cache_maxsize``
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Each cached Slack API response dictionary uses roughly 1–3 KB of Python memory depending on workspace
and user profile size. Total memory is bounded by both ``cache_maxsize`` (oldest entries are evicted
when full) and ``cache_ttl``:

- ``4096`` entries (default): ~4–12 MB
- ``10000`` entries: ~10–30 MB
- ``50000`` entries: ~50–150 MB

Event-Driven Cache Invalidation
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Channel metadata changes made by the bot (``room.topic =``, ``room.purpose =``, ``room.join()``,
``room.leave()``, and ``room.destroy()``) invalidate the corresponding cache entry immediately.

For changes made directly in Slack, the backend automatically invalidates affected cache entries if the
Slack app is subscribed to these optional events:

- ``channel_rename``, ``group_rename``
- ``channel_archive``, ``channel_unarchive``, ``channel_deleted``
- ``group_archive``, ``group_unarchive``, ``group_deleted``
- ``user_change``
- ``team_domain_change``, ``team_rename``

Message subtypes for channel topic, purpose, name, and archive updates (``channel_topic``,
``channel_purpose``, ``channel_name``, ``channel_archive``, ``channel_unarchive``, and their
``group_*`` equivalents) also invalidate the channel entry automatically. If an event is not
subscribed, ``cache_ttl`` serves as an automatic fallback.


Bot Admins
------------------------------------------------------------------------
Slack changed the way users are uniquely identified from display name ``@some_name`` to user id ``Uxxxxxx``. Errbot configuration will need to be updated before administrators can be correctly identified against the ACL sets.

The UserID is in plain text format. It can be found in the the Slack full profile page or using the ``!whoami`` command (``person`` field).

Because BOT_ADMINS is defined as plain text User IDs, they can not be used to send notifications. The mention format ``<@Uxxxxx>`` must be used in the BOT_ADMINS_NOTIFICATIONS configuration setting for errbot to initiate message to bot administrators.
