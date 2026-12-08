"""Fail-closed client for the bounded native candidate-read advisory.

This module intentionally has no retry, cache, fallback, status probe, or
effect entry point.  The response is only a way to reduce discovery reads for
already independently authenticated candidate expectations.  A later grant or
effect must still obtain its own current atomic fence proof.
"""

from dataclasses import asdict, dataclass

from ..effect_authority import Scope, SourcePin, pinned_sha
from ..handoff_store import Hold, require
from ..quota_handoff import LinearKey
from .launcher import OrdinaryAdmissionCandidate
from .remote_authority import is_authority_transport


_ROUTE = '/v1/candidate/read'
_MAX_CANDIDATES = 16
_MAX_SAFE_INTEGER = (1 << 53) - 1


@dataclass(frozen=True)
class InstalledProjectBinding:
    """Optional exact installed project identity, never learned from this read."""

    repository_id: str
    workspace_id: str
    project_id: str

    def __post_init__(self):
        # Reuse the canonical typed scope parser for token validation without
        # inventing an issue ID or treating this configuration as an approval.
        Scope(self.repository_id, LinearKey(self.workspace_id, self.project_id,
              '00000000-0000-0000-0000-000000000000'))


@dataclass(frozen=True)
class RawOrdinaryCandidateExpectation:
    """Native tracker/source-confirmed input before an authority Scope exists."""

    hint: OrdinaryAdmissionCandidate
    source: SourcePin
    installed_binding: InstalledProjectBinding | None = None

    def __post_init__(self):
        require(type(self.hint) is OrdinaryAdmissionCandidate and type(self.source) is SourcePin
                and (self.installed_binding is None or type(self.installed_binding) is InstalledProjectBinding),
                'ordinary_candidate_batch_raw_expectation')


@dataclass(frozen=True)
class RawOrdinaryCandidateDisposition:
    """Raw-mode advisory result; still not a grant, approval, or effect fence."""

    expectation: RawOrdinaryCandidateExpectation
    scope: Scope
    disposition: str

    def __post_init__(self):
        require(type(self.expectation) is RawOrdinaryCandidateExpectation and type(self.scope) is Scope
                and self.scope.key.issue_id == self.expectation.hint.issue_id
                and self.disposition in ('unclaimed', 'held'),
                'ordinary_candidate_batch_raw_disposition')


def _epoch(value, reason):
    require(type(value) is int and 0 < value <= _MAX_SAFE_INTEGER, reason)
    return value


def _scope(value):
    try:
        require(type(value) is dict and value.keys() == {'repository_id', 'key'},
                'ordinary_candidate_batch_reply_scope')
        key = value['key']
        require(type(key) is dict and key.keys() == {'workspace_id', 'project_id', 'issue_id'},
                'ordinary_candidate_batch_reply_scope')
        parsed = Scope(value['repository_id'], LinearKey(key['workspace_id'], key['project_id'], key['issue_id']))
        require(asdict(parsed) == value, 'ordinary_candidate_batch_reply_scope')
        return parsed
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_candidate_batch_reply_scope') from None


def _source(value):
    try:
        require(type(value) is dict and value.keys() == {'repository', 'branch', 'base', 'head', 'tree'},
                'ordinary_candidate_batch_reply_source')
        parsed = SourcePin(**value)
        require(asdict(parsed) == value, 'ordinary_candidate_batch_reply_source')
        return parsed
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_candidate_batch_reply_source') from None


class OrdinaryCandidateAuthorityBatch:
    """One exact bounded advisory call over the already enrolled native transport."""

    def __init__(self, transport, *, installation_sha256, coordinator_epoch):
        require(is_authority_transport(transport), 'ordinary_candidate_batch_transport')
        self._transport = transport
        self._installation = pinned_sha(installation_sha256)
        self._epoch = _epoch(coordinator_epoch, 'ordinary_candidate_batch_epoch')

    @staticmethod
    def _validate_raw(expectations):
        require(type(expectations) is tuple and 0 < len(expectations) <= _MAX_CANDIDATES,
                'ordinary_candidate_batch_bounds')
        seen = set()
        for expected in expectations:
            require(type(expected) is RawOrdinaryCandidateExpectation
                    and type(expected.hint) is OrdinaryAdmissionCandidate
                    and type(expected.source) is SourcePin
                    and (expected.installed_binding is None
                         or type(expected.installed_binding) is InstalledProjectBinding),
                    'ordinary_candidate_batch_raw_expectation')
            identity = (expected.hint.project, expected.hint.issue_id)
            require(identity not in seen, 'ordinary_candidate_batch_duplicate')
            seen.add(identity)

    def _request(self, candidates):
        return self._transport.request(_ROUTE, {
            'installation_sha256': self._installation,
            'expected_coordinator_epoch': self._epoch,
            'candidates': candidates,
        })

    def _reply_candidates(self, reply, length):
        require(type(reply) is dict and reply.keys() == {
            'installation_sha256', 'coordinator_epoch', 'stopped', 'candidates'},
            'ordinary_candidate_batch_reply')
        require(reply['installation_sha256'] == self._installation
                and _epoch(reply['coordinator_epoch'], 'ordinary_candidate_batch_reply_epoch') == self._epoch
                and reply['stopped'] is False and type(reply['candidates']) is list
                and len(reply['candidates']) == length,
                'ordinary_candidate_batch_reply_binding')
        return reply['candidates']

    def read_raw(self, expectations):
        """Batch-read candidates before their authority Scope has been resolved.

        Native still has to independently prove tracker scope/eligibility before
        using this result.  The optional installed binding narrows the returned
        Scope when that identity is already configured; it is not discovered or
        filled from the authority response.
        """
        self._validate_raw(expectations)
        reply = self._request([
            {'project': expected.hint.project, 'issue_id': expected.hint.issue_id,
             'source': asdict(expected.source)} for expected in expectations])
        dispositions = []
        for expected, raw in zip(expectations, self._reply_candidates(reply, len(expectations)), strict=True):
            require(type(raw) is dict and raw.keys() == {
                'project', 'issue_id', 'source', 'scope', 'disposition'},
                'ordinary_candidate_batch_reply_candidate')
            source = _source(raw['source'])
            scope = _scope(raw['scope'])
            require((raw['project'], raw['issue_id'], source, scope.key.issue_id) ==
                    (expected.hint.project, expected.hint.issue_id, expected.source, expected.hint.issue_id)
                    and raw['disposition'] in ('unclaimed', 'held'),
                    'ordinary_candidate_batch_raw_reply_changed')
            binding = expected.installed_binding
            if binding is not None:
                require((scope.repository_id, scope.key.workspace_id, scope.key.project_id) ==
                        (binding.repository_id, binding.workspace_id, binding.project_id),
                        'ordinary_candidate_batch_raw_binding_changed')
            dispositions.append(RawOrdinaryCandidateDisposition(expected, scope, raw['disposition']))
        return tuple(dispositions)
