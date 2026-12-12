#!/usr/bin/env python3
"""Render a detached commissioned launcher from the exact accepted #216 launcher."""

import argparse
import ctypes
from hashlib import sha256
from pathlib import Path, PurePosixPath
import os
import re
import stat
from tempfile import TemporaryDirectory

from render_protected_polling_workflow import (
    LEDGER_MEMBER, WORKFLOW_MEMBER, _object, identifiers, render_polling_members,
)

from commissioned_normal_service import check_normal_stage, normal_entry_pins
from compose_remote_native_launch import (
    MAIN_HEADER, NORMAL_ADAPTER_CHECK, NORMAL_NATIVE_SOURCE_CHECK, render_startup, parse_local_authority_socket,
)


PREIMAGE = 'd7fb5ac21f94c2bfec6ce5b6d9c57f5353c43149183a8fcfc5f8c077f9084af8'
PRIOR_STAGE = '/opt/uif-stokowski/uif1313-normal-f96ea4c-candidate'
PRIOR_HEAD = 'f96ea4cd7f94f65ad81082e771e4ffd7a6736874'
PRIOR_TREE = '411a438190e7b5aa7d0ce1813c6da61638ca1e4c'
PRIOR_ADAPTER = 'ea887324746de826b214611a96b4245c1b1b64a086f1dd167a93b54d600a6417'
ORDINARY_PORTS_MEMBER = 'venv/lib/python3.12/site-packages/uif/stokowski_cloudflare/ordinary_owner_ports.py'
_NORMAL_ENTRY = '    guarded_staged_entry(**_StartupArgs)'
_NATIVE_SINKS = '    _NativeSinks(orchestrator, _RemoteComposition)\n'
_NORMAL_OPTIONS = 'configure(runner, orchestrator, publication, **_RemoteComposition.options(),'


def bind_polling_workflow(prefix, stage, members, *, ledger_source, ledger_path, enabled):
    """Bind the existing entry to the exact immutable workflow and old ledger."""
    checked = check_normal_stage(stage)
    live = tuple(sorted(identifiers(enabled)))
    ledger = PurePosixPath(ledger_path)
    if (not ledger.is_absolute() or '..' in ledger.parts or ledger.as_posix() != ledger_path
            or ledger.is_relative_to(checked) or ledger.name != 'ledger.jsonl'
            or type(ledger_source) is not bytes
            or b'DEFAULT_LEDGER_PATH = Path(".stokowski") / "ledger.jsonl"' not in ledger_source
            or b'rel if rel.is_absolute() else base / rel' not in ledger_source
            or WORKFLOW_MEMBER not in members):
        raise ValueError('unrecognized existing native ledger binding')
    rows = _object(members[WORKFLOW_MEMBER][0])['projects']
    identifiers([row['name'] for row in rows])
    if any(type(row.get('paused')) is not bool for row in rows) or set(live) != {
                row['name'] for row in rows if not row['paused']}:
        raise ValueError('native workflow and launcher enabled projects differ')
    workflow = str(Path(checked) / WORKFLOW_MEMBER)
    source = dict(members, **{LEDGER_MEMBER: (ledger_source, 0o444)})
    needle = '    _NativeSinks(orchestrator, _RemoteComposition)\n'
    entry = '    runpy.run_module("stokowski",run_name="__main__")\n'
    if prefix.count(needle) != 1 or prefix.count(entry) != 1 or prefix.index(needle) >= prefix.index(entry):
        raise ValueError('unrecognized protected native startup')
    verify = ''
    for name, (raw, mode) in sorted(source.items()):
        if (name not in {WORKFLOW_MEMBER, LEDGER_MEMBER}
                and not re.fullmatch(r'workflow/prompts/[A-Za-z0-9_.-]+\.md', name)
                or type(raw) is not bytes or not raw or len(raw) > 4*1024*1024 or mode != 0o444):
            raise ValueError('unverified native workflow dependency')
        member = str(Path(checked) / name)
        verify += (f'    if _CHash.sha256(_CRaw(Path({member!r}), 4*1024*1024)).hexdigest()'
                   f' != {sha256(raw).hexdigest()!r}:\n        raise SystemExit(78)\n')
    prefix = prefix.replace(needle, verify + needle)
    return prefix.replace(entry, f"""    from stokowski import ledger as _BoundLedger
    _ledger_class = _BoundLedger.Ledger
    _ledger_descriptor = vars(_ledger_class)['for_workflow']
    _native_ledger = _ledger_class.for_workflow
    _owner_type = orchestrator.Orchestrator
    _native_owner_start = _owner_type.start

    def _bound_ledger(cls, workflow_path, configured=None):
        if configured is None and Path(workflow_path) == Path({workflow!r}):
            configured = {ledger_path!r}
        return _native_ledger(workflow_path, configured)

    async def _bound_owner_start(owner):
        # Native pause only blocks claim capacity, not startup cleanup,
        # tracker polling or reconciliation. Unstarted owners still appear
        # in the configured roster but perform none of those effects.
        if owner.workflow_path == Path({workflow!r}) and owner.project_name not in {live!r}:
            return
        return await _native_owner_start(owner)

    _saved_argv = sys.argv[:]
    _ledger_class.for_workflow = classmethod(_bound_ledger)
    _owner_type.start = _bound_owner_start
    try:
        sys.argv[:] = [sys.argv[0], {workflow!r}]
        runpy.run_module("stokowski",run_name="__main__")
    finally:
        sys.argv[:] = _saved_argv
        _owner_type.start = _native_owner_start
        _ledger_class.for_workflow = _ledger_descriptor
""")



def _bind_ordinary_ports(prefix, startup, stage, pin):
    """Load an exact release member containing client ports, not Control authority."""
    if type(pin) is not str or not re.fullmatch(r'[a-f0-9]{64}', pin):
        raise ValueError('expected reviewed ordinary owner ports digest')
    if (prefix.count(_NATIVE_SINKS) != 1 or prefix.count(_NORMAL_OPTIONS) != 1
            or startup.count(_NORMAL_ENTRY) != 1):
        raise ValueError('unrecognized ordinary native startup wiring')
    prefix = prefix.replace(_NATIVE_SINKS, """    _ordinary_admit, _ordinary_complete, _fresh_issue_selection = _BuildOrdinaryPorts(include_selection=True)
    _NativeSinks(orchestrator, _RemoteComposition, ordinary_completion_signal=_ordinary_complete)
""")
    prefix = prefix.replace(_NORMAL_OPTIONS, _NORMAL_OPTIONS +
                            '\n              ordinary_owner_admission=_ordinary_admit,'
                            '\n              **({} if _fresh_issue_selection is None else '
                            '{"fresh_issue_selection": _fresh_issue_selection}),')
    startup = startup.replace(_NORMAL_ENTRY, f'''    def _BuildOrdinaryPorts(*, include_selection=False):
        from inspect import iscoroutinefunction as _is_async
        _module_name = "uif.stokowski_cloudflare.ordinary_owner_ports"
        _port_path = _GuardedPath({str(Path(stage) / ORDINARY_PORTS_MEMBER)!r})
        try:
            raw = _CRaw(_port_path, 4*1024*1024)
            if _StartupHash.sha256(raw).hexdigest() != {pin!r}:
                raise ValueError("ordinary owner ports pin")
            module = _StartupModule(_module_name)
            module.__file__ = str(_port_path)
            module.__package__ = _module_name.rpartition(".")[0]
            _StartupSys.modules[_module_name] = module
            try:
                exec(compile(raw, str(_port_path), "exec"), module.__dict__)
                ports = module.build_ports(unit=_GuardedStartUnit, stage={Path(stage).name!r})
                if type(ports) is not tuple or len(ports) not in (2, 3):
                    raise ValueError("invalid ordinary owner ports")
                admission, completion = ports[:2]
                selection = None
                if len(ports) == 3:
                    from uif.stokowski_foo_issue_selection import FooFreshIssueSelection
                    selection = ports[2]
                    if type(selection) is not FooFreshIssueSelection or not include_selection:
                        raise ValueError("invalid ordinary fresh issue selection")
                def _async(port):
                    return _is_async(port) or _is_async(getattr(port, "__call__", None))
                if not callable(admission) or not _async(admission):
                    raise ValueError("invalid ordinary admission client port")
                if not callable(completion) or _async(completion):
                    raise ValueError("invalid ordinary completion client port")
                if include_selection:
                    return admission, completion, selection
                return admission, completion
            except BaseException:
                _StartupSys.modules.pop(_module_name, None)
                raise
        except (Exception, SystemExit):
            print("Stokowski commissioned ordinary owner ports are not verified.", file=_StartupSys.stderr)
            raise SystemExit(78) from None
{_NORMAL_ENTRY}''')
    return prefix, startup


def _native_role_options(value):
    if type(value) is not dict or value.keys() - {'config_sha256'} != {
        'schema', 'manifest', 'manifest_sha256', 'site', 'site_sha256', 'recovery_interval'
    } or value['schema'] != 'uif.selected-native-role/1':
        raise ValueError('expected reviewed selected Native role binding')
    for name in ('manifest', 'site'):
        raw = value[name]
        if type(raw) is not str:
            raise ValueError('expected protected selected Native input path')
        path = PurePosixPath(raw)
        if not path.is_absolute() or '..' in path.parts or path.as_posix() != raw or path == PurePosixPath('/'):
            raise ValueError('expected protected selected Native input path')
        pin = value[name + '_sha256']
        if type(pin) is not str or not re.fullmatch(r'[a-f0-9]{64}', pin):
            raise ValueError('expected reviewed selected Native input digest')
    if type(value['recovery_interval']) is not int or not 1 <= value['recovery_interval'] <= 3600:
        raise ValueError('expected approved selected Native recovery interval')
    config_pin = value.get('config_sha256')
    if 'config_sha256' in value and (type(config_pin) is not str
                                    or not re.fullmatch(r'[a-f0-9]{64}', config_pin)):
        raise ValueError('expected reviewed selected Native config digest')
    return {name: item for name, item in value.items() if name not in ('schema', 'config_sha256')}


def _bind_selected_native_role(prefix, binding):
    entry = '        runpy.run_module("stokowski",run_name="__main__")\n'
    owner_start = '        return await _native_owner_start(owner)\n'
    if prefix.count(entry) != 1 or prefix.count(owner_start) != 1:
        raise ValueError('unrecognized selected Native entry')
    options = _native_role_options(binding)
    config = ''
    if 'config_sha256' in binding:
        config = (f"        import os as _ordinary_role_os\n"
                  f"        _ordinary_role_os.environ['UIF_FOO_NATIVE_CONFIG_SHA256']"
                  f" = {binding['config_sha256']!r}\n")
    registered = prefix.replace(owner_start, '''        # Orchestrator.start() is the single authoritative first workflow load.
        # Register only after that load succeeds, because Native's broker reads
        # owner.cfg.tracker.  Restore the unwrapped loader before start
        # continues so later reloads remain the conductor's normal behavior.
        _ordinary_load_workflow = owner._load_workflow
        _ordinary_registered = False
        def _ordinary_load_then_register():
            nonlocal _ordinary_registered
            errors = _ordinary_load_workflow()
            if not errors and not _ordinary_registered:
                _ordinary_registered = True
                owner._load_workflow = _ordinary_load_workflow
                _RemoteComposition.register_ordinary_native_owner(owner)
            return errors
        owner._load_workflow = _ordinary_load_then_register
        try:
            return await _native_owner_start(owner)
        finally:
            owner._load_workflow = _ordinary_load_workflow
''')
    if binding['manifest'] == '/etc/uif/ordinary-uif1348/native-role.json':
        ready = "        try:\n            return await _native_owner_start(owner)\n"
        if registered.count(ready) != 1:
            raise ValueError('unrecognized UIF Native lifecycle')
        registered = registered.replace(ready, '''        try:
            if owner.project_name != 'UIF':
                return await _native_owner_start(owner)
            from uif.stokowski_cloudflare.assess_observer_lifecycle import mount_native_assess_observers
            import subprocess as _observer_process

            def _owner_pid(service):
                return int(_observer_process.check_output(
                    ('/usr/bin/systemctl', 'show', '-p', 'MainPID', '--value', service),
                    text=True, timeout=3).strip())

            with mount_native_assess_observers(
                    composition=_RemoteComposition, publication=publication, owner=owner,
                    control_pid=lambda: _owner_pid('uif1348-control.service'),
                    broker_pid=lambda: _owner_pid('uif-local-authority-candidate.service')):
                return await _native_owner_start(owner)
''')
    return registered.replace(entry, f'''{config}        from uif.stokowski_cloudflare.ordinary_role_launch import serve_selected_native_role
        with serve_selected_native_role(composition=_RemoteComposition, **{options!r}):
            runpy.run_module("stokowski",run_name="__main__")
''')


def compose(source, stage, pins, *, commissioned_source, managed_codex_pin, polling=None,
            ordinary_owner_ports_pin=None, ordinary_native_role=None, local_socket=None):
    if sha256(source).hexdigest() != PREIMAGE:
        raise ValueError('Unrecognized #216 commissioned launcher bytes')
    stage = check_normal_stage(stage)
    if stage == PRIOR_STAGE:
        raise ValueError('Expected a new commissioned stage')
    if len(pins) != 6 or not all(type(pin) is str and re.fullmatch('[a-f0-9]{64}', pin)
                                 for pin in (*pins, managed_codex_pin)):
        raise ValueError('Expected reviewed package and owner member digests')

    body = source.decode()
    prefix, header, previous = body.partition(MAIN_HEADER)
    if (not header or MAIN_HEADER in previous
            or not all(marker in previous for marker in (PRIOR_STAGE, PRIOR_HEAD, PRIOR_TREE, PRIOR_ADAPTER))
            or not previous.rstrip().endswith('guarded_staged_entry(**_StartupArgs)')
            or '_NativeSinks(orchestrator, _RemoteComposition)' not in prefix):
        raise ValueError('Unrecognized #216 commissioned entry layout')

    # The approved prefix keeps the native entry and its authority behavior.
    # Retarget only the prior stage and the existing launcher adapter pin.
    prefix = re.sub(re.escape(PRIOR_STAGE) + r"(?=/|['\"])", stage, prefix)
    prefix = prefix.replace(PRIOR_ADAPTER, pins[0])
    if PRIOR_STAGE in prefix:
        raise ValueError('Unrecognized #216 stage reference')
    if polling is not None:
        prefix = bind_polling_workflow(prefix, stage, **polling)
    startup = render_startup(stage, pins, normal_entry_pins(stage, *commissioned_source, local_socket=local_socket),
                             NORMAL_NATIVE_SOURCE_CHECK, NORMAL_ADAPTER_CHECK,
                             repr(Path(stage).name), managed_codex_pin, local_socket=local_socket)
    if ordinary_owner_ports_pin is not None:
        if polling is None:
            raise ValueError('ordinary owner ports require reviewed polling scope')
        prefix, startup = _bind_ordinary_ports(prefix, startup, stage, ordinary_owner_ports_pin)
    if ordinary_native_role is not None:
        if ordinary_owner_ports_pin is None:
            raise ValueError('selected Native role requires reviewed ordinary owner ports')
        prefix = _bind_selected_native_role(prefix, ordinary_native_role)
    rendered = (prefix + startup + previous[len(previous.rstrip()):]).encode()
    compile(rendered, 'commissioned-forward-launch.py', 'exec')
    return rendered


POLLING_SCHEMA = 'uif.protected-polling-inputs/1'
_INPUT_LIMIT = 4 * 1024 * 1024


def _pinned_input(directory_fd, name, expected, limit=_INPUT_LIMIT):
    if type(expected) is not str or not re.fullmatch(r'[a-f0-9]{64}', expected):
        raise ValueError('expected reviewed polling input digest')
    fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC,
                 dir_fd=directory_fd)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError('expected bounded regular polling input')
        raw = stream.read(limit + 1)
    if len(raw) != info.st_size or sha256(raw).hexdigest() != expected:
        raise ValueError('reviewed polling input digest differs')
    return raw


def reviewed_polling_inputs(manifest, manifest_sha256, stage):
    """Read a fixed-name evidence closure pinned by the existing review."""
    manifest = Path(manifest).absolute()
    if (manifest.name != 'polling-inputs.json'
            or manifest.parent.resolve(strict=True) != manifest.parent):
        raise ValueError('expected fixed reviewed polling manifest path')
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    directory = os.open(manifest.parent, flags)
    try:
        value = _object(_pinned_input(directory, manifest.name, manifest_sha256, 64 * 1024))
        if (value.keys() - {'max_concurrent_agents', 'project_caps'} != {
                'schema', 'stage', 'enabled', 'ledger_path', 'baseline_sha256',
                'roster_sha256', 'ledger_source_sha256', 'prompts'}
                or 'max_concurrent_agents' in value and type(value['max_concurrent_agents']) is not int
                or 'project_caps' in value and type(value['project_caps']) is not dict
                or value['schema'] != POLLING_SCHEMA or value['stage'] != check_normal_stage(stage)
                or type(value['ledger_path']) is not str or type(value['prompts']) is not dict
                or len(value['prompts']) > 128 or any(
                    not re.fullmatch(r'prompts/[A-Za-z0-9_.-]+\.md', name)
                    for name in value['prompts'])):
            raise ValueError('invalid reviewed polling manifest')
        enabled = tuple(sorted(identifiers(value['enabled'])))
        baseline = _pinned_input(directory, 'baseline.json', value['baseline_sha256'])
        roster = _pinned_input(directory, 'roster.json', value['roster_sha256'])
        ledger_source = _pinned_input(directory, 'ledger.py', value['ledger_source_sha256'])
        prompts = {}
        if value['prompts']:
            prompt_dir = os.open('prompts', flags, dir_fd=directory)
            try:
                for name, pin in value['prompts'].items():
                    prompts[name] = _pinned_input(prompt_dir, name.split('/')[1], pin)
            finally:
                os.close(prompt_dir)
        members = render_polling_members(baseline, roster, enabled, prompts,
                                         max_concurrent_agents=value.get('max_concurrent_agents'),
                                         project_caps=value.get('project_caps'))
        return {'members': members, 'ledger_source': ledger_source,
                'ledger_path': value['ledger_path'], 'enabled': enabled}
    finally:
        os.close(directory)


def _publish_fragment(output, launcher, polling, *, ordinary_owner_ports=None):
    """Atomically publish a detached, immutable package fragment on Linux."""
    output = Path(output).absolute()
    if (any(output.is_relative_to(tree) for tree in (
            '/opt/uif-stokowski', '/var/lib/uif-stokowski', '/etc/systemd'))
            or output.parent.resolve(strict=True) != output.parent):
        raise ValueError('expected private detached output parent')
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    directory = os.open(output.parent, flags)
    try:
        parent = os.fstat(directory)
        if (parent.st_uid != os.geteuid() or parent.st_mode & 0o022
                or not output.name):
            raise ValueError('expected private local output parent')
        values = {**polling['members'], LEDGER_MEMBER: (polling['ledger_source'], 0o444),
                  'launch.py': (launcher, 0o444)}
        if ordinary_owner_ports is not None:
            values[ORDINARY_PORTS_MEMBER] = (ordinary_owner_ports, 0o444)
        with TemporaryDirectory(prefix='.polling-fragment-', dir=output.parent) as temporary:
            draft = Path(temporary) / 'fragment'
            draft.mkdir(mode=0o700)
            for name, (raw, mode) in sorted(values.items()):
                leaf = draft / name
                leaf.parent.mkdir(parents=True, exist_ok=True)
                with leaf.open('xb') as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fchmod(stream.fileno(), mode)
                    os.fsync(stream.fileno())
            for folder, _, _ in os.walk(draft, topdown=False):
                folder_fd = os.open(folder, flags)
                try:
                    os.fchmod(folder_fd, 0o755)
                    os.fsync(folder_fd)
                finally:
                    os.close(folder_fd)
            rename = ctypes.CDLL(None, use_errno=True).renameat2
            rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
            rename.restype = ctypes.c_int
            if rename(-100, os.fsencode(draft), directory, os.fsencode(output.name), 1):
                reason = ctypes.get_errno()
                raise OSError(reason, os.strerror(reason), output)
            os.fsync(directory)
    finally:
        os.close(directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('preimage', 'stage', 'launcher_pin', 'composition_pin', 'transport_pin',
                 'source_pin', 'native_pin', 'turn_pin', 'output'):
        parser.add_argument(name)
    parser.add_argument('--commissioned-source', nargs=2, metavar=('HEAD', 'TREE'), required=True)
    parser.add_argument('--managed-codex-pin', required=True)
    parser.add_argument('--polling-inputs', metavar='POLLING-INPUTS.JSON',
                        help='render a detached polling fragment in the new output directory')
    parser.add_argument('--polling-inputs-sha256', metavar='REVIEWED_SHA256')
    parser.add_argument('--ordinary-owner-ports', metavar='REVIEWED_PATH',
                        help='include the pinned client-only release member in the detached fragment')
    parser.add_argument('--ordinary-owner-ports-sha256', metavar='REVIEWED_SHA256')
    parser.add_argument('--ordinary-native-role', metavar='REVIEWED_BINDING_JSON')
    parser.add_argument('--ordinary-native-role-sha256', metavar='REVIEWED_SHA256')
    parser.add_argument('--local-authority-socket', nargs=3, metavar=('PATH', 'PEER_UID', 'DIRECTORY_UID'))
    args = parser.parse_args()
    if (args.polling_inputs is None) != (args.polling_inputs_sha256 is None):
        parser.error('--polling-inputs and --polling-inputs-sha256 are required together')
    if ((args.ordinary_owner_ports is None) != (args.ordinary_owner_ports_sha256 is None)
            or args.ordinary_owner_ports is not None and args.polling_inputs is None):
        parser.error('ordinary owner ports path and digest require reviewed polling inputs')
    if ((args.ordinary_native_role is None) != (args.ordinary_native_role_sha256 is None)
            or args.ordinary_native_role is not None and args.ordinary_owner_ports is None):
        parser.error('selected Native role path and digest require reviewed ordinary owner ports')
    pins = (args.launcher_pin, args.composition_pin, args.transport_pin,
            args.source_pin, args.native_pin, args.turn_pin)
    kwargs = {'commissioned_source': args.commissioned_source,
              'managed_codex_pin': args.managed_codex_pin,
              'local_socket': parse_local_authority_socket(args.local_authority_socket)}
    if args.polling_inputs is None:
        rendered = compose(Path(args.preimage).read_bytes(), args.stage, pins, **kwargs)
        with Path(args.output).open('xb') as stream:
            stream.write(rendered)
        return
    polling = reviewed_polling_inputs(args.polling_inputs, args.polling_inputs_sha256, args.stage)
    ports = None
    if args.ordinary_owner_ports is not None:
        path = Path(args.ordinary_owner_ports).absolute()
        if path.parent.resolve(strict=True) != path.parent:
            raise ValueError('expected exact reviewed ordinary owner ports path')
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            ports = _pinned_input(fd, path.name, args.ordinary_owner_ports_sha256)
            compile(ports, 'ordinary_owner_ports.py', 'exec')
        finally:
            os.close(fd)
    native_role = None
    if args.ordinary_native_role is not None:
        path = Path(args.ordinary_native_role).absolute()
        if path.parent.resolve(strict=True) != path.parent:
            raise ValueError('expected exact reviewed selected Native binding path')
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            native_role = _object(_pinned_input(fd, path.name, args.ordinary_native_role_sha256, 8192))
        finally:
            os.close(fd)
    rendered = compose(Path(args.preimage).read_bytes(), args.stage, pins, polling=polling,
                       ordinary_owner_ports_pin=args.ordinary_owner_ports_sha256,
                       ordinary_native_role=native_role, **kwargs)
    _publish_fragment(args.output, rendered, polling, ordinary_owner_ports=ports)


if __name__ == '__main__':
    main()
