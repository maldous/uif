"""Read the exact applied terminal original using the enrolled owner evidence."""
import asyncio
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

from .effect_authority import pinned_sha
import time
from .stokowski_diagnostics import record_diagnostic
from .handoff_store import digest, require
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_native_terminal_settlement import NativeTerminalOriginal, NativeTerminalReceipt


def bind_foo_retired_terminal_reader(*, publication, resolve_policy, read_journal, observe_destination,
                                     read_deployed_acceptance):
    """Join local originals to two independent no-write destination observations."""
    require(all(callable(fn) for fn in (resolve_policy, read_journal, observe_destination,
                                        read_deployed_acceptance)), 'foo_retired_terminal_readers')

    def local(hint, proof):
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project == 'UIF'
                and type(proof) is NormalDeliveryContinuation and
                (proof.assignment.scope.key.issue_id, proof.assignment.scope_sha256) ==
                (hint.issue_id, hint.scope_sha256), 'foo_retired_terminal_locator')
        record = publication.read(proof.workspace, Path('.stokowski/settlement.json'))
        require(type(record) is dict and record.get('phase') == 'complete'
                and record.get('terminal_retired') is True and record.get('state') == 'publish'
                and (record.get('issue_id'), record.get('scope_sha256')) ==
                (hint.issue_id, hint.scope_sha256), 'foo_retired_terminal_checkpoint')
        original = NativeTerminalOriginal(**record['native_terminal_original'])
        receipt = NativeTerminalReceipt(**record['native_terminal_receipt'])
        require((original.project, original.repository, original.issue_id, original.scope_sha256,
                 original.issue_identifier, original.candidate, original.run)
                == ('UIF', proof.assignment.source.repository, hint.issue_id, hint.scope_sha256,
                    proof.candidate.binding.issue, proof.candidate.binding.candidate, proof.candidate.binding.run)
                and record.get('terminal_readback') == {'id': original.issue_id, 'state': original.target_state}
                and receipt.operation == original.operation and receipt.original_sha256 == digest(asdict(original))
                and receipt.outcome == 'applied', 'foo_retired_terminal_original')
        # Trust only the enrolled policy observer to select the authorized
        # state and per-original marker; the journal may not choose them.
        policy, target, marker = resolve_policy(original)
        pin = pinned_sha(policy)
        intent = read_journal(original.operation + '.1')
        ack = read_journal(original.operation + '.2')
        applied = read_journal(original.operation + '.6')
        require(type(intent) is dict and type(applied) is dict and digest(applied) == receipt.receipt_sha256
                and intent.get('original') == asdict(original) and intent.get('policy_sha256') == pin
                and applied.get('intent') == intent and applied.get('ack') == ack
                and (ack is None or ack.get('original_sha256') == receipt.original_sha256)
                and all((read_journal(original.operation + suffix) or {}).get('outcome') != 'denied'
                        for suffix in ('.8', '.9')), 'foo_retired_terminal_assignment')
        assignment = {'stateId': target, 'addedLabelIds': [marker['id']]}
        require(intent.get('assignment') == assignment and intent.get('marker') == marker
                and read_journal(original.operation + '.7') ==
                {'original_sha256': receipt.original_sha256, 'assignment': assignment},
                'foo_retired_terminal_submission')
        actor = intent.get('actor_id')
        require(type(actor) is str and str(UUID(actor)) == actor and read_journal(pin + '.0') ==
                {'policy_sha256': pin, 'actor_id': actor}, 'foo_retired_terminal_actor')
        return record, original, receipt, intent, ack, applied, actor, target, marker

    async def read(hint, proof):
        started = time.monotonic()
        first = await asyncio.to_thread(local, hint, proof)
        record, original, receipt, intent, ack, applied, actor, target, marker = first
        deployed = await read_deployed_acceptance(original)
        require(type(deployed) is dict and set(deployed) == {'schema', 'acceptance', 'canonical_sha256'}
                and deployed['schema'] == 'uif.retired-terminal-deployment-evidence/1'
                and deployed['acceptance'] == intent.get('acceptance'), 'foo_retired_terminal_deployment')
        pinned_sha(deployed['canonical_sha256'])
        async def destination():
            actor_id, observed, retained_marker = await observe_destination(original)
            require(actor_id == actor and observed['issue']['state'] ==
                    {'id': target, 'name': original.target_state, 'type':'completed'}
                    and marker['id'] in {row['id'] for row in observed['issue']['labels']['nodes']}
                    and retained_marker == marker, 'foo_retired_terminal_destination')
            baseline = intent['baseline']
            history = [row for key, row in observed['history'].items() if baseline['history'].get(key) != row
                       and (row.get('fromStateId') or row.get('toStateId')
                            or marker['id'] in (row.get('addedLabelIds') or []))]
            require(len(history) == 1 and history[0].get('actorId') == actor
                    and marker['id'] in (history[0].get('addedLabelIds') or [])
                    and history[0].get('toStateId') in {None, target}, 'foo_retired_terminal_history')
            event = history[0]
            require(applied == {'intent': intent, 'ack': ack, 'history': event, 'target_state_id': target,
                'assignment_proven': True, 'first_transition_attributed':
                    event.get('fromStateId') == baseline['issue']['state']['id'] and event.get('toStateId') == target},
                'foo_retired_terminal_assignment_changed')
        await destination()
        await destination()
        require(await read_deployed_acceptance(original) == deployed
                and await asyncio.to_thread(local, hint, proof) == first, 'foo_retired_terminal_changed')
        record_diagnostic("native-linear-owner", "linear-done", "verified", "owner-attributed-destination-readback", started, operation=original.operation)
        return {'original': asdict(original), 'receipt': asdict(receipt), 'settlement_sha256': digest(record),
                'linear_assignment_sha256': digest(applied), 'deployment_proof': deployed}

    return read



def bind_foo_retired_owner_inputs(*, publication, query_owner, project_id, team_id,
                                 resolve_policy, read_journal, read_deployed_acceptance):
    """Share the same selected policy between original and destination checks."""
    from .stokowski_foo_linear_terminal_destination import bind_foo_linear_terminal_destination

    observe = bind_foo_linear_terminal_destination(query_owner=query_owner,
        project_id=project_id, team_id=team_id, resolve_policy=resolve_policy)
    return bind_foo_retired_terminal_reader(publication=publication, resolve_policy=resolve_policy,
        read_journal=read_journal, observe_destination=observe,
        read_deployed_acceptance=read_deployed_acceptance)


def bind_foo_retired_terminal_observer(*, composition, publication, owner, owner_loop, read_retired_terminal):
    """Bridge the synchronous Native listener to its already-enrolled owner loop."""
    from .stokowski_normal_terminal_completion import build_native_normal_terminal_completion

    require(callable(owner_loop), 'foo_retired_terminal_owner_loop')
    capture = build_native_normal_terminal_completion(composition=composition,
        publication=publication, owner=owner, read_retired_terminal=read_retired_terminal)

    def observe(hint):
        loop = owner_loop(hint)
        require(loop.is_running() and not loop.is_closed(), 'foo_retired_terminal_owner_loop')
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        require(running is not loop, 'foo_retired_terminal_listener_loop')
        request = asyncio.run_coroutine_threadsafe(capture(hint), loop)
        try:
            return request.result(timeout=55)
        except TimeoutError:
            request.cancel()
            raise

    return observe
