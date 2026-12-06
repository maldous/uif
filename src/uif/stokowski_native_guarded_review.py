"""Join Core's sealed Git review to the enrolled independent reviewer."""
import asyncio
from dataclasses import asdict, dataclass
from functools import wraps
from enum import Enum
from hashlib import sha256
import json
import os
import re
from typing import Awaitable, Callable

from .handoff_store import Hold, require, wire
from .native_model_adapter import ModelResult, TurnKey, Unavailable, UnconfirmedTurn
from .provider_pool import PoolSelection, ProviderRoute, RouteAvailability, review_route_is_distinct
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _retain_handoff_original, _retained_handoff_bytes,
)
from .stokowski_cloudflare.ordinary_guarded_evaluator import (
    read_registered_guarded_profile, verify_registered_guarded_runner,
)
from .stokowski_cloudflare.ordinary_review_journal import ReviewCustody
from .stokowski_cloudflare.ordinary_pool_owner_review import OrdinaryPoolReviewOwner
from .stokowski_local_candidate_review import (
    _full_git_input, _read_binding, _review_prompt, _validate_review_report,
)
from .stokowski_native_provider_runner import (
    ModelCall, NativeReviewReservation, ReservedSender, _canonical_json, _protected_review_records,
    _validate_review_inputs,
)
from .stokowski_native_git_publisher import validated_git_publication_binding

_LIMIT = 65536
_RECORD_LIMIT = 512 * 1024
_HEX32 = re.compile(r"[0-9a-f]{32}")
_DIGEST = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class GuardedNativeReviewRequest:
    turn: TurnKey
    scope_sha256: str
    checkpoint_sha256: str
    author_settlement_sha256: str
    authority_sha256: str
    comments_sha256: str
    candidate: str
    author_session_id: str
    reviewer_profile_sha256: str
    reviewer_account_sha256: str
    prompt_sha256: str

    def original(self):
        # A changed invocation, candidate, or profile for the same Core
        # attempt conflicts with its original instead of getting another send.
        return sha256(wire({
            "schema": "uif.native-guarded-review/1",
            "issue": self.turn.issue_id, "run": self.turn.run, "attempt": self.turn.attempt,
        })).hexdigest()


@dataclass(frozen=True)
class GuardedNativeReviewResult:
    request: GuardedNativeReviewRequest
    evaluator_session_id: str
    report: str


class GuardedNativeReviewState(Enum):
    PENDING = "pending"
    UNSTARTED = "unstarted"


@dataclass(frozen=True)
class GuardedNativeReviewPort:
    """Callbacks come from the protected current role, never from an issue."""

    route: ProviderRoute
    profile_sha256: str
    submit: Callable[[GuardedNativeReviewRequest, str], Awaitable[None]]
    observe: Callable[[GuardedNativeReviewRequest], Awaitable[GuardedNativeReviewResult | GuardedNativeReviewState | None]]
    # A Core-owned factory may derive a one-attempt client that carries the
    # process-local current assertion to the protected site transport.
    bind_current: Callable | None = None
    # This owner stays in the Core process. The reviewer receives only the
    # existing request, prompt and current-reservation challenge.
    core_pool_owner: OrdinaryPoolReviewOwner | None = None
    retire_unstarted: Callable[[GuardedNativeReviewRequest], Awaitable[bool]] | None = None


def _bytes_pin(raw):
    return sha256(raw).hexdigest()


def _matches_result(request, result):
    return (
        type(result) is GuardedNativeReviewResult and result.request == request
        and type(result.evaluator_session_id) is str and 0 < len(result.evaluator_session_id) <= 256
        and result.evaluator_session_id != request.author_session_id
        and type(result.report) is str and 0 < len(result.report.encode()) <= _LIMIT
    )


def bind_current_guarded_review_assertion(call, review, request):
    """Expose one exact active Core-review assertion to the protected site.

    The closure is deliberately process-local: it retains the real Core
    ``ModelCall`` and ``NativeReviewReservation`` rather than serializing a
    claim, workspace, or fabricated ordinary-review signal.  A site may use
    it only while this reservation is active; a changed request for the same
    attempt is rejected before either Core callback is invoked.
    """
    if not (
        type(call) is ModelCall and type(review) is NativeReviewReservation
        and type(request) is GuardedNativeReviewRequest and type(request.turn) is TurnKey
        and call.stage == review.stage and call.turn == request.turn
        and (call.stage.issue_id, call.stage.stage, call.stage.run, call.stage.attempt,
             call.stage.scope_sha256, call.stage.role, call.stage.permission_mode)
        == (request.turn.issue_id, request.turn.stage, request.turn.run, request.turn.attempt,
            request.scope_sha256, "review", "plan")
        and all(callable(item) for item in (call.assert_current, review.assert_current))
    ):
        raise ValueError("Expected the active Core guarded-review reservation")
    try:
        checkpoint = json.loads(review.checkpoint_json)
        settlement = json.loads(review.author_settlement_json)
        authority = json.loads(review.authority_json)
        comments = json.loads(review.comments_json)
        _validate_review_inputs(call.stage, checkpoint, settlement)
        require(
            type(authority) is dict and type(comments) is list
            and (request.checkpoint_sha256, request.author_settlement_sha256,
                 request.authority_sha256, request.comments_sha256,
                 request.candidate, request.author_session_id)
            == (_bytes_pin(review.checkpoint_json), _bytes_pin(review.author_settlement_json),
                _bytes_pin(_canonical_json(authority, "review authority")),
                _bytes_pin(_canonical_json(comments, "review comments")),
                checkpoint["candidate"], settlement["session_id"]),
            "native_guarded_review_sealed_inputs",
        )
    except (KeyError, TypeError, ValueError):
        raise ValueError("Guarded reviewer request differs from sealed Core inputs") from None
    original = request.original()
    exact = _bytes_pin(wire(asdict(request)))

    async def assert_current(candidate):
        if (type(candidate) is not GuardedNativeReviewRequest
                or candidate.original() != original
                or _bytes_pin(wire(asdict(candidate))) != exact
                or candidate != request):
            raise Unavailable("Guarded reviewer request differs from the active Core original")
        await call.assert_current()
        await review.assert_current()

    return assert_current


def bind_guarded_native_review_site_port(route, profile_sha256, *, timeout_seconds, client_factory=None,
                                        core_pool_owner=None, enable_retirement=False):
    """Build the opt-in site port from the protected transport factory.

    The base client deliberately has no Core assertion: settlement recovery
    may only observe its retained same-original request through the separate
    reviewer-side assertion.  Each active reservation obtains a second client
    from the same site factory with the live Core closure supplied above.
    """
    if client_factory is None:
        # The import stays lazy so the transport can import this module's
        # request and port types without creating an import cycle.
        from .stokowski_native_guarded_review_transport import bind_native_guarded_review_client
        client_factory = bind_native_guarded_review_client
    if not callable(client_factory):
        raise ValueError("Expected the guarded-review site client factory")
    if core_pool_owner is not None and (
        type(core_pool_owner) is not OrdinaryPoolReviewOwner
        or core_pool_owner.trust.profile_sha256 != profile_sha256
    ):
        raise ValueError("Expected the enrolled Native Pool owner for the review profile")
    if type(enable_retirement) is not bool or enable_retirement and core_pool_owner is None:
        raise ValueError("Retirement requires the enrolled current Native Pool")
    options = {"enable_retirement": True} if enable_retirement else {}
    base = client_factory(route, profile_sha256, timeout_seconds=timeout_seconds, **options)
    if (type(base) is not GuardedNativeReviewPort or base.route != route
            or base.profile_sha256 != profile_sha256 or base.bind_current is not None
            or (callable(base.retire_unstarted) != enable_retirement)):
        raise ValueError("Guarded-review site factory returned a different base port")

    def bind_current(request, assert_current):
        if type(request) is not GuardedNativeReviewRequest or not callable(assert_current):
            raise Unavailable("Guarded-review site lacks the active Core assertion")
        active = client_factory(route, profile_sha256, timeout_seconds=timeout_seconds,
                                assert_current=assert_current)
        if (type(active) is not GuardedNativeReviewPort or active.route != route
                or active.profile_sha256 != profile_sha256 or active.bind_current is not None):
            raise Unavailable("Guarded-review site factory returned a different active port")
        return active

    return GuardedNativeReviewPort(base.route, base.profile_sha256, base.submit, base.observe,
                                   bind_current, core_pool_owner, base.retire_unstarted)


def bind_foo_core_review_port(*, config, stock, projects, route, enable_retirement=False):
    """Compose the current Native owner and its UID 883 transport on Foo."""
    from .stokowski_cloudflare.ordinary_foo_native_pool import build_foo_native_pool_owner

    options = {"enable_retirement": True} if enable_retirement else {}
    profile, owner = build_foo_native_pool_owner(config=config, stock=stock, projects=projects,
                                                 core_route=route, **options)
    return bind_guarded_native_review_site_port(
        route, profile, timeout_seconds=config["timeout_seconds"], core_pool_owner=owner,
        enable_retirement=enable_retirement,
    )


def bind_guarded_native_review_worker(custody, profile_sha256, *, reviewer_account_sha256,
                                      host_runner, assert_current, evaluate, observe_terminal,
                                      prefork_absent=None):
    """Bind the existing guarded submit and same-attempt observer under reviewer UID."""
    if type(custody) is not ReviewCustody or (custody.reviewer_uid, custody.native_uid) != (883, 1000):
        raise ValueError("Expected the enrolled Foo reviewer custody")
    if (type(reviewer_account_sha256) is not str or not _DIGEST.fullmatch(reviewer_account_sha256)
            or not all(callable(callback) for callback in (assert_current, evaluate, observe_terminal))
            or prefork_absent is not None and not callable(prefork_absent)):
        raise ValueError("Expected the existing guarded evaluator and terminal reader")
    profile = read_registered_guarded_profile(custody, profile_sha256)
    verify_registered_guarded_runner(custody, profile_sha256, host_runner=host_runner)

    def intent(request):
        if (
            os.geteuid() != custody.reviewer_uid or type(request) is not GuardedNativeReviewRequest
            or type(request.turn) is not TurnKey
            or (request.turn.stage, request.turn.runner, request.turn.model)
            != ("independent-review", "codex", profile.model)
            or request.reviewer_profile_sha256 != profile_sha256
            or request.reviewer_account_sha256 != reviewer_account_sha256
            or type(request.turn.invocation) is not str
            or type(request.candidate) is not str or not re.fullmatch(r"[0-9a-f]{40}", request.candidate)
            or not _HEX32.fullmatch(request.turn.invocation)
            or type(request.turn.run) is not int or request.turn.run < 1
            or type(request.turn.attempt) is not int or request.turn.attempt < 0
            or not all(type(pin) is str and _DIGEST.fullmatch(pin) for pin in (
                request.scope_sha256, request.checkpoint_sha256, request.author_settlement_sha256,
                request.authority_sha256, request.comments_sha256,
                request.reviewer_account_sha256, request.prompt_sha256,
            ))
        ):
            raise Unavailable("Guarded reviewer request differs from its enrollment")
        return request.original(), wire({"schema": "uif.native-guarded-review-intent/1", "request": asdict(request)})

    def read(name):
        with _handoff_directory(custody.directory) as fd:
            try:
                return _retained_handoff_bytes(fd, name, _RECORD_LIMIT)
            except FileNotFoundError:
                return None

    async def submit(request, prompt):
        name, raw = intent(request)
        if (type(prompt) is not str or not 0 < len(prompt.encode()) <= _LIMIT
                or _bytes_pin(prompt.encode()) != request.prompt_sha256):
            raise Unavailable("Guarded reviewer input differs from the Core reservation")
        await assert_current(request)
        try:
            reservation = _retain_handoff_original(custody.directory, name + ".native-review-intent",
                                                    raw, _RECORD_LIMIT)
        except (Hold, OSError):
            raise UnconfirmedTurn("Guarded reviewer original could not be verified") from None
        if (reservation.created or (prefork_absent is not None
                and read(name + ".native-review-result") is None
                and await prefork_absent(request) is True)):
            # The same guard owns the single atomic pre-fork reservation.
            # An inconclusive observation cannot authorize this continuation.
            await assert_current(request)
            await evaluate(request, prompt)

    async def observe(request, *, reconcile_unrecorded=False):
        name, raw = intent(request)
        original = read(name + ".native-review-intent")
        if original is None:
            if reconcile_unrecorded and prefork_absent is not None:
                # The authenticated cold observer may settle a real guard
                # terminal against the Native lease even if the reviewer
                # never journaled intent. It cannot adopt a report here.
                await observe_terminal(request)
            return None
        if original != raw:
            raise UnconfirmedTurn("Guarded reviewer original identity changed")
        saved = read(name + ".native-review-result")
        if saved is None:
            result = await observe_terminal(request)
            if result is None:
                if prefork_absent is not None and await prefork_absent(request) is True:
                    return GuardedNativeReviewState.UNSTARTED
                return GuardedNativeReviewState.PENDING
            if not _matches_result(request, result):
                raise UnconfirmedTurn("Guarded evaluator returned a different terminal review")
            _retain_handoff_original(custody.directory, name + ".native-review-result",
                                     wire({"request": asdict(request), "session": result.evaluator_session_id,
                                           "report": result.report}), _RECORD_LIMIT)
            return result
        try:
            result = json.loads(saved)
            recovered = GuardedNativeReviewResult(request, result["session"], result["report"])
            if (result["request"] != asdict(request) or not _matches_result(request, recovered)
                    or saved != wire({"request": asdict(request), "session": result["session"],
                                      "report": result["report"]})):
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            raise UnconfirmedTurn("Protected reviewer terminal receipt changed") from None
        return recovered

    return submit, observe


async def reserve_guarded_native_review(publication, stage, choice, review, port):
    """Reserve the approved read-only reviewer for the exact Core candidate."""
    if (
        type(port) is not GuardedNativeReviewPort or type(choice) is not PoolSelection
        or choice.route != port.route or type(port.route) is not ProviderRoute
        or (port.route.provider, port.route.client, port.route.roles, port.route.repository)
        != ("codex", "codex", frozenset({"review"}), "maldous/uif")
        or type(port.profile_sha256) is not str or not _DIGEST.fullmatch(port.profile_sha256)
        or not callable(port.submit) or not callable(port.observe)
        or port.bind_current is not None and not callable(port.bind_current)
        or type(review) is not NativeReviewReservation or review.stage != stage
        or (stage.stage, stage.role, stage.permission_mode) != ("independent-review", "review", "plan")
    ):
        return None
    observation = choice.observation
    if (
        type(observation) is not RouteAvailability or observation.route != port.route
        or observation.classification != "available" or observation.can_reserve is not True
        or observation.fallback_disabled is not True or observation.included_only is not True
        or not review_route_is_distinct(port.route, observation.request)
    ):
        return None

    async def invoke(call):
        if (type(call) is not ModelCall or call.stage != review.stage or not callable(call.assert_current)
                or not callable(call.retain_review_request) or type(call.turn) is not TurnKey
                or (call.turn.issue_id, call.turn.stage, call.turn.run, call.turn.attempt,
                    call.turn.invocation, call.turn.runner, call.turn.model)
                != (stage.issue_id, stage.stage, stage.run, stage.attempt,
                    observation.request.operation_id, port.route.client, port.route.model)):
            raise Unavailable("Guarded review requires the original current Core invocation")
        try:
            await call.assert_current()
            await review.assert_current()
            binding = json.loads(review.checkpoint_json)
            settlement = json.loads(review.author_settlement_json)
            authority = json.loads(review.authority_json)
            comments = json.loads(review.comments_json)
            if not all(type(row) is dict for row in (binding, settlement, authority)) or type(comments) is not list:
                raise ValueError()
            exact = validated_git_publication_binding(binding)
            _validate_review_inputs(stage, binding, settlement)
            author_session = settlement["session_id"]
            current_source = _bytes_pin(json.dumps(binding, sort_keys=True).encode())
            if (type(author_session) is not str or not author_session or authority["role"] != "review"
                    or exact.repo != port.route.repository
                    or _read_binding(publication, stage.workspace) != binding
                    or observation.request.source_sha256 != current_source):
                raise ValueError()
            contents = await _full_git_input(publication, stage.workspace, authority, binding, _LIMIT)
            prompt = _review_prompt(binding, review.issue, comments, contents, _LIMIT)
            request = GuardedNativeReviewRequest(
                call.turn, stage.scope_sha256, _bytes_pin(review.checkpoint_json),
                _bytes_pin(review.author_settlement_json),
                _bytes_pin(_canonical_json(authority, "review authority")),
                _bytes_pin(_canonical_json(comments, "review comments")), exact.candidate, author_session,
                port.profile_sha256, port.route.account_sha256, _bytes_pin(prompt.encode()),
            )
        except (OSError, KeyError, TypeError, ValueError):
            raise Unavailable("Guarded review candidate evidence is unavailable") from None
        assert_reservation = bind_current_guarded_review_assertion(call, review, request)
        await assert_reservation(request)
        pool_owner = port.core_pool_owner

        async def assert_current(candidate):
            await assert_reservation(candidate)
            if pool_owner is not None:
                pool_owner.assert_core_review_current(call, review, candidate, route=port.route)
        active_port = port
        if port.bind_current is not None:
            try:
                active_port = port.bind_current(request, assert_current)
            except (Hold, OSError, TypeError, ValueError, Unavailable):
                raise Unavailable("Guarded reviewer site could not bind the active Core reservation") from None
            if (type(active_port) is not GuardedNativeReviewPort
                    or active_port.route != port.route
                    or active_port.profile_sha256 != port.profile_sha256
                    or active_port.bind_current is not None):
                raise Unavailable("Guarded reviewer site returned a different reservation port")
        call.retain_review_request(asdict(request))
        try:
            prepared_now = False
            if pool_owner is not None and pool_owner.lookup_core_review(request, route=port.route) is None:
                # The receiver's first observation challenges the Native owner.
                # Prepare the genuine reservation before opening that connection.
                await pool_owner.prepare_core_review(call, review, request, prompt, route=port.route)
                prepared_now = True
                await assert_current(request)
            result = await active_port.observe(request)
            if result is None or (pool_owner is not None and result is GuardedNativeReviewState.UNSTARTED):
                await assert_current(request)
                if pool_owner is not None and not prepared_now:
                    # A retained unsubmitted slot must reacquire its owner fence.
                    await pool_owner.prepare_core_review(call, review, request, prompt, route=port.route)
                    await assert_current(request)
                try:
                    await active_port.submit(request, prompt)
                except (OSError, UnconfirmedTurn):
                    # Submission may have reached the guarded owner. Only
                    # read this exact original after an ambiguous reply.
                    pass
                result = await active_port.observe(request)
                if pool_owner is not None and result is GuardedNativeReviewState.UNSTARTED:
                    # The receiver may have stopped after persisting intent but
                    # before asking the helper to start. Continue this original
                    # only on an authenticated pre-fork observation. The guard
                    # rechecks the live claim and atomically reserves the fork.
                    await assert_current(request)
                    try:
                        await active_port.submit(request, prompt)
                    except (OSError, UnconfirmedTurn):
                        pass
                    result = await active_port.observe(request)
            await assert_current(request)
            if pool_owner is not None and pool_owner.lookup_core_review(request, route=port.route) is None:
                raise UnconfirmedTurn("Guarded review lacks its original Native Pool admission")
            if (not _matches_result(request, result) or _read_binding(publication, stage.workspace) != binding
                    or await _full_git_input(publication, stage.workspace, authority, binding, _LIMIT) != contents):
                raise ValueError()
            report = _validate_review_report(publication, result.report, binding)
        except (Hold, OSError, KeyError, TypeError, ValueError, Unavailable):
            raise UnconfirmedTurn("Guarded review is unresolved on its original attempt") from None
        return _model_result(request, result, report)

    return ReservedSender(stage, port.route.route_id, port.route.client, port.route.model,
                          observation.request.operation_id, invoke,
                          guarded_retry=port.retire_unstarted is not None)


def _model_result(request, result, report):
    return ModelResult(request.turn, result.evaluator_session_id,
                       "```json\n" + json.dumps(report, ensure_ascii=True) + "\n```")


def _read_original(record, issue, state_name, attempt_num, port):
    fields = record["guarded_review_request"]
    request = GuardedNativeReviewRequest(**{**fields, "turn": TurnKey(**fields["turn"])})
    turn = request.turn
    intent = record["provider_intent"]
    selected = asdict(port.route) | {"roles": sorted(port.route.roles)}
    if (
        (record["issue_id"], record["identifier"], record["scope_sha256"], record["state"],
         record["run"], record.get("attempt") or 0)
        != (issue.id, issue.identifier, request.scope_sha256, turn.stage, turn.run, turn.attempt)
        or (turn.issue_id, turn.stage, turn.runner, turn.model)
        != (issue.id, "independent-review", port.route.client, port.route.model)
        or (state_name, attempt_num or 0) != (turn.stage, turn.attempt)
        or (intent["invocation"], intent["route_id"], intent["client"], intent["model"], intent["role"])
        != (turn.invocation, port.route.route_id, turn.runner, turn.model, "review")
        or intent.get("selected_route") != selected
        or request.reviewer_profile_sha256 != port.profile_sha256
        or request.reviewer_account_sha256 != port.route.account_sha256
        or asdict(request) != fields
    ):
        raise UnconfirmedTurn("Retained review request does not match the native original")
    return request


def _retry_checkpoint_matches(port, request, checkpoint):
    previous = port.core_pool_owner.read_core_retry_checkpoint(request, route=port.route)
    if type(previous) is not bytes or _bytes_pin(previous) != request.checkpoint_sha256:
        return False
    before, after = json.loads(previous), json.loads(checkpoint)
    for value in (before, after):
        validated_git_publication_binding(value)
    # A new Core stage entry creates a fresh branch and invocation even when
    # the commit, integration baseline and the rest of the edition are identical.
    for field in ("branch", "invocation"):
        before.pop(field)
        after.pop(field)
    return before == after and after["candidate"] == request.candidate


def install_guarded_review_recovery(orchestrator, publication, port):
    """Observe a retained review on Core's existing settlement continuation."""
    from .stokowski_native_review_retry import (
        RETRY_READY, install_native_review_retry_prologue, read_native_review_retry,
        resume_native_review_retry, retain_native_review_retry,
    )
    native_resume = orchestrator.Orchestrator._resume_settlement
    if port.retire_unstarted is not None and port.core_pool_owner is not None:
        install_native_review_retry_prologue(orchestrator, publication)
        def retry_author(owner, issue, stage, checkpoint, authority, comments, settlement):
            record = json.loads(settlement)
            if read_native_review_retry(record, stage) is None:
                return None
            request = _read_original(record, issue, stage.stage, stage.attempt - 1, port)
            if (stage.attempt != request.turn.attempt + 1 or stage.run != request.turn.run
                    or stage.scope_sha256 != request.scope_sha256
                    or (_bytes_pin(authority), _bytes_pin(comments)) !=
                       (request.authority_sha256, request.comments_sha256)
                    or port.core_pool_owner.read_core_no_fork_terminal(request, route=port.route)
                       != record.get("guarded_review_no_fork_sha256")):
                raise Unavailable("Guarded review retry no longer matches its certified original")
            if not _retry_checkpoint_matches(port, request, checkpoint):
                raise Unavailable("Native guarded retry checkpoint describes a different edition")
            raw = port.core_pool_owner.read_core_retry_author(request, route=port.route)
            if type(raw) is not bytes or _bytes_pin(raw) != request.author_settlement_sha256:
                raise Unavailable("Guarded review retry lacks its original author settlement")
            return raw

        orchestrator.Orchestrator._guarded_review_retry_author = retry_author

    @wraps(native_resume)
    async def resume(owner, issue, attempt):
        record = getattr(attempt, "settlement_record", None)
        if (
            type(record) is not dict or "guarded_review_request" not in record
            or record.get("kind") != "worker" or record.get("phase") not in ("report-unknown", RETRY_READY)
            or record.get("report_posted") is True or "expected_report_body" in record
            or "guarded_review_report_started" in record
        ):
            return await native_resume(owner, issue, attempt)
        task = asyncio.current_task()

        def owns():
            return (
                owner.project_name == "UIF" and owner.running.get(issue.id) is attempt
                and owner._tasks.get(issue.id) is task and issue.id in owner.claimed
                and attempt.settlement_record is record and issue.id not in owner._pending_gates
                and not (owner.pool and owner.pool.is_paused(owner.project_name))
            )

        try:
            request = _read_original(record, issue, attempt.state_name, attempt.attempt, port)
            workspace = owner._settlement_path(issue)
            if not owns() or attempt.workspace_path not in (None, str(workspace)):
                return False
            if port.core_pool_owner is not None and port.core_pool_owner.lookup_core_review(
                request, route=port.route
            ) is None:
                return False
            certified = read_native_review_retry(record) is not None
            result = None if certified else await port.observe(request)
            complete = _matches_result(request, result)
            may_retire = (port.retire_unstarted is not None and port.core_pool_owner is not None
                          and (result is None or result is GuardedNativeReviewState.PENDING))
            if not owns() or not (complete or may_retire):
                return False
            current = await owner._publication_current_issue(issue)
            config = owner._states_for(current)[request.turn.stage]
            authority = owner._delivery_authority(config.publication)
            if (
                not owns() or (current.id, current.identifier, current.state)
                != (issue.id, issue.identifier, issue.state)
                or publication.scope(current) != request.scope_sha256
                or owner._issue_state_runs.get(issue.id) != request.turn.run
                or owner._issue_current_state.get(issue.id) != request.turn.stage
                or authority.get("role") != "review"
                or _bytes_pin(_canonical_json(authority, "review authority")) != request.authority_sha256
            ):
                return False
            checkpoint, current_record = _protected_review_records(publication, workspace)
            binding = json.loads(checkpoint)
            exact = validated_git_publication_binding(binding)
            if (
                not (_bytes_pin(checkpoint) == request.checkpoint_sha256
                     or certified and _retry_checkpoint_matches(port, request, checkpoint))
                or json.loads(current_record) != record
                or exact.candidate != request.candidate or exact.repo != port.route.repository
            ):
                return False
            await _full_git_input(publication, workspace, authority, binding, _LIMIT)
            report = _validate_review_report(publication, result.report, binding) if complete else None
            comments = await owner._publication_comments(issue.id)
            latest_config = owner._states_for(current)[request.turn.stage]
            latest_authority = owner._delivery_authority(latest_config.publication)
            latest_checkpoint, latest_record = _protected_review_records(publication, workspace)
            if (
                not owns() or latest_checkpoint != checkpoint or latest_record != current_record
                or exact.human_context_sha256 != publication.human_context(comments)
                or _bytes_pin(_canonical_json(comments, "review comments")) != request.comments_sha256
                or _bytes_pin(_canonical_json(latest_authority, "review authority")) != request.authority_sha256
            ):
                return False
            if not complete:
                # Only the independently enrolled no-fork closer may fence
                # the dead original and obtain the guard's durable terminal.
                # A transport acknowledgement alone cannot finish the attempt.
                if (not certified and await port.retire_unstarted(request) is not True) or not owns():
                    return False
                recovered_issue = await owner._publication_current_issue(issue)
                recovered_comments = await owner._publication_comments(issue.id)
                recovered_config = owner._states_for(recovered_issue)[request.turn.stage]
                recovered_authority = owner._delivery_authority(recovered_config.publication)
                receipt = port.core_pool_owner.read_core_no_fork_terminal(request, route=port.route)
                if (not owns() or (recovered_issue.id, recovered_issue.identifier, recovered_issue.state)
                        != (issue.id, issue.identifier, issue.state)
                        or publication.scope(recovered_issue) != request.scope_sha256
                        or owner._issue_state_runs.get(issue.id) != request.turn.run
                        or owner._issue_current_state.get(issue.id) != request.turn.stage
                        or _bytes_pin(_canonical_json(recovered_comments, "review comments")) != request.comments_sha256
                        or _bytes_pin(_canonical_json(recovered_authority, "review authority")) != request.authority_sha256
                        or type(receipt) is not str or not _DIGEST.fullmatch(receipt)
                        or _protected_review_records(publication, workspace) != (checkpoint, current_record)):
                    return False
                # Use the native provider's confirmed pre-dispatch failure path.
                # Native worker exit owns claim cleanup and its normal retry policy.
                retain_native_review_retry(owner, issue, attempt, request, receipt, publication=publication)
                return await resume_native_review_retry(owner, issue, attempt, request)
            # Persist before the existing report writer. If that writer loses
            # its reply, Core reads its exact expected body; never invoke it
            # again on an unresolved recovery.
            model_result = _model_result(request, result, report)
            record.update(guarded_review_report_started=True, original_status="succeeded",
                          provider_receipt={**record["provider_intent"], "session_id": model_result.session_id},
                          result_text=model_result.text, session_id=model_result.session_id)
            owner._save_settlement(issue, record)
            attempt.session_id = model_result.session_id
            attempt.result_text = model_result.text
            attempt.error = None
            attempt.publication_event = None
            await owner._publish_run_report(issue, attempt, workspace, request.turn.stage)
        except (Hold, OSError, KeyError, TypeError, ValueError, RuntimeError, Unavailable, UnconfirmedTurn):
            return False
        return await native_resume(owner, issue, attempt)

    orchestrator.Orchestrator._resume_settlement = resume
