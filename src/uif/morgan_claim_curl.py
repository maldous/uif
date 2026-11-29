"""Managed HTTPS composition for the existing Morgan claim journal seam."""

import json
import os
import re
import subprocess
from urllib import request
from urllib.parse import urlsplit

from .handoff_store import Hold, decode
from .morgan_claim import launch_journaled_claim, reconcile_claim

_AUTHORITY = "uif-shared-authority.uif-black-brook-8df3.workers.dev"
_CLAIM = "/v1/claim"
_OBSERVE = "/v1/claim/observe"
_DISPATCH = "/v1/morgan/dispatch/read"
_KEYS = ("UIF_MORGAN_ACCESS_CLIENT_ID", "UIF_MORGAN_ACCESS_CLIENT_SECRET")
_LIMIT = 16384
_TIMEOUT = 4
_METADATA = b"\n__UIF_CLAIM_METADATA__\n"


def reconcile_managed_claim(claim, attempt_id, *, reserve_original):
    """Use the enrolled managed route with the admitting caller's journal.

    The caller supplies the exact admitted claim and granted attempt. Its
    existing journal must implement reconcile_claim's exclusive durable
    reservation contract. This function never selects an issue or opens a
    journal. The result is an original receipt, subject to current fencing.
    """
    return reconcile_claim(claim, attempt_id, reserve_original=reserve_original,
                           exchange=_managed_exchange())


def launch_managed_claim(dispatch_id, *, first=False):
    """Use the fixed Morgan Access route and the authority's retained dispatch."""
    return launch_journaled_claim(dispatch_id, first=first, exchange=_managed_exchange())


def _managed_exchange():
    placeholders = tuple(os.environ.get(key, "") for key in _KEYS)
    if not all(re.fullmatch(r"[!-~]{1,1024}", value) for value in placeholders):
        raise Hold("morgan_claim_bindings_unavailable")
    proxy = request.getproxies().get("https", "")
    try:
        endpoint = urlsplit(proxy)
        valid = (
            endpoint.scheme in {"http", "https"} and endpoint.hostname
            and (endpoint.port is None or 0 < endpoint.port <= 65535)
            and endpoint.username is None and endpoint.password is None
            and endpoint.path in ("", "/") and not endpoint.query and not endpoint.fragment
        )
    except ValueError:
        valid = False
    if not valid or request.proxy_bypass(_AUTHORITY):
        raise Hold("morgan_claim_managed_proxy_required")

    env = os.environ.copy()
    for key in (*_KEYS, "SSLKEYLOGFILE", "QLOGDIR"):
        env.pop(key, None)

    def exchange(path, body):
        if path not in (_CLAIM, _OBSERVE, _DISPATCH) or len(body) > _LIMIT:
            raise Hold("morgan_claim_wire_scope")
        # curl's quoted config escapes match this ASCII subset. Keep the
        # credentials and canonical request bytes on stdin, outside argv.
        config = (
            "header = " + json.dumps("CF-Access-Client-Id: " + placeholders[0]) + "\n"
            "header = " + json.dumps("CF-Access-Client-Secret: " + placeholders[1]) + "\n"
            "data-binary = " + json.dumps(body.decode("ascii")) + "\n"
        ).encode("ascii")
        command = [
            "curl", "-q", "--config", "-", "--silent", "--proxy", proxy, "--noproxy", "",
            "--proto", "=https", "--max-redirs", "0",
            "--connect-timeout", str(_TIMEOUT), "--max-time", str(_TIMEOUT),
            "--max-filesize", str(_LIMIT),
            "--header", "Accept: application/json", "--header", "Content-Type: application/json",
            "--write-out", _METADATA.decode("ascii")
            + "%{http_code}\n%{content_type}\n%{ssl_verify_result}",
            "https://" + _AUTHORITY + path,
        ]
        try:
            completed = subprocess.run(
                command, input=config, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env=env, timeout=_TIMEOUT + 1, check=True,
            )
            raw, separator, metadata = completed.stdout.rpartition(_METADATA)
            status, content_type, tls_result = metadata.split(b"\n")
            if (not separator or tls_result != b"0" or
                    content_type.partition(b";")[0].strip().lower() != b"application/json"):
                raise ValueError()
            result = decode(raw, limit=_LIMIT)
            if status == b"200":
                return result
            if (path == _OBSERVE and status == b"404"
                    and result == {"error": "original_claim_not_found"}):
                return None
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        raise OSError("morgan_claim_exchange_unverified") from None

    return exchange
