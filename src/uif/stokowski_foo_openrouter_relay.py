"""Bridge the existing isolated Foo child to the enrolled OpenRouter relay.

Only assembly and frame transport live here. The protected deployment
supplies the authenticated current child identity and an existing per-original
AuthorRelay. This code never enrolls a credential or starts a child.
"""
import json
import os
from pathlib import Path
import re
import socket
import time

from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from .stokowski_cloudflare.ordinary_role_listener import open_enrolled_listener
from .stokowski_openrouter_author_listener import (
    ListenerError, _MAGIC, _MAX_REPLY, _MAX_REQUEST, _PEER, _decode_pairs,
    _invalid_constant, _read_exact, _receipt, _remaining,
)
from .stokowski_openrouter_author_relay import AuthorRelay


_ROOT = Path("/run/uif-ordinary-author-relay")


def serve_isolated_author_relay(*, invocation, relay, child_uid, child_gid, read_current_peer,
                                expected_model, ready, max_requests, timeout):
    """Expose the exact socket expected by the installed private child unit.

    The site owns a root-custodied invocation directory. Only the
    provisioned child gets a socket ACL, and requests still need kernel peer
    credentials matching the enrolled supervisor's current readback. The
    caller may bind-mount the inode read-only without giving the child the
    parent directory or provider credential.
    """
    if (os.getuid() != 0 or os.geteuid() != 0
            or type(invocation) is not str or re.fullmatch(r"[a-f0-9]{32}", invocation) is None
            or type(relay) is not AuthorRelay or not callable(ready) or not callable(read_current_peer)
            or type(child_uid) is not int or child_uid <= 0
            or type(child_gid) is not int or child_gid <= 0
            or type(max_requests) is not int or not 1 <= max_requests <= 16
            or type(timeout) is not int or not 1 <= timeout <= 90
            or type(expected_model) is not str or not expected_model):
        raise ListenerError("Invalid enrolled Foo Author relay material")
    journal = relay._journal
    if (journal.binding["original"]["invocation"], journal.offer.model, journal.binding["max_requests"]) != (
            invocation, expected_model, max_requests):
        raise ListenerError("Relay journal differs from the enrolled child original")
    directory = _ROOT / invocation
    endpoint = OwnerEndpoint(directory / "peer.sock", 0)

    # Validate custody before creating any receipt. open_enrolled_listener
    # checks exact ancestry, owner, socket mode and named peer ACL.
    with open_enrolled_listener(endpoint=endpoint, group_id=os.getegid(), backlog=1,
                                approved_peer_uid=child_uid) as listener:
        _receipt(directory, 0)
        deadline = time.monotonic() + timeout
        ready(endpoint.path)  # schedules the already reserved child; never waits for its exit
        listener.settimeout(_remaining(deadline))
        peer, _ = listener.accept()
        with peer:
            actual = _PEER.unpack(peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, _PEER.size))

            def current():
                return (actual[0] > 0 and actual[1:] == (child_uid, child_gid)
                        and read_current_peer() == actual)

            if not current():
                raise ListenerError("Isolated Author child does not match its enrolled peer")
            for ordinal in range(1, max_requests + 1):
                peer.settimeout(_remaining(deadline))
                first = peer.recv(1)
                if not first:
                    return ordinal - 1
                (size,) = _MAGIC.unpack(first + _read_exact(peer, _MAGIC.size - 1, deadline))
                if not 0 < size <= _MAX_REQUEST:
                    raise ListenerError("Author frame exceeds its bound")
                message = json.loads(
                    _read_exact(peer, size, deadline).decode("utf-8"), object_pairs_hook=_decode_pairs,
                    parse_constant=_invalid_constant)
                if (type(message) is not dict or set(message) != {"purpose", "request"}
                        or message["purpose"] not in ("main", "auxiliary")
                        or type(message["request"]) is not dict
                        or message["request"].get("model") != expected_model or not current()):
                    raise ListenerError("Author frame differs from its verified original or peer")
                _receipt(directory, ordinal)
                output = relay.completion(message["request"], purpose=message["purpose"])
                if type(output) is not bytes or not 0 < len(output) <= _MAX_REPLY or not current():
                    raise ListenerError("Author frame output or exact peer no longer verified")
                peer.settimeout(_remaining(deadline))
                peer.sendall(_MAGIC.pack(len(output)) + output)
            return max_requests
