"""Read existing enrolled stopped-Author observations; never mint a witness."""

from dataclasses import asdict
from pathlib import Path

from .effect_authority import ObserverIdentity, pinned_sha
from .handoff_store import decode, digest, require, wire
from .quota_handoff import token
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_control_stopped_author import AuthorWorkspaceQuiescence, NativeAuthorNoStart
from .stokowski_foo_enrolled_workspace_freeze import EnrolledWriterWorkspace

_ENROLLMENT = 'uif.foo-stopped-author-enrollment/1'
_OBSERVATION = 'uif.foo-stopped-author-observation/1'


def _fields(row, keys, reason):
    require(type(row) is dict and set(row) == set(keys.split()), reason)


def _original(text):
    require(type(text) is str and text.isascii() and len(text) <= 32768,
            'foo_stopped_author_evidence_wire')
    raw = text.encode()
    row = decode(raw)
    require(wire(row) == raw, 'foo_stopped_author_evidence_wire')
    return raw, row


def bind_foo_stopped_author_evidence(*, directory, enrollment_sha256, installation_sha256,
                                    control_session, native_session):
    """Use root-protected Control-readable copies of the Authority's exact inputs."""
    require(isinstance(directory, Path) and directory.is_absolute()
            and directory != Path('/') and '..' not in directory.parts,
            'foo_stopped_author_evidence_directory')
    pin = pinned_sha(enrollment_sha256)
    installation = pinned_sha(installation_sha256)
    control_session, native_session = map(token, (control_session, native_session))

    def enrollment():
        row = protected_record(directory / 'stopped-author-enrollment.json', secret=True)
        required = {'schema', 'binding', 'evidence', 'read_sha256', 'attest_sha256'}
        require(type(row) is dict and set(row) in (required, required | {'native_release_sha256'})
                and row['schema'] == _ENROLLMENT and digest(row) == pin,
                'foo_stopped_author_evidence_enrollment')
        return row

    initial = enrollment()
    binding, pins = initial['binding'], initial['evidence']
    _fields(binding, 'installation_sha256 control_session fence scope_sha256 '
                     'admission_original_sha256 workspace_observer', 'foo_stopped_author_evidence_binding')
    _fields(pins, 'control native workspace', 'foo_stopped_author_evidence_binding')
    _fields(binding['workspace_observer'], 'observer_id session_id deployment_sha256 policy_sha256',
            'foo_stopped_author_evidence_observer')
    observer = ObserverIdentity(**binding['workspace_observer'])
    original_pin = pinned_sha(binding['admission_original_sha256'])
    require(binding['installation_sha256'] == installation and binding['control_session'] == control_session
            and type(binding['fence']) is dict and binding['fence'].get('owner_session') == native_session
            and len({observer.session_id, control_session, native_session}) == 3
            and len({pinned_sha(p) for p in pins.values()}) == 3, 'foo_stopped_author_evidence_binding')

    def read(role, session):
        require(wire(enrollment()) == wire(initial), 'foo_stopped_author_evidence_changed')
        row = protected_record(directory / ('stopped-author-' + role + '.json'), secret=True)
        _fields(row, 'schema role session_id installation_sha256 admission_original_sha256 payload',
                'foo_stopped_author_evidence_observation')
        require(digest(row) == pins[role]
                and (row['schema'], row['role'], row['session_id'], row['installation_sha256'],
                     row['admission_original_sha256']) == (_OBSERVATION, role, session, installation, original_pin),
                'foo_stopped_author_evidence_observation')
        return row['payload']

    def no_start(attempt, request):
        payload = read('native', native_session)
        _fields(payload, 'claim_request_id admission_original no_start_original provider_sent launch_count',
                'foo_stopped_author_evidence_native')
        raw, saved = _original(payload['admission_original'])
        proof_raw, proof = _original(payload['no_start_original'])
        require(payload['claim_request_id'] == pinned_sha(request) and payload['provider_sent'] is False
                and type(payload['launch_count']) is int and payload['launch_count'] == 0
                and digest(saved) == original_pin and wire(saved.get('fence')) == wire(binding['fence'])
                and wire(proof.get('fence')) == wire(binding['fence'])
                and proof.get('attempt_id') == token(attempt),
                'foo_stopped_author_evidence_native')
        return NativeAuthorNoStart(request, raw, proof_raw, False, 0)

    def quiescence(admission_pin):
        require(admission_pin == original_pin, 'foo_stopped_author_evidence_workspace')
        payload = read('workspace', observer.session_id)
        _fields(payload, 'writer observer workspace_sha256', 'foo_stopped_author_evidence_workspace')
        row = payload['writer']
        _fields(row, 'author_original_sha256 workspace workspace_directory writer_invocation '
                     'writer_namespace publisher_namespace isolated quiescent',
                'foo_stopped_author_evidence_workspace')
        paths = row['workspace_directory']
        require(wire(payload['observer']) == wire(asdict(observer))
                and row['author_original_sha256'] == original_pin
                and row['isolated'] is True and row['quiescent'] is True
                and type(row['workspace']) is str and Path(row['workspace']).is_absolute()
                and type(paths) is list and len(paths) == 2
                and all(type(k) is int and k > 0 for k in (*paths, row['writer_namespace'], row['publisher_namespace']))
                and row['writer_namespace'] != row['publisher_namespace']
                and type(row['writer_invocation']) is str and bool(row['writer_invocation']),
                'foo_stopped_author_evidence_workspace')
        writer = EnrolledWriterWorkspace(**(row | {'workspace': Path(row['workspace']),
                                                 'workspace_directory': tuple(paths)}))
        return AuthorWorkspaceQuiescence(observer, writer, pinned_sha(payload['workspace_sha256']))

    return no_start, observer, quiescence
