"""One read-only Morgan status probe through configured Codex HTTPS proxy."""

import json
import os
import subprocess
import sys
from urllib import request
from urllib.parse import urlsplit

AUTHORITY = "uif-shared-authority.uif-black-brook-8df3.workers.dev"
URL = "https://" + AUTHORITY + "/v1/status"
SECRET_KEYS = ("UIF_MORGAN_ACCESS_CLIENT_ID", "UIF_MORGAN_ACCESS_CLIENT_SECRET")
MAX_RESPONSE = 16384
TIMEOUT = 4
RESPONSE_METADATA = b"\n__UIF_STATUS_METADATA__\n"


class StatusUnavailable(RuntimeError):
    """Safe, redacted status error."""


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate response field")
        result[key] = value
    return result


def _observe_authenticated():
    """Existing authenticated readback; trusted in-process callers only."""
    placeholders = tuple(os.environ.get(key) for key in SECRET_KEYS)
    if any(type(value) is not str or not 0 < len(value) <= 1024 or
           any(not 33 <= ord(char) <= 126 for char in value) for value in placeholders):
        raise StatusUnavailable("Morgan Cloud Access network secret bindings unavailable")
    proxy = request.getproxies().get("https")
    try:
        settings = urlsplit(proxy or "")
        valid = (settings.scheme in {"http", "https"} and settings.hostname
                 and (settings.port is None or 0 < settings.port <= 65535)
                 and settings.username is None and settings.password is None
                 and not settings.query and not settings.fragment
                 and settings.path in ("", "/"))
    except ValueError:
        valid = False
    if not valid or request.proxy_bypass(AUTHORITY):
        raise StatusUnavailable("configured HTTPS proxy required for Morgan Cloud status")

    headers = (
        f"CF-Access-Client-Id: {placeholders[0]}\n"
        f"CF-Access-Client-Secret: {placeholders[1]}\n"
    ).encode("ascii")
    child_env = os.environ.copy()
    for key in (*SECRET_KEYS, "SSLKEYLOGFILE", "QLOGDIR"):
        child_env.pop(key, None)

    # Ignore curlrc, use the validated inherited proxy, and never follow redirects.
    command = [
        "curl", "-q", "--silent", "--proxy", proxy, "--noproxy", "",
        "--proto", "=https", "--max-redirs", "0",
        "--connect-timeout", str(TIMEOUT), "--max-time", str(TIMEOUT),
        "--max-filesize", str(MAX_RESPONSE),
        "--header", "Accept: application/json", "--header", "@-",
        "--write-out", RESPONSE_METADATA.decode("ascii")
        + "%{http_code}\n%{content_type}\n%{ssl_verify_result}",
        URL,
    ]
    try:
        response = subprocess.run(
            command, input=headers, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=child_env, timeout=TIMEOUT + 1, check=True,
        )
        raw, separator, metadata = response.stdout.rpartition(RESPONSE_METADATA)
        status, content_type, tls_result = metadata.split(b"\n")
        if (not separator or status != b"200" or tls_result != b"0" or
                content_type.partition(b";")[0].strip().lower() != b"application/json"):
            raise StatusUnavailable("Morgan Cloud authenticated status unavailable")
        if len(raw) > MAX_RESPONSE:
            raise StatusUnavailable("Morgan Cloud status response exceeded its bound")
        result = json.loads(raw, object_pairs_hook=_unique_pairs)
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
        raise StatusUnavailable("Morgan Cloud authenticated status unavailable") from None
    if (type(result) is not dict or result.get("role") != "morgan" or
            type(result.get("stopped")) is not bool or
            type(result.get("coordinator_epoch")) is not int or result["coordinator_epoch"] <= 0):
        raise StatusUnavailable("Morgan Cloud status identity or response shape not verified")
    return result


def observe():
    result = _observe_authenticated()
    return {key: result[key] for key in ("role", "stopped", "coordinator_epoch")}


def begin_identity_readback(expected):
    """Optional in-process renewal readback; standalone CLI stays redacted."""
    from uif.service_identity_readback import begin_same_role_readback
    return begin_same_role_readback(expected, role="morgan", observe=_observe_authenticated)


def main():
    if len(sys.argv) != 1:
        return 2
    try:
        print(json.dumps(observe(), sort_keys=True))
    except StatusUnavailable as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
