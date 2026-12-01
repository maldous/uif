"""Live-only native completion recovery source for commissioned role listeners.

This deliberately has no ledger, HTTP, or serialized fallback. A completion
candidate consists of private in-process references that only the selected
Native lifecycle can retain while it is handling that exact original.
"""

import asyncio
from dataclasses import asdict, dataclass
import os
from pathlib import Path
from threading import RLock

from ..effect_authority import Scope, SourcePin, pinned_sha
from ..handoff_store import Hold, digest, require
from .shared_admission import NativeClaim
from .ordinary_completion_recovery import CompletionRecoveryPage, bind_native_completion_recovery_source
from .ordinary_admission_evidence import CurrentOrdinaryIssue, CurrentOrdinarySource
from .launcher import OrdinaryAdmissionCandidate


@dataclass(frozen=True)
class ApprovedNativeScope:
    """Separately approved scope facts; never inferred from a Linear state."""

    scope: Scope
    source: SourcePin
    installation_sha256: str
    coordinator_epoch: int
    eligible: bool

    def __post_init__(self):
        require(type(self.scope) is Scope and type(self.source) is SourcePin
                and self.scope.key.issue_id
                and type(self.coordinator_epoch) is int and self.coordinator_epoch > 0
                and type(self.eligible) is bool, 'ordinary_native_approved_scope')
        pinned_sha(self.installation_sha256)


@dataclass(frozen=True)
class NativeReviewPreparation:
    """Native-selected exact inputs for a local Pool-owner preparer.

    This is an in-process Native-to-Pool-owner value, never guard-source wire
    data.  Thus it can contain the Native-selected private workspace while no
    remote caller gets to supply or read that path.
    """

    request: object
    current: object
    signal: object
    source: SourcePin
    source_sha256: str
    claim: NativeClaim
    workspace: Path
    workspace_projection_sha256: str

    def __post_init__(self):
        from .native_composition import OrdinaryCompletionSignal
        from .ordinary_review_evidence import ProtectedOrdinaryResult
        from .ordinary_review_worker import ReviewEvaluationRequest
        require(type(self.request) is ReviewEvaluationRequest and type(self.current) is ProtectedOrdinaryResult
                and self.request.signal == self.signal and self.current.retained_signal == self.signal
                and type(self.signal) is OrdinaryCompletionSignal and type(self.source) is SourcePin
                and type(self.claim) is NativeClaim and self.claim.lease.fence == self.signal.fence
                and self.source == self.signal.fence.source and isinstance(self.workspace, Path)
                and self.workspace.is_absolute() and self.source_sha256 == digest(asdict(self.source)),
                'ordinary_native_review_preparation')
        pinned_sha(self.source_sha256)
        pinned_sha(self.workspace_projection_sha256)


class NativeEvidenceBroker:
    """Read current tracker/authority evidence through enrolled Native owners.

    The approval resolver is deliberately distinct from the tracker and is
    expected to return a protected policy/store observation for this exact
    hint.  A Linear state can therefore neither create eligibility nor pick a
    repository/project scope.
    """

    def __init__(self, *, composition, projects, approved_scope, observe_source=None, timeout=5):
        require(callable(approved_scope) and type(timeout) is int and 1 <= timeout <= 60,
                'ordinary_native_broker_binding')
        enabled = frozenset(projects)
        require(bool(enabled) and all(type(project) is str and bool(project) for project in enabled),
                'ordinary_native_broker_roster')
        self._composition = composition
        self._projects = enabled
        self._approved_scope = approved_scope
        self._observe_source = observe_source
        self._timeout = timeout
        self._lock = RLock()
        self._owners = {}

    def register_owner(self, owner):
        """Register an actual started project's existing tracker on its loop."""
        project = getattr(owner, 'project_name', None)
        require(project in self._projects and callable(getattr(owner, '_ensure_linear_client', None))
                and hasattr(owner, 'cfg') and hasattr(owner.cfg, 'tracker')
                and type(getattr(owner.cfg.tracker, 'project_slug', None)) is str,
                'ordinary_native_broker_owner')
        loop = asyncio.get_running_loop()
        with self._lock:
            prior = self._owners.get(project)
            require(prior is None or prior[0] is owner, 'ordinary_native_broker_owner_changed')
            self._owners[project] = (owner, loop)

    def _owner(self, project):
        with self._lock:
            current = self._owners.get(project)
        require(current is not None, 'ordinary_native_broker_unhydrated')
        return current

    def _issue(self, hint):
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project in self._projects,
                'ordinary_native_broker_hint')
        owner, loop = self._owner(hint.project)

        async def fetch():
            client = owner._ensure_linear_client()
            return await client.fetch_issue(hint.issue_id, owner.cfg.tracker.project_slug)

        # The selected Native event loop is never blocked by itself. A caller
        # in that loop must use the async tracker path rather than re-enter it.
        try:
            require(asyncio.get_running_loop() is not loop, 'ordinary_native_broker_loop')
        except RuntimeError:
            pass
        future = asyncio.run_coroutine_threadsafe(fetch(), loop)
        try:
            issue = future.result(self._timeout)
        except Exception as error:
            future.cancel()
            raise Hold('ordinary_native_broker_tracker') from error
        require(issue is not None and getattr(issue, 'id', None) == hint.issue_id
                and type(getattr(issue, 'identifier', None)) is str,
                'ordinary_native_broker_tracker')
        return issue

    def _approved(self, hint, expected=None):
        approved = self._approved_scope(hint)
        require(type(approved) is ApprovedNativeScope
                and approved.scope.key.issue_id == hint.issue_id
                and pinned_sha(hint.scope_sha256) == hint.scope_sha256,
                'ordinary_native_broker_approval')
        if expected is not None:
            require((getattr(expected, 'scope', None), getattr(expected, 'source', None),
                     getattr(expected, 'installation_sha256', None),
                     getattr(expected, 'coordinator_epoch', None), getattr(expected, 'eligible', None)) ==
                    (approved.scope, approved.source, approved.installation_sha256,
                     approved.coordinator_epoch, approved.eligible),
                    'ordinary_native_broker_approval_changed')
        expected = self._composition.remote.project_scope(hint.project, hint.issue_id, approved.source)
        require(approved.scope == expected, 'ordinary_native_broker_scope')
        return approved

    def observe_native_scope(self, hint):
        """Fresh tracker read with the installed publication scope algorithm."""
        approved = self._approved(hint)
        issue = self._issue(hint)
        from stokowski.publication import scope as publication_scope
        observed = pinned_sha(publication_scope(issue))
        require(observed == hint.scope_sha256, 'ordinary_native_broker_scope_changed')
        return {'issue_id': issue.id, 'identifier': issue.identifier, 'scope_sha256': observed}

    def observe_authority_issue(self, hint, expected=None):
        """Fresh exact claim disposition, coupled to separate approved scope."""
        approved = self._approved(hint, expected)
        issue = self._issue(hint)
        from stokowski.publication import scope as publication_scope
        observed = pinned_sha(publication_scope(issue))
        require(observed == hint.scope_sha256, 'ordinary_native_broker_scope_changed')
        claim = self._composition.remote.read_claim(hint.project, hint.issue_id, False)
        if claim is None:
            disposition = 'claim_absent'
        else:
            require(claim.project == hint.project and claim.lease.fence.scope == approved.scope,
                    'ordinary_native_broker_claim_changed')
            disposition = 'claim_present'
        return CurrentOrdinaryIssue(hint.project, approved.scope, issue.identifier, observed,
                                    approved.eligible, disposition,
                                    approved.coordinator_epoch, approved.installation_sha256)

    def observe_source(self, source):
        """Return separately pinned source/bundle evidence from Native custody."""
        require(type(source) is SourcePin and callable(self._observe_source),
                'ordinary_native_broker_source_unavailable')
        observed = self._observe_source(source)
        require(type(observed) is CurrentOrdinarySource and observed.source == source,
                'ordinary_native_broker_source_changed')
        return observed

    def observe_raw_ordinary_candidate(self, hint, source):
        """Observe a fresh, unclaimed ordinary candidate without approving it.

        This is deliberately narrower than the admission reader: the source
        pin is supplied by the authenticated Control caller, no standing
        policy is consulted, and no claim/grant/effect is created.
        """
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project in self._projects
                and type(source) is SourcePin, 'ordinary_native_raw_candidate')
        observed_source = self.observe_source(source)
        require(observed_source.current_develop == source.base,
                'ordinary_native_raw_candidate_source')
        owner, loop = self._owner(hint.project)

        async def observe():
            from stokowski.orchestrator import state_key
            from stokowski.publication import scope as publication_scope

            issue = await owner._ensure_linear_client().fetch_issue(
                hint.issue_id, owner.cfg.tracker.project_slug)
            require(issue is not None and issue.id == hint.issue_id
                    and type(getattr(issue, 'identifier', None)) is str
                    and pinned_sha(publication_scope(issue)) == hint.scope_sha256,
                    'ordinary_native_raw_candidate_tracker')
            candidate = getattr(owner, '_uif_fresh_ordinary_candidate', None)
            require(state_key(issue.state) in {'todo', 'ready'}
                    and callable(candidate) and candidate(issue) is True
                    and issue.id not in owner.running and issue.id not in owner.claimed
                    and issue.id not in owner.completed and issue.id not in owner._pending_gates
                    and issue.id not in owner.retry_attempts and issue.id not in owner._input_hold_repairs
                    and issue.id not in getattr(owner, '_terminal_observed', {})
                    and (issue.id not in owner._tasks or owner._tasks[issue.id].done())
                    and all(getattr(blocker, 'state', None) and
                            state_key(blocker.state) in {state_key(name) for name in owner.cfg.terminal_linear_states()}
                            for blocker in getattr(issue, 'blocked_by', ())),
                    'ordinary_native_raw_candidate_ineligible')
            return issue

        try:
            require(asyncio.get_running_loop() is not loop, 'ordinary_native_broker_loop')
        except RuntimeError:
            pass
        future = asyncio.run_coroutine_threadsafe(observe(), loop)
        try:
            issue = future.result(self._timeout)
        except Exception as error:
            future.cancel()
            raise Hold('ordinary_native_raw_candidate_tracker') from error
        installation = self._composition.installation()
        status = self._composition.remote.status()
        require(not status['stopped'] and status['coordinator_epoch'] == installation['coordinator_epoch']
                and type(status.get('installation_sha256')) is str,
                'ordinary_native_raw_candidate_authority')
        installation_sha256 = pinned_sha(status['installation_sha256'])
        scope = self._composition.remote.project_scope(hint.project, hint.issue_id, source)
        require(scope.key.issue_id == hint.issue_id and pinned_sha(hint.scope_sha256) == hint.scope_sha256,
                'ordinary_native_raw_candidate_scope')
        claim = self._composition.remote.read_claim(hint.project, hint.issue_id, False)
        require(claim is None, 'ordinary_native_raw_candidate_claim')
        return CurrentOrdinaryIssue(hint.project, scope, issue.identifier, hint.scope_sha256, True,
                                    'claim_absent', status['coordinator_epoch'], installation_sha256)


def bind_live_native_completion_source(*, native_uid, projects, composition):
    """Return the selected Native process's bounded current-result reader.

    A candidate listener can be assembled beside the predecessor before its
    normal Native composition has been hydrated. That is a hold, rather than
    evidence that the live process has no unresolved completions. Once the
    selected normal launcher supplies its composition, the composition itself
    supplies only its live, lock-protected references.
    """
    require(type(native_uid) is int and native_uid > 0, 'ordinary_native_source_role')

    def read_current(limit, cursor=None):
        require(os.geteuid() == native_uid, 'ordinary_native_source_role')
        current = getattr(composition, 'read_current_ordinary_completion', None)
        if not callable(current):
            return CompletionRecoveryPage((), held=1)
        try:
            return current(limit, cursor)
        except (Hold, OSError):
            return CompletionRecoveryPage((), held=1)

    # The in-process page is private object custody. The role socket receives
    # only independently revalidated public signals from the existing reader.
    return bind_native_completion_recovery_source(native_uid=native_uid, projects=projects,
                                                   composition=composition,
                                                   read_current=read_current)


def resolve_current_ordinary_result(*, composition, signal):
    """Read an exact protected result from current Native custody only.

    ``None`` means the requested signal is not currently hydrated or could not
    be revalidated. It is never a substitute verdict or reconstructed result.
    """
    resolve = getattr(composition, 'resolve_current_ordinary_result', None)
    if not callable(resolve):
        return None
    try:
        return resolve(signal)
    except (Hold, OSError):
        return None
