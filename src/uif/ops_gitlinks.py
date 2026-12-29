"""Validation for private operations evidence links."""

import re
from collections.abc import Collection
from urllib.parse import unquote, urlsplit

_HOST = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?")
_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}/[A-Za-z0-9_.-]{1,100}")


def repository_name(value: str) -> str:
    if (not isinstance(value, str) or not _REPOSITORY.fullmatch(value)
            or value.rpartition("/")[2] in {".", ".."}):
        raise ValueError("Expected an explicit GitHub owner and repository")
    return value


def evidence_link(value: object, hosts: Collection[str], *, prefix: str = "/") -> str | None:
    if (not isinstance(value, str) or len(value) > 1024 or not value.isascii()
            or any(ord(char) <= 32 or ord(char) == 127 for char in value) or "\\" in value):
        return None
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    host = parts.hostname
    if (parts.scheme != "https" or not host or not _HOST.fullmatch(host) or host not in hosts
            or parts.netloc != host or "?" in value or "#" in value):
        return None
    path = parts.path or "/"
    decoded = unquote(path)
    if (not path.startswith(prefix) or path.startswith("//")
            or any(part in {".", ".."} for part in decoded.split("/"))
            or decoded.count("/") != path.count("/")
            or any(char.isspace() or ord(char) < 32 or char in "\\%\x7f" for char in decoded)):
        return None
    return value
