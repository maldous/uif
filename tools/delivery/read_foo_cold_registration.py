"""Rebind a completed cold Native registration without issuing another start.

The cold commissioning sequence is deliberately append-only.  This reader is
for the narrow post-registration interruption: it rebuilds the in-memory
``ColdRecovery`` projection only after every durable receipt, the original
Native terminal, and the still-running cohort agree.  It observes manager identities and cannot start a unit.
"""
import os
from hashlib import sha256

from uif.effect_authority import pinned_sha
from uif.handoff_store import digest, require
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity

_REGISTERED_ROLES = ('accounting', 'feed', 'probe', 'native')


def _row(path):
    value = protected_record(path)
    require(type(value) is dict, 'foo_cold_registered_receipt')
    return value


def _old_terminal(cold):
    """Validate the one original Native registration used by this recovery."""
    action = _row(cold.directory / 'native-start-forward.json')
    terminal = _row(cold.directory / 'native-started-forward.json')
    marker = _row(cold.directory / 'held-switch-forward.json')
    receipt = terminal.get('receipt') if type(terminal) is dict else None
    receipt_keys = ('operation_sha256', 'direction', 'entry_sha256', 'invocation', 'release_sha256',
                    'selection_sha256', 'binding_sha256', 'checkpoint_sha256', 'stop_entry_sha256',
                    'stop_receipt_sha256')
    require(digest(marker) == cold.originals.get('held-switch-forward') == action.get('entry_sha256')
            and marker['operation_sha256'] == action['operation_sha256']
            and marker['direction'] == action['direction']
            and marker['checkpoint_sha256'] == cold.approval['checkpoint']
            and marker['stop_entry_sha256'] == action['stop_entry_sha256']
            and marker['stop_receipt_sha256'] == action['stop_receipt_sha256']
            and digest(action) == cold.originals.get('native-start-forward')
            and terminal == cold.old
            and digest(terminal) == cold.originals.get('native-started-forward')
            and type(action) is dict and action.get('schema') == 'uif.foo-isolation-native-start-action/1'
            and action.get('direction') == 'forward' and action.get('unit') == cold.group.units['native']
            and set(terminal) == {'schema', 'action_sha256', 'process', 'argv_sha256',
                                  'launcher_sha256', 'receipt'}
            and terminal['schema'] == 'uif.foo-isolation-native-started/1'
            and terminal['action_sha256'] == digest(action)
            and terminal['launcher_sha256'] == action.get('launcher_sha256')
            and pinned_sha(terminal['argv_sha256']) and pinned_sha(terminal['launcher_sha256'])
            and type(receipt) is dict and set(receipt) == set(receipt_keys)
            and receipt == dict(operation_sha256=action.get('operation_sha256'),
                                direction=action.get('direction'), entry_sha256=action.get('entry_sha256'),
                                invocation=terminal['process'].get('invocation'),
                                **{key: marker[key] for key in receipt_keys[4:]}),
            'foo_cold_registered_original')
    return ControlProcessIdentity(**terminal['process'])


def bind_registered(cold, registered_pin, *, probe_correction=None, accounting_repair=None,
                    qualified_pin=None, held_resume_pin=None):
    """Restore an already-completed registered cold cohort into ``cold``.

    ``registered_pin`` is an independently supplied protected-record digest.
    All earlier records are reconstructed in their original order, so a stale
    or substituted registration cannot turn a partial start into a restart.
    """
    require(accounting_repair is None or probe_correction is not None, 'foo_cold_accounting_scope')
    pin = pinned_sha(registered_pin)
    require(cold.phase == 'initial' and not cold.pins and not cold.live
            and not cold.consumed and not cold.passed and not cold.qualified,
            'foo_cold_registered_replay')
    require(type(cold.approval) is dict and digest(cold.approval) == cold.pin
            and type(cold.old) is dict and type(cold.originals) is dict,
            'foo_cold_registered_original')
    old_identity = _old_terminal(cold)

    roles = _REGISTERED_ROLES
    require(set(roles) <= set(cold.group.units) and set(roles) <= set(cold.group.previous),
            'foo_cold_registered_roles')
    expected_names = ('approval', 'stop', 'stopped', *sum(
        ((f'start-{role}', f'started-{role}') for role in roles), ()), 'registered')
    require((qualified_pin is None) == (held_resume_pin is None), 'foo_cold_qualified_scope')
    qualified = None if qualified_pin is None else pinned_sha(qualified_pin)
    resume_pin = None if held_resume_pin is None else pinned_sha(held_resume_pin)
    if qualified is not None:
        expected_names += ('qualified',)
    require(set(os.listdir(cold.folder)) == {name + '.json' for name in expected_names},
            'foo_cold_registered_scope')

    pins = {}
    approval = _row(cold.folder / 'approval.json')
    require(approval == cold.approval, 'foo_cold_registered_approval')
    pins['approval'] = cold.pin

    stop = _row(cold.folder / 'stop.json')
    expected_stop = dict(approval=cold.pin, unit=cold.group.units['native'],
                         previous=cold.old['process'], linked=list(roles[:-1]))
    require(stop == expected_stop, 'foo_cold_registered_stop')
    pins['stop'] = digest(stop)

    stopped = _row(cold.folder / 'stopped.json')
    require(type(stopped.get('exits', None)) in (dict, type(None))
            and {key for key in stopped if key != 'exits'} == {'action', 'previous'}
            and stopped['action'] == pins['stop'] and stopped['previous'] == cold.old['process'],
            'foo_cold_registered_stopped')
    pins['stopped'] = digest(stopped)

    live = {}
    for role in roles:
        start = _row(cold.folder / ('start-' + role + '.json'))
        expected_start = dict(approval=cold.pin, role=role, unit=cold.group.units[role],
                              previous=list(cold.group.previous[role]), receipts=digest(pins))
        require(start == expected_start, 'foo_cold_registered_start')
        pins['start-' + role] = digest(start)
        started = _row(cold.folder / ('started-' + role + '.json'))
        owner = started.get('owner')
        require(set(started) == {'action', 'owner'} and started['action'] == pins['start-' + role]
                and type(owner) is list and len(owner) == 2 and type(owner[0]) is int
                and owner[0] > 0 and type(owner[1]) is str and owner[1]
                and owner[0] != cold.group.previous[role][0]
                and owner[1] != cold.group.previous[role][1], 'foo_cold_registered_started')
        live[role] = owner
        pins['started-' + role] = digest(started)

    registered = _row(cold.folder / 'registered.json')
    expected_registered = dict(
        approval=cold.pin,
        previous_terminal=cold.originals['native-started-forward'],
        processes=live,
        argv_sha256=cold.old['argv_sha256'],
        launcher_sha256=cold.old['launcher_sha256'],
        handshake=True,
        checkpoint_sha256=cold.approval.get('checkpoint'),
        receipts=digest(pins),
    )
    require(digest(registered) == pin and registered == expected_registered
            and pinned_sha(registered['checkpoint_sha256']), 'foo_cold_registered_terminal')

    # Check the running process after the complete append-only chain has been
    # authenticated.  Neither this reader nor coverage has a start capability.
    native = cold.native()
    require([native.pid, native.invocation] == live['native']
            and native != old_identity, 'foo_cold_registered_native')
    cold.pins.update(pins, registered=pin)
    cold.phase = 'native'
    cold.live.update(live)
    cold.consumed = True
    cold.passed = True
    if probe_correction is not None:
        # The immutable registration still names the original pair. Only its
        # complete, separately pinned terminal may project newer identities.
        from tools.delivery.read_foo_probe_correction import bind_probe_correction
        if accounting_repair is not None:
            probe_correction = dict(probe_correction, accounting_repair=accounting_repair)
        require(bind_probe_correction(cold, **probe_correction) is cold,
                'foo_cold_registered_correction')
    if qualified is not None:
        row = _row(cold.folder / 'qualified.json')
        latest = (getattr(cold, 'feed_correction', None) or getattr(cold, 'accounting_correction', None)
                  or getattr(cold, 'correction', None))
        require(latest is not None and type(getattr(latest, 'receipts', None)) is dict
                and 'terminal' in latest.receipts, 'foo_cold_qualified_receipt')
        terminal_pin = latest.receipts['terminal']
        resume = _row(cold.directory / 'held-resume.json')
        retained = resume.get('retained')
        original = _row(cold.directory / 'intent.json')
        applied = _row(cold.directory / 'held-apply.json')
        switched = _row(cold.directory / 'held-switch-forward.json')
        intent = applied.get('intent')
        require(digest(row) == qualified and digest(resume) == resume_pin and type(retained) is dict
                and set(row) == {'registered','readback','repair_sha256','invocation','accounting_epoch','accounting_baseline'}
                and set(resume) == {'schema','operation_sha256','original_sha256','manifest_sha256',
                    'control_sha256','selection_sha256','stop_entry_sha256','switch_entry_sha256',
                    'custody_sha256','retained'}
                and all(pinned_sha(resume[k]) for k in resume if k.endswith('_sha256'))
                and resume['switch_entry_sha256'] == cold.originals['held-switch-forward']
                and resume['stop_entry_sha256'] == cold.originals['held-apply']
                and resume['original_sha256'] == cold.originals['intent'] == digest(original)
                and resume['stop_entry_sha256'] == digest(applied) == switched.get('stop_entry_sha256')
                and resume['switch_entry_sha256'] == digest(switched)
                and type(intent) is dict and digest(intent) == original.get('held_intent_sha256')
                and original.get('operation') == cold.directory.name
                and resume['manifest_sha256'] == original.get('manifest') == applied.get('manifest_sha256')
                and resume['control_sha256'] == original.get('successor_control_sha256')
                and resume['selection_sha256'] == switched.get('selection_sha256')
                and resume['custody_sha256'] == intent.get('custody_sha256')
                and resume['operation_sha256'] == intent.get('operation_sha256') == switched.get('operation_sha256')
                and row['registered'] == pin and row['repair_sha256'] == terminal_pin
                and row['invocation'] == live['native'][1]
                and row['accounting_epoch'] == retained.get('accounting_epoch')
                and row['accounting_baseline'] == retained.get('accounting_baseline')
                and resume.get('schema') == 'uif.foo-isolated-resume/1'
                and set(retained) == {'invocation','accounting_epoch','accounting_baseline',
                    'retained_projection_sha256','settlements_sha256','reservations_sha256'}
                and retained['invocation'] == row['invocation']
                and all(pinned_sha(retained[k]) for k in retained if k.endswith('_sha256'))
                and resume.get('operation_sha256') == sha256(cold.directory.name.encode()).hexdigest()
                and all(pinned_sha(row[key]) for key in ('readback','repair_sha256','accounting_epoch','accounting_baseline')),
                'foo_cold_qualified_receipt')
        cold.pins['qualified'] = qualified
        cold.held_resume_pin = resume_pin
        cold.qualified = True
    require(cold.coverage() is True and cold.native() == native, 'foo_cold_registered_coverage')
    return cold
