"""Typed, no-I/O pre-grant standing-admission withdrawal inputs.

The caller supplies this only from a separately pinned deployment input.  This
module neither reads that input nor writes a journal, issues a grant, or asks
the authority about the named original.
"""
from dataclasses import asdict, dataclass
from hashlib import sha256
import re

from ..handoff_store import decode, digest, require, wire
from ..quota_handoff import token
from ..effect_authority import pinned_sha
from .launcher import OrdinaryAdmissionCandidate
from .ordinary_admission_evidence import ApprovedOrdinaryAdmission


SCHEMA = "uif.standing-pregrant-withdrawal/1"
_STANDING_SCHEMA = "uif.ordinary-standing-admission/1"
_SHA40 = re.compile(r"[a-f0-9]{40}")
_FIELDS = frozenset((
    "schema", "project", "issue_id", "scope_sha256", "installation_sha256",
    "standing_sha256", "standing_release_sha256", "source_head", "grant_request_id",
    "grant_body_sha256", "absence_operation_id", "absence_receipt_sha256",
))


@dataclass(frozen=True)
class StandingPregrantWithdrawal:
    """A sealed proof that exactly one old standing grant original was absent."""
    schema: str
    project: str
    issue_id: str
    scope_sha256: str
    installation_sha256: str
    standing_sha256: str
    standing_release_sha256: str
    source_head: str
    grant_request_id: str
    grant_body_sha256: str
    absence_operation_id: str
    absence_receipt_sha256: str

    def __post_init__(self):
        require(self.schema == SCHEMA, "standing_withdrawal_schema")
        token(self.project)
        # Issue identity is validated through the admitted plan/Linear scope;
        # this refuses arbitrary path-like values before that cross-binding.
        require(type(self.issue_id) is str and self.issue_id and "/" not in self.issue_id,
                "standing_withdrawal_issue")
        for value in (self.scope_sha256, self.installation_sha256, self.standing_sha256,
                      self.standing_release_sha256, self.grant_body_sha256,
                      self.absence_receipt_sha256):
            pinned_sha(value)
        require(type(self.source_head) is str and _SHA40.fullmatch(self.source_head),
                "standing_withdrawal_source")
        token(self.grant_request_id)
        token(self.absence_operation_id)

    def validate_prior(self, *, hint, raw, admission):
        """Bind this input to exact canonical retained standing bytes.

        This validates a prior object only.  It does not turn absence into an
        approval and does not construct a successor admission.
        """
        require(type(hint) is OrdinaryAdmissionCandidate and type(raw) is bytes
                and type(admission) is ApprovedOrdinaryAdmission,
                "standing_withdrawal_prior")
        envelope = decode(raw, limit=32 * 1024)
        require(raw == wire(envelope) and type(envelope) is dict
                and set(envelope) == {"schema", "rule_roster_sha256", "admission"}
                and envelope["schema"] == _STANDING_SCHEMA
                and envelope["rule_roster_sha256"] == self.standing_release_sha256
                and sha256(raw).hexdigest() == self.standing_sha256,
                "standing_withdrawal_prior_record")
        plan, grant = admission.plan, admission.grant
        require((hint.project, hint.issue_id, hint.scope_sha256) ==
                (self.project, self.issue_id, self.scope_sha256)
                and (plan.project, plan.attempt.scope.key.issue_id, plan.attempt.scope_sha256) ==
                (self.project, self.issue_id, self.scope_sha256)
                and admission.installation_sha256 == self.installation_sha256
                and plan.attempt.source.head == self.source_head
                and grant.request_id == self.grant_request_id
                and digest(grant.body()) == self.grant_body_sha256,
                "standing_withdrawal_prior_binding")
        expected = decode(wire({**asdict(admission), "workspace_root": str(admission.workspace_root)}),
                          limit=32 * 1024)
        require(envelope["admission"] == expected,
                "standing_withdrawal_prior_changed")
        return admission

    def successor_key(self, base_key):
        """A new immutable path key; never aliases the historical base key."""
        base = pinned_sha(base_key)
        result = digest({"schema": SCHEMA, "base_key": base, "withdrawal": asdict(self)})
        require(result != base, "standing_withdrawal_successor_alias")
        return result


def parse_standing_withdrawals(values, *, projects, installation_sha256):
    """Parse an optional root-protected deployment input, with no file access."""
    installation = pinned_sha(installation_sha256)
    require(type(values) in (tuple, list) and not isinstance(projects, str),
            "standing_withdrawal_input")
    allowed = frozenset(projects)
    require(bool(allowed) and all(type(project) is str and project for project in allowed),
            "standing_withdrawal_projects")
    parsed = {}
    for raw in values:
        require(type(raw) is dict and set(raw) == _FIELDS, "standing_withdrawal_shape")
        item = StandingPregrantWithdrawal(**raw)
        require(item.project in allowed and item.installation_sha256 == installation,
                "standing_withdrawal_installation")
        key = (item.project, item.issue_id)
        require(key not in parsed, "standing_withdrawal_duplicate")
        parsed[key] = item
    return parsed
