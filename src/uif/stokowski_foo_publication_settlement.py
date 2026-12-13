"""Retire a verified ordinary Publish attempt without issuing Linear Done."""
import asyncio
from contextlib import nullcontext
from dataclasses import dataclass, replace
from typing import Callable

from .effect_authority import Completion, ReleaseReceipt, transition_request_sha256
from .handoff_store import Hold, digest, require
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_foo_publication_completion import (
    FooPublicationCompletionJournal, validate_publication_completion,
)
from .stokowski_normal_delivery_native import current_verified_delivery


@dataclass(frozen=True)
class FooPublicationOnlyPorts:
    """The selected site's independently enrolled readers and release owner."""
    composition: object
    journal: FooPublicationCompletionJournal
    observe_completion: Callable
    attest_completion: Callable
    notify_release: Callable
    submit_install_notice: Callable | None = None
    release_transition: Callable | None = None
    reserve_release: Callable | None = None


async def _finish_fenced_effect(awaitable):
    """Keep the caller's lock while an already-started async/thread effect finishes."""
    pending = asyncio.ensure_future(awaitable)
    try:
        return await asyncio.shield(pending)
    except asyncio.CancelledError:
        while not pending.done():
            try:
                await asyncio.shield(pending)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not pending.cancelled():
            pending.exception()
        raise


def install_foo_publication_only_mode(orchestrator, publication, ports):
    require(type(ports) is FooPublicationOnlyPorts and type(ports.journal) is FooPublicationCompletionJournal
            and callable(ports.release_transition) and callable(ports.reserve_release),
            "foo_publication_only_ports")
    original_eligible = orchestrator._is_eligible

    def eligible(owner, issue, *args, **kwargs):
        if owner.project_name == "UIF":
            try:
                if ports.journal.completed("UIF", issue.id, publication.scope(issue)):
                    return False
            except (Hold, OSError, ValueError, RuntimeError):
                return False
        return original_eligible(owner, issue, *args, **kwargs)

    install_foo_publication_settlement(orchestrator, publication, composition=ports.composition,
        journal=ports.journal, observe_completion=ports.observe_completion,
        attest_completion=ports.attest_completion, notify_release=ports.notify_release,
        submit_install_notice=ports.submit_install_notice,
        release_transition=ports.release_transition, reserve_release=ports.reserve_release)
    orchestrator._is_eligible = eligible


def install_foo_publication_settlement(orchestrator, publication, *, composition, journal,
                                       observe_completion, attest_completion, notify_release,
                                       submit_install_notice=None, release_transition=None,
                                       reserve_release=None):
    """Use the enrolled Control attester and existing Native authority release."""
    require(type(journal) is FooPublicationCompletionJournal
            and all(callable(port) for port in (observe_completion, attest_completion, notify_release)),
            "foo_publication_settlement_binding")
    require(submit_install_notice is None or callable(submit_install_notice),
            "foo_publication_install_notice_binding")
    require((release_transition is None and reserve_release is None)
            or (callable(release_transition) and callable(reserve_release)),
            "foo_publication_release_fence_binding")
    previous = orchestrator._resume_settlement
    remote = composition.remote

    async def resume(owner, issue, attempt):
        record = getattr(attempt, "settlement_record", None)
        if owner.project_name != "UIF" or type(record) is not dict or record.get("kind") != "worker":
            return await previous(owner, issue, attempt)
        disposition = record.get("post_disposition")
        reporting = record.get("phase") == "report-unknown" and type(disposition) is dict
        event = disposition.get("event") if reporting else record.get("event")
        target_name = disposition.get("target") if reporting else record.get("target")
        states = owner._states_for(issue)
        stage, target = states.get(record.get("state")), states.get(target_name)
        scoped = (stage is not None and type(stage.publication) is dict
                  and stage.publication.get("role") == "publish" and event == "complete"
                  and stage.transitions.get("complete") == target_name
                  and target is not None and target.type == "terminal")
        if not scoped:
            return await previous(owner, issue, attempt)
        if record.get("attempted") or "native_terminal_original" in record:
            attempt.error = "Historical terminal operation retained for its original reader"
            return False
        if record.get("phase") not in {"transition", "report-unknown", "complete"}:
            attempt.error = "Unrecognized Publish settlement phase; original retained"
            return False
        task = asyncio.current_task()
        scope = record.get("scope_sha256")

        def assert_attempt():
            require(task is not None and not task.cancelling() and owner._tasks.get(issue.id) is task
                    and owner.running.get(issue.id) is attempt and attempt.settlement_record is record
                    and issue.id in owner.claimed and issue.id not in owner._pending_gates
                    and record.get("issue_id") == issue.id and record.get("identifier") == issue.identifier
                    and owner._issue_state_runs.get(issue.id) == record.get("run")
                    and owner._issue_current_state.get(issue.id) == record["state"]
                    and publication.scope(issue) == scope
                    and (owner.pool is None or not owner.pool.is_paused("UIF")),
                    "foo_publication_settlement_current")

        try:
            assert_attempt()
            if reporting:
                body = record.get("expected_report_body")
                comments = await owner._publication_comments(issue.id)
                assert_attempt()
                require(type(body) is str and bool(body)
                        and sum(item.get("body") == body for item in comments) == 1,
                        "foo_publication_settlement_report")
                attempt.report_posted = True
                record.update(phase="transition", event=event, target=target_name,
                              report_posted=True, report=disposition.get("report"),
                              publication_event=disposition.get("publication_event"))
                owner._save_settlement(issue, record)
            hint = OrdinaryAdmissionCandidate("UIF", issue.id, scope)
            pin, capture, proof = await asyncio.to_thread(journal.read_formation, "UIF", issue.id, scope)
            assert_attempt()
            if proof is None:
                pair = await asyncio.to_thread(current_verified_delivery, composition, issue.id)
                require(pair is not None, "foo_publication_settlement_missing_claim")
                proof = replace(pair[0], claim=pair[1])
                if submit_install_notice is not None:
                    await submit_install_notice(hint, proof)
                    assert_attempt()
                capture = await observe_completion(hint, proof)
                assert_attempt()
                validate_publication_completion(capture, proof)
                require((capture["issue_id"], capture["scope_sha256"], capture["run"])
                        == (issue.id, scope, record.get("run")), "foo_publication_settlement_original")
                pin = digest(capture)
                attestation = await attest_completion(hint, pin)
                assert_attempt()
                await asyncio.to_thread(journal.record, capture, proof, attestation)
                assert_attempt()
            require((capture["issue_id"], capture["scope_sha256"], capture["run"])
                    == (issue.id, scope, record.get("run"))
                    and record.get("publication_completion_sha256", pin) == pin,
                    "foo_publication_settlement_original")
            completion = Completion(proof.claim.lease.fence, True, pin)
            original = remote.historical_release_request(completion)
            with release_transition() if release_transition else nullcontext() as current:
                assert_attempt()
                if reserve_release is not None:
                    await _finish_fenced_effect(reserve_release(pin, transition_request_sha256(original)))
                    current()
                    assert_attempt()
                receipt = await asyncio.to_thread(remote.observe_release_in_realm, original, proof.installation_sha256)
                if receipt is None:
                    assert_attempt()
                    effect = asyncio.to_thread(remote.release, completion)
                    if current is None:
                        await effect
                    else:
                        await _finish_fenced_effect(effect)
                    receipt = await asyncio.to_thread(remote.observe_release_in_realm, original, proof.installation_sha256)
                assert_attempt()
                require(type(receipt) is ReleaseReceipt and receipt.completion == completion
                        and receipt.request_id == original.request_id
                        and receipt.request_sha256 == transition_request_sha256(original),
                        "foo_publication_settlement_release")
                if current is not None:
                    current()
                notification = notify_release(proof, receipt, pin)
                if current is None:
                    await notification
                else:
                    await _finish_fenced_effect(notification)
                assert_attempt()
            record.update(phase="complete", publication_completion_sha256=pin)
            owner._save_settlement(issue, record)
            owner._consume_retry(issue.id)
            owner.claimed.discard(issue.id)
            owner._issue_current_state.pop(issue.id, None)
            owner._issue_state_runs.pop(issue.id, None)
            attempt.error = None
            attempt.status = record.get("original_status", "controller-settled")
            owner._finish_worker_bookkeeping(issue, attempt)
            return True
        except (Hold, OSError, ValueError, RuntimeError):
            attempt.error = "Verified publication settlement pending; exact original retained"
            return False

    orchestrator._resume_settlement = resume
