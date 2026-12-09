"""Normalize a local Twitch streamer preference (no requests)."""

import re
from urllib.parse import urlsplit


_LOGIN = re.compile(r"[a-z0-9_]{1,25}", re.ASCII)
_HOSTS = {"twitch.tv", "www.twitch.tv", "m.twitch.tv"}


def normalize_preferred_streamer(value: object) -> str | None:
    """Return the channel login, an empty preference, or None for malformed input."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value:
        return ""
    # urlsplit strips ASCII controls; reject them before normalizing.
    if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value):
        return None
    value = value.lower()
    if _LOGIN.fullmatch(value):
        return value
    if value.startswith("@"):
        return value[1:] if _LOGIN.fullmatch(value[1:]) else None
    if "://" not in value:
        value = "https://" + value
    try:
        url = urlsplit(value)
        if url.scheme not in {"http", "https"} or url.netloc not in _HOSTS:
            return None
    except ValueError:
        return None
    login = url.path.removeprefix("/").removesuffix("/")
    return login if _LOGIN.fullmatch(login) else None
