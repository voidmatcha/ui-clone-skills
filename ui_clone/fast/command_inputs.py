"""Shared input checks for standalone commands."""

from urllib.parse import urlsplit


def validate_url(value: str) -> str:
    """Permit live HTTP sites, including local implementation servers."""
    try:
        url = urlsplit(value)
        valid = url.scheme in {"http", "https"} and url.hostname and url.port != 0
        if not valid or url.username is not None or url.password is not None:
            raise ValueError
    except ValueError as exc:
        raise ValueError("Use an http(s) URL with a host and no embedded credentials") from exc
    return value
