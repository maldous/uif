"""Release an explicitly enrolled negative Author original, never launch work."""
from dataclasses import asdict
from pathlib import Path

from .effect_authority import AuthorityIdentity, Completion, ReleaseReceipt, ReleaseRequest, _release_reply, pinned_sha
from .handoff_store import Hold, digest, require, wire
from .stokowski_cloudflare.native_composition import _retain_handoff_original
from .stokowski_cloudflare.remote_authority import AuthorityUnavailable, UnixAuthorityTransport, _mutation_body

_RELEASE = '/v1/ordinary/delivery/stopped-author/release'
_ORIGINAL = _RELEASE + '-original'


def bind_native_stopped_author_release(*, transport, identity, journal_root,
                                      installation_sha256, observe_disposition):
    """One effect and same-original readback, only from the enrolled Native owner.

    The caller supplies the protected stopped disposition reader, never a
    proposed Completion from an RPC client. Authority independently verifies
    the retained Control receipt and exact request before each release.
    """
    realm = pinned_sha(installation_sha256)
    require(type(transport) is UnixAuthorityTransport and type(identity) is AuthorityIdentity
            and isinstance(journal_root, Path) and journal_root.is_absolute()
            and '..' not in journal_root.parts and callable(observe_disposition),
            'stopped_author_native_release_binding')

    def verify_realm():
        status = transport.request('/v1/status')
        require(type(status) is dict and status.get('role') == 'native'
                and status.get('installation_sha256') == status.get('commissioned_sha256') == realm
                and all(status.get(k) == v for k, v in asdict(identity).items()),
                'stopped_author_native_release_realm')

    def release():
        verify_realm()
        value = observe_disposition()
        require(type(value) is Completion and value.accepted is False
                and value.fence.owner_session == identity.session_id,
                'stopped_author_native_release_disposition')
        request = ReleaseRequest(identity, value, digest({'release': asdict(value)}))
        body = _mutation_body(request)

        def observe():
            raw = transport.request(_ORIGINAL, body, allow_absent=True)
            verify_realm()
            if raw is None:
                return None
            require(type(raw) is dict and set(raw) == {'request_id', 'request_kind',
                    'request_sha256', 'completion'} and wire(raw['completion']) == wire(asdict(value)),
                    'stopped_author_native_release_receipt')
            return _release_reply(request, ReleaseReceipt(raw['request_kind'], raw['request_id'],
                                                          raw['request_sha256'], value))

        observed = observe()
        if observed is not None:
            return observed
        require(observe_disposition() == value, 'stopped_author_native_release_changed')
        # Read-only failures here are definitive pre-send failures. Do not
        # strand an intent unless the next step is the actual submission.
        verify_realm()
        retained = _retain_handoff_original(journal_root, request.request_id + '.stopped-author-release',
            wire({'installation_sha256': realm, 'release': body}), 16384)
        if retained.created:
            try:
                transport.request(_RELEASE, body)
            except (AuthorityUnavailable, OSError):
                pass  # A lost reply is not permission to send again.
        observed = observe()
        if observed is None:
            raise Hold('stopped_author_native_release_unconfirmed')
        return observed

    return release
