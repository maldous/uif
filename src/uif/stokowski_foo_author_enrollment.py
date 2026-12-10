"""Build Native Author startup ports from an independently pinned owner manifest.

The enrolled owner supplies the manifest bytes and pin through its existing
protected site. No record is written and no approval or provider credential is
issued here. The typed callbacks are still supplied by the pinned site, not
selected by paths or code references in the manifest.
"""
from hashlib import sha256
import json
from hmac import compare_digest

from .quota_handoff import SHA
from .stokowski_foo_author_roster_site import (
    FooAuthorSenderPorts, build_enrolled_foo_author_roster_ports, compose_foo_author_sender_ports,
)
from .stokowski_dynamic_roster import ProviderEnrollment
from .stokowski_foo_author_runtime import FooPreparedAuthorReservation

_SCHEMA = "uif.foo-native-author-enrollment/1"
_SCOPE = ("workspace_id", "project_id", "repository")
_SENDER = ("provider", "client", "client_build_sha256", "account_sha256",
           "credential_epoch_sha256")


def _unique(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("Duplicate Author enrollment field")
        out[key] = value
    return out


def _pin(value):
    return type(value) is str and SHA.fullmatch(value) is not None


def _label(value):
    return type(value) is str and bool(value) and len(value) <= 180 and value == value.strip()


def render_foo_author_enrollment(*, installation_sha256, release_sha256, senders):
    """Render the exact existing sender set for independent owner selection.

    This is a source artifact, not enrollment or approval. The owner must pin
    these bytes separately before bind_pinned_foo_author_site consumes them.
    No callback, catalogue or account reader is invoked during rendering.
    """
    if not all(_pin(pin) for pin in (installation_sha256, release_sha256)):
        raise ValueError("Expected the selected installation and release")
    compose_foo_author_sender_ports(senders)
    if len(senders) > 32:
        raise ValueError("Too many protected Author senders")
    first = senders[0].enrollment
    scope = {key: getattr(first, key) for key in _SCOPE}
    if not all(_label(value) for value in scope.values()):
        raise ValueError("Expected an exact Author scope")
    rows = []
    for sender in senders:
        enrolled = sender.enrollment
        if any(getattr(enrolled, key) != value for key, value in scope.items()):
            raise ValueError("Author senders have different protected scopes")
        row = {key: getattr(enrolled, key) for key in _SENDER}
        if not all(_label(row[key]) for key in _SENDER[:2]):
            raise ValueError("Invalid enrolled Author provider or client")
        rows.append({**row, "role": "author"})
    return json.dumps({
        "schema": _SCHEMA, "installation_sha256": installation_sha256,
        "release_sha256": release_sha256, "scope": scope, "senders": rows,
    }, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def bind_pinned_foo_author_site(*, manifest, manifest_sha256, installation_sha256,
                               release_sha256, read_control_decision, observe_workspace,
                               senders, prepared_author=None, continue_dispatch=None, normal_delivery_ready=None, normal_delivery_restore=None, read_retained_control_decision=None, read_reclaimed_admission=None, observe_retained_workspace=None):
    """Return the outer site's build_author_ports callback without starting it."""
    if (type(manifest) is not bytes or not 0 < len(manifest) <= 65536
            or not all(_pin(pin) for pin in
                       (manifest_sha256, installation_sha256, release_sha256))
            or not compare_digest(manifest_sha256, sha256(manifest).hexdigest())):
        raise ValueError("Author enrollment does not match the independently selected manifest")
    try:
        record = json.loads(manifest.decode("utf-8"), object_pairs_hook=_unique)
    except (UnicodeError, ValueError, RecursionError):
        raise ValueError("Invalid Author enrollment manifest") from None
    if (type(record) is not dict or set(record) != {
            "schema", "installation_sha256", "release_sha256", "scope", "senders"}
            or (record["schema"], record["installation_sha256"], record["release_sha256"])
               != (_SCHEMA, installation_sha256, release_sha256)):
        raise ValueError("Author enrollment differs from the selected installation or release")
    scope = record["scope"]
    if (type(scope) is not dict or set(scope) != set(_SCOPE)
            or not all(_label(scope[key]) for key in _SCOPE)
            or scope["repository"] != "maldous/uif" or type(record["senders"]) is not list
            or not 0 < len(record["senders"]) <= 32
            or type(senders) is not tuple or len(senders) != len(record["senders"])
            or not callable(read_control_decision) or not callable(observe_workspace)):
        raise ValueError("Expected exact protected Author scope, readers and sender set")
    expected = set()
    for row in record["senders"]:
        if (type(row) is not dict or set(row) != {*_SENDER, "role"}
                or row["role"] != "author" or not all(_label(row[k]) for k in _SENDER[:2])
                or not all(_pin(row[k]) for k in _SENDER[2:])):
            raise ValueError("Author manifest sender lacks an exact role, account or epoch")
        binding = tuple(row[k] for k in _SENDER)
        if binding in expected:
            raise ValueError("Duplicate Author manifest sender")
        expected.add(binding)
    for port in senders:
        if (type(port) is not FooAuthorSenderPorts or type(port.enrollment) is not ProviderEnrollment
                or port.enrollment.roles != frozenset({"author"})
                or any(getattr(port.enrollment, k) != scope[k] for k in _SCOPE)
                or not callable(port.prepare_release) or not callable(port.read_terminal_route)):
            raise ValueError("Author sender does not belong to the selected protected scope")
        binding = tuple(getattr(port.enrollment, k) for k in _SENDER)
        if not all(type(value) is str for value in binding) or binding not in expected:
            raise ValueError("Author sender not listed in the independently selected manifest")
        expected.remove(binding)

    if prepared_author is not None and (
        type(prepared_author) is not FooPreparedAuthorReservation
        or not callable(prepared_author.reserve)
        or not any(prepared_author.enrollment == sender.enrollment for sender in senders)
        or (prepared_author.enrollment.provider, prepared_author.enrollment.client)
           != ("openai-responses", "responses")
    ):
        raise ValueError("Prepared Author owner must be present in the selected Responses enrollment")

    def build_author_ports(*, composition, orchestration, publication):
        # The existing runtime binder independently validates the exact Native
        # authority socket and the existing owner verifies the actual route scope.
        return build_enrolled_foo_author_roster_ports(
            composition=composition, installation_sha256=installation_sha256,
            release_sha256=release_sha256, read_control_decision=read_control_decision,
            observe_workspace=observe_workspace, senders=senders,
            **({"prepared_author": prepared_author} if prepared_author is not None else {}),
            **({"continue_dispatch": continue_dispatch} if continue_dispatch is not None else {}),
            **({"normal_delivery_ready": normal_delivery_ready} if normal_delivery_ready is not None else {}),
            **({"normal_delivery_restore": normal_delivery_restore} if normal_delivery_restore is not None else {}),
            **({"read_retained_control_decision": read_retained_control_decision} if read_retained_control_decision is not None else {}),
        **({"read_reclaimed_admission": read_reclaimed_admission} if read_reclaimed_admission is not None else {}),
        **({"observe_retained_workspace": observe_retained_workspace} if observe_retained_workspace is not None else {}),
        )

    return build_author_ports
