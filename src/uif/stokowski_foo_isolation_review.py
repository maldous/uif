"""Authenticate a reviewed Foo isolation package against installer enrollment.

The review file is an assertion from a reviewer.  This module accepts that
assertion only when a separately protected installer enrollment contains the
same immutable grant.  It has no transport, service-control, or write path.
"""
from pathlib import Path

from .effect_authority import pinned_sha
from .handoff_store import decode, require
from .stokowski_foo_isolation_artifacts import _read


_REQUEST_KEYS = frozenset({
    'installer_enrollment_sha256', 'installation_sha256', 'operation_sha256',
    'manifest_sha256', 'held_intent_sha256', 'review_sha256', 'scope',
    'reviewer', 'installer',
})
_GRANT_KEYS = frozenset({
    'review_sha256', 'operation_sha256', 'manifest_sha256',
    'held_intent_sha256', 'scope', 'reviewer', 'installer',
})
_SCHEMA = 'uif.foo-isolation-review-enrollment/1'


def _identity(value, code):
    require(type(value) is str and 0 < len(value) <= 128, code)
    return value


def _grant(value):
    require(type(value) is dict and set(value) == _GRANT_KEYS,
            'foo_isolation_review_grant')
    for key in ('review_sha256', 'operation_sha256', 'manifest_sha256',
                'held_intent_sha256'):
        pinned_sha(value[key])
    _identity(value['reviewer'], 'foo_isolation_review_reviewer')
    _identity(value['installer'], 'foo_isolation_review_installer')
    require(value['scope'] in ('ordinary', 'bootstrap-isolation')
            and (value['scope'] == 'bootstrap-isolation'
                 or value['reviewer'] != value['installer']),
            'foo_isolation_review_scope')
    return value


def bind_foo_isolation_review(*, enrollment_path, enrollment_sha256):
    """Return an artifact-verifier callback for one pinned installer record.

    The enrollment is reread on each call.  A bootstrap grant is deliberately
    scoped to one review pin and cannot be reused as a standing self-review
    permission.
    """
    enrollment_path = Path(enrollment_path)
    require(enrollment_path.is_absolute(), 'foo_isolation_review_path')
    pinned_sha(enrollment_sha256)

    def verify(request):
        require(type(request) is dict and set(request) == _REQUEST_KEYS
                and request['installer_enrollment_sha256'] == enrollment_sha256,
                'foo_isolation_review_request')
        for key in ('installation_sha256', 'operation_sha256', 'manifest_sha256',
                    'held_intent_sha256', 'review_sha256'):
            pinned_sha(request[key])
        _identity(request['reviewer'], 'foo_isolation_review_reviewer')
        _identity(request['installer'], 'foo_isolation_review_installer')
        require(request['scope'] in ('ordinary', 'bootstrap-isolation')
                and (request['scope'] == 'bootstrap-isolation'
                     or request['reviewer'] != request['installer']),
                'foo_isolation_review_scope')
        record = decode(_read(enrollment_path, enrollment_sha256), limit=128_000)
        require(type(record) is dict and set(record) == {
                    'schema', 'installation_sha256', 'installer', 'grants'}
                and record['schema'] == _SCHEMA
                and record['installation_sha256'] == request['installation_sha256']
                and record['installer'] == request['installer']
                and type(record['grants']) is list and record['grants'],
                'foo_isolation_review_enrollment')
        grants = tuple(_grant(row) for row in record['grants'])
        require(len({row['review_sha256'] for row in grants}) == len(grants),
                'foo_isolation_review_duplicate_grant')
        expected = {key: request[key] for key in _GRANT_KEYS}
        require(sum(grant == expected for grant in grants) == 1,
                'foo_isolation_review_unenrolled')
        return True

    return verify
