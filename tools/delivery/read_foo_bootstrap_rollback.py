"""Read the paused forward cohort before entering the reviewed inverse."""
from dataclasses import asdict, replace
from time import time
import os

from uif.effect_authority import pinned_sha
from uif.handoff_store import digest, require
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_admission_publication_transport import (
    ControlProcessIdentity, bind_control_systemd_identity,
)
from uif.stokowski_foo_held_cutover import HeldReadback, custody_sha256
from uif.stokowski_foo_held_installer import bind_foo_isolated_startup_reads
from uif.stokowski_foo_isolation_issuer import IsolationStopEvidence, validate_isolation_entry


def bind_read_foo_bootstrap_rollback(*, intent, manifest_sha256, operation_directory, capture_sha256,
                                     projects, forward_owners, verify_installer_exclusion, clock=time):
    """Defer all forward-original reads until after verified forward startup."""
    capture = pinned_sha(capture_sha256)
    binding = forward_owners.binding
    native = bind_control_systemd_identity(binding.units[0])
    require(binding.row['isolated_direction']=='forward', 'foo_bootstrap_rollback_direction')

    def forward():
        require(verify_installer_exclusion() is True, 'foo_bootstrap_rollback_exclusion')
        marker = protected_record(operation_directory/'held-switch-forward.json')
        action = protected_record(operation_directory/'native-start-forward.json')
        terminal = protected_record(operation_directory/'native-started-forward.json')
        entry = protected_record(operation_directory/'held-apply.json')
        identity = ControlProcessIdentity(**terminal['process'])
        require(marker['schema']=='uif.foo-isolation-switch/1' and marker['direction']=='forward'
                and marker['operation_sha256']==intent.operation_sha256
                and marker['intent_sha256']==digest(asdict(intent))
                and marker['manifest_sha256']==manifest_sha256
                and marker['predecessor_invocation']==intent.predecessor_invocation
                and marker['stop_entry_sha256']==digest(entry) and entry['capture_sha256']==capture
                and marker['release_sha256']==intent.successor_release_sha256
                and marker['binding_sha256']==binding.pin
                and marker['checkpoint_sha256']==forward_owners.checkpoint_sha256
                and marker['selection_sha256']==binding.row['selection_sha256']
                and action['schema']=='uif.foo-isolation-native-start-action/1'
                and action['operation_sha256']==intent.operation_sha256 and action['direction']=='forward'
                and action['entry_sha256']==digest(marker) and action['unit']==binding.units[0]
                and action['previous_invocation']==intent.predecessor_invocation
                and action['previous_pid']!=identity.pid and identity.invocation!=intent.predecessor_invocation
                and terminal['schema']=='uif.foo-isolation-native-started/1'
                and terminal['action_sha256']==digest(action)
                and terminal['launcher_sha256']==action['launcher_sha256']
                and pinned_sha(terminal['argv_sha256'])
                and terminal['receipt']==dict(operation_sha256=intent.operation_sha256,direction='forward',
                    entry_sha256=digest(marker),invocation=identity.invocation,**{k:marker[k] for k in
                        ('release_sha256','selection_sha256','binding_sha256','checkpoint_sha256',
                         'stop_entry_sha256','stop_receipt_sha256')})
                and verify_installer_exclusion() is True, 'foo_bootstrap_rollback_terminal')
        return identity,digest(terminal)

    def invocation():
        return forward()[0].invocation

    def read(_reobserve=True):
        identity,terminal = forward()
        require(native()==identity, 'foo_bootstrap_rollback_invocation')
        pending = operation_directory/'held-rollback.json'
        if not os.path.lexists(pending):
            _,observe = bind_foo_isolated_startup_reads(intent=intent,manifest_sha256=manifest_sha256,
                operation_directory=operation_directory,projects=projects,owners=forward_owners,
                verify_installer_exclusion=verify_installer_exclusion)
            value = observe()
            require(not os.path.lexists(pending), 'foo_bootstrap_rollback_changed')
        else:
            # After the issuer persists its rollback hold it repeats the
            # pre-stop read. The forward epoch still owns this idle process.
            # Never reopen the startup server or accept a second stop.
            def inputs():
                require(verify_installer_exclusion() is True and not any(os.path.lexists(
                        operation_directory/name) for name in ('held-resume.json','native-stop-rollback.json',
                        'held-switch-rollback.json')), 'foo_bootstrap_rollback_entered')
                original = protected_record(operation_directory/'intent.json')
                first = protected_record(operation_directory/'held-apply.json')
                current = protected_record(pending)
                for phase,row in (('apply',first),('rollback',current)):
                    validate_isolation_entry(row,intent=intent,manifest=manifest_sha256,
                                             original=original,barrier=binding.barrier,phase=phase)
                require(current['predecessor_invocation']==identity.invocation
                        and first['capture_sha256']==current['capture_sha256']==capture,
                        'foo_bootstrap_rollback_changed')
                return first,current
            first,current = inputs()
            def entries():
                require(inputs()==(first,current), 'foo_bootstrap_rollback_changed')
                return (first,)
            value = forward_owners._observe(intent,manifest_sha256,projects,'forward',entries)
            require(entries()==(first,) and value.accounting_epoch==current['accounting_epoch']
                    and value.accounting_baseline==current['accounting_baseline'],
                    'foo_bootstrap_rollback_changed')
        require(type(value) is HeldReadback and value.invocation==identity.invocation
                and value.installation_sha256==intent.installation_sha256
                and value.release_sha256==intent.successor_release_sha256
                and value.paused_projects==projects and custody_sha256(value)==intent.custody_sha256
                and value.epoch_live_effects==value.epoch_model_calls==0
                and value.accounting_epoch is not None and value.accounting_baseline is not None
                and forward()==(identity,terminal) and native()==identity,
                'foo_bootstrap_rollback_readback')
        proof = asdict(value)
        proof.pop('observed_at')
        result = IsolationStopEvidence(capture,intent.custody_sha256,value.invocation,value.observed_at,
            projects,value.accounting_epoch,value.accounting_baseline,None,digest([terminal,proof]),
            value.active_workers,value.active_writes,value.release_sha256)
        if _reobserve:
            observed_now = clock()
            require(type(observed_now) in (int, float) and result.observed_at <= observed_now,
                    'foo_bootstrap_rollback_readback')
            current = read(False)
            current_now = clock()
            require(type(current_now) in (int, float) and current.observed_at <= current_now
                    and (current.observed_at > result.observed_at
                         if observed_now - result.observed_at > 5 else current.observed_at >= result.observed_at)
                    and replace(current, observed_at=result.observed_at) == result,
                    'foo_bootstrap_rollback_readback')
            return current
        return result

    return read,invocation
