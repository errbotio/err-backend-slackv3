import re
import threading
import time
from collections import OrderedDict

DEFAULT_CACHE_TTL = 300.0
DEFAULT_CACHE_MAXSIZE = 4096
_MISSING = object()

USER_IS_BOT_HELPTEXT = (
    "Connected to Slack using a bot account, which cannot manage "
    "channels itself (you must invite the bot to channels instead, "
    "it will auto-accept) nor invite people.\n\n"
    "If you need this functionality, you will have to create a "
    "regular user account and connect Errbot using that account. "
    "For this, you will also need to generate a user token at "
    "https://api.slack.com/web."
)

# The Slack client automatically turns a channel name into a clickable
# link if you prefix it with a #. Other clients receive this link as a
# token matching this regex.
SLACK_CLIENT_CHANNEL_HYPERLINK = re.compile(r"^<#(?P<id>([CG])[0-9A-Z]+)>$")

COLORS = {
    "red": "#FF0000",
    "green": "#008000",
    "yellow": "#FFA500",
    "blue": "#0000FF",
    "white": "#FFFFFF",
    "cyan": "#00FFFF",
}


class SlackAPIResponseError(RuntimeError):
    """Slack API returned a non-OK response"""

    def __init__(self, *args, error="", **kwargs):
        """
        :param error:
            The 'error' key from the API response data
        """
        self.error = error
        super().__init__(*args, **kwargs)


class TTLCache:
    """Thread-safe bounded LRU cache with per-entry TTL expiration."""

    def __init__(self, maxsize: int = DEFAULT_CACHE_MAXSIZE, ttl: float = DEFAULT_CACHE_TTL, clock=time.monotonic):
        self.maxsize = maxsize
        self.ttl = ttl
        self._clock = clock
        self._lock = threading.Lock()
        self._data: OrderedDict = OrderedDict()

    def get(self, key, default=None):
        if self.ttl <= 0 or self.maxsize <= 0:
            return default
        with self._lock:
            entry = self._data.get(key, _MISSING)
            if entry is _MISSING:
                return default
            expires_at, value = entry
            if self._clock() >= expires_at:
                del self._data[key]
                return default
            self._data.move_to_end(key)
            return value

    def set(self, key, value) -> None:
        if self.ttl <= 0 or self.maxsize <= 0:
            return
        with self._lock:
            self._data[key] = (self._clock() + self.ttl, value)
            self._data.move_to_end(key)
            while len(self._data) > self.maxsize:
                self._data.popitem(last=False)

    def invalidate(self, key) -> None:
        with self._lock:
            self._data.pop(key, None)

    def invalidate_prefix(self, prefix) -> None:
        with self._lock:
            keys_to_remove = [k for k in self._data if isinstance(k, tuple) and k and k[0] == prefix]
            for key in keys_to_remove:
                del self._data[key]

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


def get_webclient_cache(webclient) -> TTLCache | None:
    """Return the shared TTLCache attached to a Slack WebClient, if present."""
    cache = getattr(webclient, "_errbot_cache", None)
    return cache if isinstance(cache, TTLCache) else None


def extract_response_data(response):
    """Return the plain dict payload from a SlackResponse, avoiding client/header retention."""
    data = getattr(response, "data", None)
    return data if isinstance(data, dict) else response
