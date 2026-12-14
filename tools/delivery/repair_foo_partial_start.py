"""One-time repair of import order after an interrupted, pre-Native group start.

The original package and manager requests remain immutable. Only the five
enrolled Python loaders have reviewed replacements. The original release and
supplementary package are both required for every effective-state read.
"""
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path

from uif.effect_authority import pinned_sha
from uif.handoff_store import digest, require, wire
from uif.stokowski_cloudflare.native_composition import _handoff_directory, _publish_private_original
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_isolation_artifacts import _json, _read
from uif.stokowski_foo_isolation_file_switch import _write
from uif.stokowski_foo_isolation_service_owner import _read_unit, _start

ORDER = ('probe', 'source', 'custody', 'publisher', 'installer')
ORIGINALS = ('intent', 'held-apply', 'native-stop-forward', 'native-stopped-forward',
             'held-switch-forward', 'service-group-stop-forward', 'service-group-start-forward')


def corrected(role, raw):
    """Initialize the enrolled Control module before its generated adapter is imported."""
    require(role in ORDER and type(raw) is bytes, 'foo_repair_role')
    root = b'sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))'
    old = root.replace(b'.parents[2]', b'.parent') if role in ('custody','publisher') else root
    if role == 'installer':
        old = root.replace(b'"', b"'")
    control = b'from uif.stokowski_cloudflare import ordinary_foo_control_site as _isolated_control'
    require(raw.splitlines().count(old) == 1 and raw.count(b'sys.path.insert(') == 1
            and control not in raw and raw.count(old) == 1, 'foo_repair_preimage')
    result = raw.replace(old, root + b'\n' + control)
    compile(result, role+'.py', 'exec', dont_inherit=True)
    return result


def package(manifest_path, manifest_sha256, directory):
    manifest = _json(_read(manifest_path, manifest_sha256))
    layout = manifest['directions']['forward']
    rows, payloads = {}, {}
    for role in ORDER:
        target = Path(layout['roles'][role]['launcher'])
        require(target == directory.parent.parent / directory.name / 'forward' / 'tools' / 'delivery'
                / (role+'.py'), 'foo_repair_target')
        image = manifest['members'][str(target)]['forward']
        pin = image['artifact']['sha256']
        before = _read(image['artifact']['path'], pin, image['custody'])
        after = corrected(role, before)
        rows[role] = dict(target=str(target), before=pin, after=sha256(after).hexdigest(),
                          custody=image['custody'])
        payloads[role] = after
    return rows, payloads


def _scope(directory):
    return {name:digest(protected_record(directory/(name+'.json'))) for name in ORIGINALS}


def _put(folder, name, row, guard):
    with _handoff_directory(folder) as fd:
        _publish_private_original(fd, name+'.json', wire(row), prefix='.owner-repair-', before_publish=guard)
    require(protected_record(folder/(name+'.json')) == row, 'foo_repair_receipt')


def _inactive(role, state):
    require(not state.job and not state.pid and not state.processes
            and (state.active,state.sub) == (('failed','failed') if role in ('custody','installer')
                                             else ('inactive','dead')), 'foo_repair_parked')


def _live(current, old):
    require(current.unit == old.unit and current.invocation and current.invocation != old.invocation
            and current.active == 'active' and current.sub == 'running' and not current.job
            and current.pid > 0 and current.pid in current.processes and current.part_of == old.part_of,
            'foo_repair_live')


def place_and_start(*, manifest_path, manifest_sha256, operation_directory, folder,
                    approval, approval_sha256, check_exclusion, qualify, read_unit=_read_unit, start=_start):
    """Offline-qualified, one-shot commissioning. Each role is entered once before its start."""
    require(digest(approval) == pinned_sha(approval_sha256) and approval['schema']=='uif.foo-owner-repair/1'
            and approval['manifest_sha256']==manifest_sha256 and approval['order']==list(ORDER)
            and approval['operation_sha256']==sha256(operation_directory.name.encode()).hexdigest()
            and approval['originals']==_scope(operation_directory)
            and set(approval['parked'])==set(ORDER), 'foo_repair_approval')
    rows, payloads = package(manifest_path, manifest_sha256, operation_directory)
    require(rows==approval['launchers'], 'foo_repair_package')
    prior = protected_record(operation_directory/'service-group-stop-forward.json')['states']
    units = {role:prior[role][0]['unit'] for role in ORDER}
    old = {role:read_unit(units[role]) for role in ORDER}
    for role, state in old.items():
        _inactive(role,state)
        require(state.invocation == approval['parked'][role] and state.unit==units[role],
                'foo_repair_incarnation')
    started, placed = {}, set()
    def guard():
        require(check_exclusion() is True and _scope(operation_directory)==approval['originals']
                and set(os.listdir(operation_directory))=={name+'.json' for name in ORIGINALS},
                'foo_repair_scope')
        for role, row in rows.items():
            _read(row['target'],row['after' if role in placed else 'before'],row['custody'])
            current = read_unit(units[role])
            if role not in started:
                require(current==old[role], 'foo_repair_changed')
            else:
                _live(current,old[role])
                require((current.pid,current.invocation)==started[role], 'foo_repair_changed')
    guard()
    require(not os.listdir(folder), 'foo_repair_replay')
    _put(folder,'approval',approval,guard)
    for role in ORDER:
        guard()
        row = rows[role]
        _write(Path(row['target']),payloads[role],row['custody'])
        placed.add(role)
    guard()
    require(qualify(rows) is True, 'foo_repair_qualification')
    for role in ORDER:
        action = dict(approval_sha256=approval_sha256,role=role,unit=units[role],
                      prior=old[role].invocation,launcher_sha256=rows[role]['after'])
        _put(folder,'start-'+role,action,guard)
        guard()
        start(units[role])
        current = read_unit(units[role])
        _live(current,old[role])
        started[role] = current.pid,current.invocation
        guard()
        _put(folder,'started-'+role,dict(action_sha256=digest(action),pid=current.pid,
                                        invocation=current.invocation),guard)
    guard()
    terminal = dict(approval_sha256=approval_sha256,group_start_sha256=approval['originals']['service-group-start-forward'],
                    processes={k:list(v) for k,v in started.items()})
    _put(folder,'terminal',terminal,guard)
    return terminal


@dataclass(frozen=True)
class OwnerRepair:
    group_start_sha256: str
    terminal_sha256: str
    verify: object
    project: object


def bind_owner_repair(*, folder, approval_sha256, terminal_sha256, operation_directory,
                      manifest_path, manifest_sha256, verify_exclusion, cold_probe=None, service_group=None):
    """Bind the immutable partial-start repair to its original live processes.

    ``cold_probe`` is deliberately not a general reconciliation hook.  A
    separately enrolled cold-recovery reader may supply it to attest one new
    Probe incarnation only.  Its exact call contract is ``cold_probe(state,
    terminal['processes']['probe']) -> True``.  It never changes the original
    terminal or authorizes a changed launcher or any other role.
    """
    require(cold_probe is None or callable(cold_probe), 'foo_repair_cold_probe')
    rows, _ = package(manifest_path,manifest_sha256,operation_directory)
    approval = protected_record(folder/'approval.json')
    terminal = protected_record(folder/'terminal.json')
    group_pin = _scope(operation_directory)['service-group-start-forward']
    require(digest(approval)==pinned_sha(approval_sha256) and digest(terminal)==pinned_sha(terminal_sha256)
            and approval['schema']=='uif.foo-owner-repair/1' and approval['launchers']==rows
            and approval['order']==list(ORDER) and approval['manifest_sha256']==manifest_sha256
            and approval['operation_sha256']==sha256(operation_directory.name.encode()).hexdigest()
            and approval['originals']==_scope(operation_directory)
            and terminal['approval_sha256']==approval_sha256 and terminal['group_start_sha256']==group_pin
            and set(terminal['processes'])==set(ORDER), 'foo_repair_terminal')
    prior = protected_record(operation_directory/'service-group-stop-forward.json')['states']
    correction=None
    if 'correction_sha256' in terminal:
        _, prior, receipts, existing, _, rows = _correction_context(
            folder,operation_directory,manifest_path,manifest_sha256,approval_sha256)
        correction=protected_record(folder/'installer-correction.json')
        require(digest(correction)==terminal['correction_sha256']
                and all(terminal['processes'][k]==v for k,v in existing.items())
                and not os.path.lexists(folder/'started-installer.json'),'foo_repair_installer_scope')
        corrected_action=_correction_action(correction,prior,rows,receipts,approval_sha256)

    expected_processes = terminal['processes']
    for role in ORDER:
        expected = expected_processes[role]
        require(type(expected) is list and len(expected) == 2
                and type(expected[0]) is int and expected[0] > 0
                and type(expected[1]) is str and expected[1], 'foo_repair_terminal')

    def verify():
        require(verify_exclusion() is True and approval==protected_record(folder/'approval.json')
                and terminal==protected_record(folder/'terminal.json')
                and approval['originals']==_scope(operation_directory), 'foo_repair_drift')
        if correction is not None:
            require(protected_record(folder/'installer-correction.json')==correction
                    and all(digest(protected_record(folder/(k+'.json')))==v for k,v in receipts.items())
                    and not os.path.lexists(folder/'started-installer.json'),'foo_repair_drift')
        units=tuple(prior[k][0]['unit'] for k in rows)
        states=service_group(units) if service_group is not None else {u:_read_unit(u) for u in units}
        for role,row in rows.items():
            state = states[prior[role][0]['unit']]
            expected = expected_processes[role]
            actual = [state.pid,state.invocation]
            require(state.unit == prior[role][0]['unit'] and not state.job,'foo_repair_identity')
            if role=='probe' and cold_probe is not None and state.active=='inactive':
                require(state.sub=='dead' and not state.processes and not state.pid
                        and cold_probe(state,expected) is True,'foo_repair_cold_probe')
            else:
                require(state.active=='active' and state.sub=='running'
                        and state.pid in state.processes,'foo_repair_identity')
                if role == 'probe' and actual != expected:
                    require(cold_probe is not None and state.pid != expected[0]
                            and state.invocation != expected[1]
                            and cold_probe(state, expected) is True, 'foo_repair_cold_probe')
                else:
                    require(actual == expected, 'foo_repair_identity')
            _read(row['target'],row['after'],row['custody'])
            action = dict(approval_sha256=approval_sha256,role=role,unit=prior[role][0]['unit'],
                          prior=approval['parked'][role],launcher_sha256=row['after'])
            if role=='installer' and correction is not None:
                action=corrected_action
                role='corrected-installer'
            pid, invocation = terminal['processes'][action['role']]
            require(action==protected_record(folder/('start-'+role+'.json'))
                    and protected_record(folder/('started-'+role+'.json'))==dict(
                        action_sha256=digest(action),pid=pid,invocation=invocation)
                    and invocation != action['prior'], 'foo_repair_identity')
        return True

    def project(members):
        verify()
        updated = dict(members)
        for row in rows.values():
            name = row['target']
            require(members[name]==dict(sha256=row['before'],custody=row['custody']),
                    'foo_repair_preimage')
            updated[name] = dict(sha256=row['after'],custody=row['custody'])
        return updated

    verify()
    return OwnerRepair(group_pin,terminal_sha256,verify,project)


def installer_correction(payload):
    """Keep the real site constructor and all peer checks. Park until its peer exists."""
    marker = b'    site = bind_foo_install_site(config=config, profile_path=args.profile,'
    require(payload.count(marker) == 1 and b'waiting for enrolled Native' not in payload,
            'foo_repair_installer_preimage')
    addition = b"""    if not args.check:
        import os, time
        from uif.handoff_store import Hold, digest, require
        from uif.stokowski_cloudflare.remote_authority import protected_record
        from uif.stokowski_foo_admission_publication_transport import bind_control_systemd_identity
        bind_foo_install_site(config=config, profile_path=args.profile,
            profile_sha256=args.profile_sha256, check_only=True)
        profile = protected_record(args.profile)
        require(digest(profile) == args.profile_sha256, 'foo_install_site_profile')
        probe = protected_record(Path(profile['probe_profile_path']))
        require(digest(probe) == profile['probe_profile_sha256'], 'foo_install_site_probe_agreement')
        installer = bind_control_systemd_identity(profile['installer_unit'])
        peer = bind_control_systemd_identity(profile['native_unit'])
        independent = bind_control_systemd_identity(probe['owner_unit'])
        principal, observer = installer(), independent()
        require(principal.pid == os.getpid() and principal.pid != observer.pid
                and os.getresuid() == (0,0,0), 'foo_install_site_changed')
        print('waiting for enrolled Native', flush=True)
        # This hint avoids spawning systemctl children in an otherwise parked
        # service group. Only the authenticated manager read authorizes entry.
        group = Path('/sys/fs/cgroup/system.slice') / profile['native_unit'] / 'cgroup.procs'
        while True:
            if group.is_file():
                try:
                    peer()
                    break
                except Hold as error:
                    if str(error) != 'foo_admission_control_process':
                        raise
            time.sleep(0.35)
        require(installer() == principal and independent() == observer
                and protected_record(args.profile) == profile, 'foo_install_site_changed')
"""
    result = payload.replace(marker, addition+marker)
    compile(result,'installer.py','exec',dont_inherit=True)
    return result


def _correction_context(folder, operation_directory, manifest_path, manifest_sha256, approval_sha256):
    rows, payloads = package(manifest_path,manifest_sha256,operation_directory)
    approval = protected_record(folder/'approval.json')
    require(digest(approval)==pinned_sha(approval_sha256) and approval['launchers']==rows
            and approval['manifest_sha256']==manifest_sha256 and approval['order']==list(ORDER)
            and approval['schema']=='uif.foo-owner-repair/1'
            and approval['operation_sha256']==sha256(operation_directory.name.encode()).hexdigest()
            and approval['originals']==_scope(operation_directory),'foo_repair_scope')
    prior = protected_record(operation_directory/'service-group-stop-forward.json')['states']
    receipts, existing = {'approval':approval_sha256}, {}
    for role in ORDER:
        action = dict(approval_sha256=approval_sha256,role=role,unit=prior[role][0]['unit'],
                      prior=approval['parked'][role],launcher_sha256=rows[role]['after'])
        require(protected_record(folder/('start-'+role+'.json'))==action,'foo_repair_identity')
        receipts['start-'+role]=digest(action)
        if role!='installer':
            record=protected_record(folder/('started-'+role+'.json'))
            require(record['action_sha256']==digest(action) and record['invocation']!=action['prior'],
                    'foo_repair_identity')
            receipts['started-'+role]=digest(record)
            existing[role]=[record['pid'],record['invocation']]
    payload=installer_correction(payloads['installer'])
    updated=dict(rows['installer'],after=sha256(payload).hexdigest())
    return approval, prior, receipts, existing, payload, dict(rows,installer=updated)


def _correction_action(correction, prior, rows, receipts, approval_sha256):
    failure=correction['failure']
    require(correction['schema']=='uif.foo-installer-correction/1'
            and correction['approval_sha256']==approval_sha256
            and correction['receipts']==receipts and correction['launcher']==rows['installer']
            and failure['unit']==prior['installer'][0]['unit']
            and failure['action_sha256']==receipts['start-installer']
            and failure['pid']>0 and failure['status']==1
            and failure['reason']=='foo_admission_control_process'
            and failure['invocation'] and correction['authorization'],
            'foo_repair_installer_scope')
    return dict(correction_sha256=digest(correction),role='installer',unit=failure['unit'],
                prior=failure['invocation'],launcher_sha256=rows['installer']['after'])


def finish_installer(*, folder, operation_directory, manifest_path, manifest_sha256, approval_sha256,
                     correction, correction_sha256, check_exclusion, read_failure, qualify,
                     read_unit=_read_unit, start=_start):
    """Complete only a proved pre-listen installer failure. Never retry a missing acknowledgement."""
    approval,prior,receipts,existing,payload,rows = _correction_context(
        folder,operation_directory,manifest_path,manifest_sha256,approval_sha256)
    require(digest(correction)==pinned_sha(correction_sha256),'foo_repair_installer_scope')
    action=_correction_action(correction,prior,rows,receipts,approval_sha256)
    unit=action['unit']
    old=read_unit(unit)
    _inactive('installer',old)
    require(old.invocation==action['prior']!=approval['parked']['installer'],'foo_repair_incarnation')
    placed=False
    def guard():
        require(check_exclusion() is True and _scope(operation_directory)==approval['originals']
                and set(os.listdir(operation_directory))=={n+'.json' for n in ORIGINALS}
                and all(digest(protected_record(folder/(k+'.json')))==v for k,v in receipts.items()),
                'foo_repair_scope')
        for role,row in rows.items():
            _read(row['target'],row['after'] if placed else approval['launchers'][role]['after'],row['custody'])
            state=read_unit(prior[role][0]['unit'])
            if role in existing:
                require([state.pid,state.invocation]==existing[role] and state.active=='active'
                        and state.sub=='running' and state.pid in state.processes and not state.job,
                        'foo_repair_changed')
            else:
                require(state==old and read_failure()==correction['failure'],'foo_repair_failed_identity')
    guard()
    require(set(os.listdir(folder))=={n+'.json' for n in receipts},'foo_repair_replay')
    _put(folder,'installer-correction',correction,guard)
    receipts=dict(receipts,**{'installer-correction':correction_sha256})
    guard()
    row=rows['installer']
    _write(Path(row['target']),payload,row['custody'])
    placed=True
    guard()
    require(qualify(row) is True,'foo_repair_qualification')
    _put(folder,'start-corrected-installer',action,guard)
    receipts['start-corrected-installer']=digest(action)
    guard()
    start(unit)
    current=read_unit(unit)
    _live(current,old)
    existing['installer']=[current.pid,current.invocation]
    guard()
    success=dict(action_sha256=digest(action),pid=current.pid,invocation=current.invocation)
    _put(folder,'started-corrected-installer',success,guard)
    receipts['started-corrected-installer']=digest(success)
    terminal=dict(approval_sha256=approval_sha256,correction_sha256=correction_sha256,
                  group_start_sha256=approval['originals']['service-group-start-forward'],processes=existing)
    _put(folder,'terminal',terminal,guard)
    return terminal
