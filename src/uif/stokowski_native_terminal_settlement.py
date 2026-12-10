"""Optional standalone Core terminal settlement through an enrolled owner port.

This does not mount a Linear writer or relax the historical authority's CAS
refusal. The protected owner must supply a serialized, fenced effect boundary
and an independently authenticated original-operation reader. A normal Linear
issueUpdate following a stale read cannot implement that contract. Deployment
requires an actual owner binding; source construction provides none.
"""

import asyncio
from dataclasses import asdict, dataclass, field
from typing import Awaitable, Callable

from .handoff_store import digest, require
from .stokowski_native_git_publisher import _binding


@dataclass(frozen=True)
class NativeTerminalOriginal:
    project: str
    issue_id: str
    issue_identifier: str
    run: int
    scope_sha256: str
    repository: str
    candidate: str
    publication_operation: str
    publication_sha256: str
    report_sha256: str
    report_comment_id: str
    target_state: str

    @property
    def operation(self):
        return digest({'schema': 'uif.native-terminal-original/1', **asdict(self)})


@dataclass(frozen=True)
class NativeTerminalReceipt:
    """Owner-authenticated original outcome, never inferred from issue state."""
    operation: str
    original_sha256: str
    outcome: str  # applied or refused; absence means unresolved
    receipt_sha256: str


@dataclass(frozen=True)
class ProtectedNativeTerminalRequest:
    original: NativeTerminalOriginal
    assert_current: Callable[[], Awaitable[None]] = field(repr=False, compare=False)


@dataclass(frozen=True)
class ProtectedNativeTerminalPort:
    """Existing owner effects, with no credentials or fallback writer.

    submit must validate its own live owner policy/fence and serialize the
    entire effect at its authoritative boundary. assert_current additionally
    checks Core custody; it is NOT a substitute for that owner boundary or an
    atomic Linear state predicate. read_original authenticates the same exact
    operation independently, including lost responses and explicit refusals.

    Optional preflight performs readiness reads only and returns exactly True
    when a fresh terminal effect may be contemplated. A wait/failure occurs
    before intent persistence; retained originals never re-enter this hook.
    """
    project: str
    repository: str
    submit: Callable[[ProtectedNativeTerminalRequest], Awaitable[None]]
    read_original: Callable[[NativeTerminalOriginal], Awaitable[NativeTerminalReceipt | None]]
    preflight: Callable[[NativeTerminalOriginal], Awaitable[bool]] | None = None


def _terminal_target(target, config, resolve_linear_state):
    terminal = config.terminal_linear_states()
    require(type(terminal) is list and bool(terminal)
            and all(type(name) is str and bool(name.strip()) and name == name.strip() for name in terminal)
            and len({name.casefold() for name in terminal}) == len(terminal), 'native_terminal_target')
    if target.linear_state == 'terminal':
        # Core's parsed terminal key is intentionally absent from its scalar
        # resolver. Core._transition selects the primary name in this ordered
        # owner configuration; the remaining names are recognized terminal
        # outcomes, not alternative successful-close destinations to guess at.
        declared = config.linear_states.terminal
        require(type(declared) is list and declared == terminal, 'native_terminal_target_mapping')
        return declared[0]
    resolved = resolve_linear_state(target.linear_state, config.linear_states)
    require(type(resolved) is str and resolved in terminal, 'native_terminal_target')
    return resolved


def install_native_terminal_settlement(orchestrator, publication, port, *, resolve_linear_state,
                                       selected_project='UIF', selected_repository='maldous/uif',
                                       admits_issue=None):
    """Mount only in a newly authorized standalone Core edition, explicitly.

    Existing attempted originals without this adapter's retained intent remain
    with the predecessor reconciliation path. This never reissues a refused or
    uncertain legacy operation, replaces a client, or changes receiver policy.
    """
    require((port is None or type(port) is ProtectedNativeTerminalPort
             and (port.project, port.repository) == (selected_project, selected_repository)
             and callable(port.submit) and callable(port.read_original)
             and (port.preflight is None or callable(port.preflight)))
            and (selected_project, selected_repository) == ('UIF', 'maldous/uif')
            and callable(resolve_linear_state) and (admits_issue is None or callable(admits_issue)),
            'native_terminal_owner_binding')
    previous = orchestrator._resume_settlement

    async def resume(owner, issue, attempt):
        record = getattr(attempt, 'settlement_record', None)
        if (owner.project_name != selected_project or type(record) is not dict
                or admits_issue is not None and not admits_issue(owner, issue)):
            return await previous(owner, issue, attempt)
        states = owner._states_for(issue)
        disposition = record.get('post_disposition')
        reporting = record.get('phase') == 'report-unknown' and type(disposition) is dict
        event = disposition.get('event') if reporting else record.get('event')
        target_name = disposition.get('target') if reporting else record.get('target')
        stage, target = states.get(record.get('state')), states.get(target_name)
        eligible = ((record.get('phase') in {'transition', 'report-unknown'} or record.get('phase') == 'complete'
                     and 'native_terminal_original' in record) and record.get('kind') == 'worker'
                    and event == 'complete' and stage is not None
                    and type(stage.publication) is dict and stage.publication.get('role') == 'publish'
                    and stage.transitions.get('complete') == target_name
                    and target is not None and target.type == 'terminal')
        if not eligible or record.get('attempted') and 'native_terminal_original' not in record:
            return await previous(owner, issue, attempt)
        if port is None:
            attempt.error = 'Native terminal owner binding unavailable; original and workspace retained'
            return False
        task = asyncio.current_task()
        run = record.get('run')

        def current():
            require(type(run) is int and run > 0 and record.get('issue_id') == issue.id
                    and record.get('identifier') == issue.identifier
                    and owner.running.get(issue.id) is attempt and attempt.settlement_record is record
                    and owner._tasks.get(issue.id) is task and task is not None and not task.cancelling()
                    and issue.id in owner.claimed and issue.id not in owner.completed
                    and issue.id not in owner._pending_gates
                    and owner._issue_state_runs.get(issue.id) == run
                    and owner._issue_current_state.get(issue.id) == record['state']
                    and (owner.pool is None or not owner.pool.is_paused(owner.project_name)),
                    'native_terminal_core_custody')

        async def evidence():
            current()
            fresh = await owner._ensure_linear_client().fetch_issue(issue.id, owner.cfg.tracker.project_slug)
            current()
            require(fresh is not None and fresh.id == issue.id and fresh.identifier == issue.identifier
                    and publication.scope(fresh) == record.get('scope_sha256'), 'native_terminal_scope')
            path = owner._settlement_path(issue)
            value = await asyncio.to_thread(publication.accepted, path, fresh, run,
                                            owner._delivery_authority(stage.publication))
            current()
            binding = _binding(value.get('binding'))
            require(binding.repo == port.repository and binding.issue_id == issue.id
                    and binding.issue == issue.identifier and binding.run == run
                    and binding.scope_sha256 == record['scope_sha256']
                    and value.get('acceptance_kind') is None
                    and type(value.get('publication_intent')) is dict
                    and value['publication_intent'].get('binding') == value['binding'],
                    'native_terminal_publication_binding')
            require(await asyncio.to_thread(publication.observe, path, value) == 'merged',
                    'native_terminal_publication_unverified')
            current()
            canonical = await asyncio.to_thread(publication.canonical, path, value)
            current()
            body = record.get('expected_report_body')
            comments = await owner._publication_comments(issue.id)
            current()
            require(type(body) is str and bool(body) and record.get('report_posted') is True
                    and sum(comment.get('body') == body for comment in comments) == 1
                    and record.get('publication_event') == 'complete'
                    and record.get('post_disposition', {}).get('publication_receipt')
                    == owner._publication_receipts.get(issue.id)
                    and bool(owner._publication_receipts.get(issue.id))
                    and canonical == owner._publication_receipts[issue.id], 'native_terminal_report_unverified')
            target_state = _terminal_target(target, owner.cfg, resolve_linear_state)
            report = next(comment for comment in comments if comment.get('body') == body)
            require(type(report.get('id')) is str and bool(report['id']), 'native_terminal_report_identity')
            original = NativeTerminalOriginal(port.project, issue.id, issue.identifier, run,
                record['scope_sha256'], binding.repo, binding.candidate,
                value['publication_intent']['operation'], digest(value), digest({'body': body}), report['id'], target_state)
            require(type(original.publication_operation) is str and bool(original.publication_operation),
                    'native_terminal_publication_original')
            return original, fresh

        try:
            if reporting:
                # Same native report recovery, before any terminal intent. Do
                # not let the predecessor mark an attempted terminal effect
                # through its older bool-only writer and then claim it here.
                current()
                body = record.get('expected_report_body')
                comments = await owner._publication_comments(issue.id)
                current()
                require(type(body) is str and bool(body)
                        and sum(comment.get('body') == body for comment in comments) == 1,
                        'native_terminal_report_unverified')
                attempt.report_posted = True
                attempt.report = disposition.get('report')
                attempt.publication_event = disposition.get('publication_event')
                if disposition.get('publication_receipt') is not None:
                    owner._publication_receipts[issue.id] = disposition['publication_receipt']
                record.update(phase='transition', event=event, target=target_name,
                              report=attempt.report, report_posted=True,
                              publication_event=attempt.publication_event)
                owner._save_settlement(issue, record)
            original, initial = await evidence()
            retained = record.get('native_terminal_original')
            if retained is None:
                require(initial.state not in owner.cfg.terminal_linear_states(),
                        'native_terminal_external_state_not_native_receipt')
                if port.preflight is not None:
                    require(await port.preflight(original) is True, 'native_terminal_readiness_pending')
                    observed, initial = await evidence()
                    require(observed == original and not record.get('attempted')
                            and 'native_terminal_original' not in record
                            and initial.state not in owner.cfg.terminal_linear_states(),
                            'native_terminal_readiness_changed')
                # Persist before the owner receives an effect request. A crash here requires
                # reconciliation, never guessing that no write occurred.
                record.update(native_terminal_original=asdict(original), attempted=True)
                owner._save_settlement(issue, record)
                may_submit = True
            else:
                require(retained == asdict(original), 'native_terminal_original_changed')
                may_submit = False

            async def assert_current():
                observed, _ = await evidence()
                require(observed == original and record.get('native_terminal_original') == asdict(original),
                        'native_terminal_original_changed')

            receipt = await port.read_original(original)
            current()
            if receipt is None and may_submit:
                await assert_current()
                try:
                    await port.submit(ProtectedNativeTerminalRequest(original, assert_current))
                except (Exception, asyncio.CancelledError):
                    # This original is now unknown; the next tick only reads it.
                    # Cancellation propagates without retrying the write.
                    raise
                receipt = await port.read_original(original)
                current()
            if receipt is None:
                attempt.error = 'Native terminal original unresolved; independent owner receipt required'
                return False
            require(type(receipt) is NativeTerminalReceipt and receipt.operation == original.operation
                    and receipt.original_sha256 == digest(asdict(original))
                    and receipt.outcome in {'applied', 'refused'}
                    and type(receipt.receipt_sha256) is str and len(receipt.receipt_sha256) == 64
                    and all(c in '0123456789abcdef' for c in receipt.receipt_sha256),
                    'native_terminal_owner_receipt')
            if receipt.outcome == 'refused':
                attempt.error = 'Native terminal owner refused original; preserved without resubmission'
                return False
            observed, _ = await evidence()
            fresh = await owner._ensure_linear_client().fetch_issue(issue.id, owner.cfg.tracker.project_slug)
            current()
            require(observed == original and fresh is not None and fresh.id == issue.id
                    and fresh.identifier == issue.identifier and publication.scope(fresh) == original.scope_sha256
                    and fresh.state == original.target_state,
                    'native_terminal_tracker_readback')
            # Re-read the authenticated destination original after the tracker,
            # canonical publication and report reads. A cached local marker or
            # state snapshot is not a second destination original observation.
            final_receipt = await port.read_original(original)
            current()
            require(final_receipt == receipt, 'native_terminal_owner_readback_changed')
            # Persist all independent evidence before releasing Core custody.
            record.update(phase='complete', native_terminal_receipt=asdict(receipt),
                          terminal_readback={'id': fresh.id, 'state': fresh.state}, terminal_retired=True)
            owner._save_settlement(issue, record)
            owner.ledger.record_terminal(project=owner.project_name, issue_id=issue.id,
                                         issue=issue.identifier, state=fresh.state)
            require(owner._observe_terminal(issue, fresh, expected_attempt=attempt),
                    'native_terminal_retirement_changed')
            owner.completed.add(issue.id)
            attempt.error = None
            attempt.status = record.get('original_status', 'controller-settled')
            owner._finish_worker_bookkeeping(issue, attempt)
            return True
        except asyncio.CancelledError:
            raise
        except Exception:
            # Preserve exact intent and all original refusals. No alternate
            # writer, native transition, publication or model invocation here.
            attempt.error = 'Native terminal settlement pending; original and workspace retained'
            return False

    orchestrator._resume_settlement = resume
