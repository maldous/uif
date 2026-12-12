"""The enrolled SOURCE service's bounded, paused, first-plan retirement."""
from contextlib import contextmanager
from dataclasses import asdict
from hashlib import sha256
from http.client import HTTPConnection
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import time

from .effect_authority import pinned_sha
from .handoff_store import Hold, decode, digest, require
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from .stokowski_cloudflare.ordinary_foo_control_host_binding import _CONFIG as CONTROL_CONFIG
from .stokowski_cloudflare.ordinary_foo_native_host_binding import _CONFIG as NATIVE_CONFIG
from .stokowski_foo_retirement_material import validate_retirement_material
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from .stokowski_foo_retirement_fence import FILE_ENV, PIN_ENV, SCHEMA, retirement_lock

_ROLES = {'native', 'control', 'publisher', 'candidate', 'standby', 'source'}


def _path(raw):
    require(type(raw) is str and raw.startswith('/') and not raw.startswith('//')
            and raw != '/' and '..' not in Path(raw).parts and str(Path(raw)) == raw,
            'foo_retirement_path')
    return Path(raw)


def _pinned(ref):
    require(type(ref) is dict and set(ref) == {'path', 'sha256'}, 'foo_retirement_reference')
    value = protected_record(_path(ref['path']))
    require(digest(value) == pinned_sha(ref['sha256']), 'foo_retirement_material')
    return value


def _has_open_file(proc, path):
    key = path.stat()
    for entry in (proc / 'fd').iterdir():
        try:
            if os.path.samestat(key, entry.stat()):
                return True
        except FileNotFoundError:
            continue
    return False


def _listener(proc, path):
    # Each receiver can have its own network namespace.
    rows = [fields[6] for line in (proc / 'net/unix').read_bytes().splitlines()
            if len(fields := line.split(maxsplit=7)) == 8 and fields[7] == os.fsencode(path)
            and fields[3:6] == [b'00010000', b'0001', b'01']]
    info = path.lstat()
    require(len(rows) == 1 and stat.S_ISSOCK(info.st_mode) and info.st_uid == 0
            and os.path.samestat(info, (proc / 'root' / path.relative_to('/')).stat())
            and any(os.readlink(entry) == 'socket:[' + rows[0].decode('ascii') + ']'
                    for entry in (proc / 'fd').iterdir() if entry.is_symlink()),
            'foo_retirement_listener')


def _participant(role, row, uid, fence, database, enrollment):
    from .stokowski_foo_retirement_closure import verify_retirement_closure
    require(type(row) is dict and set(row) == {'unit', 'pid', 'invocation', 'argv_sha256'},
            'foo_retirement_participant')
    observe = bind_control_systemd_identity(row['unit'])
    identity = observe()
    require((identity.pid, identity.invocation) == (row['pid'], row['invocation']),
            'foo_retirement_invocation')
    proc = Path('/proc') / str(identity.pid)
    require(proc.stat().st_uid == uid
            and sha256((proc / 'cmdline').read_bytes()).hexdigest() == pinned_sha(row['argv_sha256']),
            'foo_retirement_process')
    # Compare only public enrollment settings. Native binds its material in
    # the reviewed launcher after exec, outside the initial proc environment.
    expected = {k: os.environ[k] for k in (FILE_ENV, PIN_ENV)}
    if role == 'control':
        expected['UIF_FOO_CONTROL_CONFIG_SHA256'] = enrollment['control_material']['sha256']
    keys = {key.encode() for key in expected}
    selected = [item for item in (proc / 'environ').read_bytes().split(b'\0')
                if item.partition(b'=')[0] in keys]
    require(sorted(selected) == sorted((k + '=' + v).encode() for k, v in expected.items())
            and os.path.samestat(fence.stat(), (proc / 'root' / fence.relative_to('/')).stat()),
            'foo_retirement_participant_fence')
    require(verify_retirement_closure(role=role, proc=proc, members=enrollment['closures'][role],
            native_pin=enrollment['native_material']['sha256'],
            native_socket=_path(enrollment['socket_roots']['candidate']) / 'native.sock') is True,
            'foo_retirement_closure')
    if database is not None:
        for name in ('native.sock', 'control.sock'):
            _listener(proc, _path(enrollment['socket_roots'][role]) / name)
        children = [child for thread in (proc / 'task').iterdir()
                    for child in (thread / 'children').read_text().split()]
        require(len(children) == 1 and _has_open_file(proc, fence), 'foo_retirement_receiver')
        engine = Path('/proc') / children[0]
        require(_has_open_file(engine, fence) and _has_open_file(engine, database),
                'foo_retirement_engine')
    if role == 'source':
        require(identity.pid == os.getpid(), 'foo_retirement_source')
    require(observe() == identity, 'foo_retirement_process_changed')


def _native_state(pid):
    # The same loopback listener and kernel ownership check as the Foo installer.
    def listener():
        sockets = set()
        for line in Path('/proc/net/tcp').read_bytes().splitlines()[1:]:
            fields = line.split()
            if fields[1] == b'0100007F:1075' and fields[3] == b'0A':
                sockets.add('socket:[' + fields[9].decode('ascii') + ']')
        require(len(sockets) == 1 and any(os.readlink(fd) in sockets for fd in
                (Path('/proc') / str(pid) / 'fd').iterdir() if fd.is_symlink()),
                'foo_retirement_native_listener')

    listener()
    connection = HTTPConnection('127.0.0.1', 4213, timeout=3)
    try:
        connection.request('GET', '/api/v1/state')
        response = connection.getresponse()
        require(response.status == 200, 'foo_retirement_native_status')
        state = decode(response.read(4 * 1024 * 1024 + 1), limit=4 * 1024 * 1024)
    finally:
        connection.close()
    listener()
    return state


def _idle(state, issue, identifier, expected):
    projects, pool = state['projects'], state['pool']
    names = sorted(p['name'] for p in projects)
    require('UIF' in names and len(names) == len(set(names))
            and all(p['paused'] is True and p['counts']['tracked_tasks'] == 0
                    and p['counts']['gates'] == p['counts']['queued'] == 0 for p in projects)
            and state['gates'] == state['queued'] == [] and state['counts']['gates'] == 0 and pool['global_running'] == 0
            and sorted(p['name'] for p in pool['projects']) == names
            and all(p['paused'] is True and p['running'] == 0 for p in pool['projects']), 'foo_retirement_reservations')
    running, retries = state['running'], state['retrying']
    require(type(running) is list and type(retries) is list
            and all(row['status'] == 'settling' for row in running)
            and all(row['issue_id'] != issue and row['issue_identifier'] != identifier
                    for row in running + retries), 'foo_retirement_pending')
    held = sorted([r['project_name'], r['issue_id'], r['issue_identifier'], r['session_id'],
                   r['status'], r['state_name']] for r in running)
    saved = sorted([r['project_name'], r['issue_id'], r['issue_identifier'], r['attempt'],
                    r['error']] for r in retries)
    require(digest(dict(projects=names, settling=held, retries=saved)) == pinned_sha(expected),
            'foo_retirement_holds')


class RetirementOwner:
    """Read only independently provisioned clearance for this exact rotation."""

    def __init__(self, config, profile, enrollment, enrollment_sha256):
        self.config = config
        self.profile = profile
        self.reference = {'path': str(enrollment), 'sha256': enrollment_sha256}
        row = self.enrollment = _pinned(self.reference)
        require(set(row) == {'schema', 'installation_sha256', 'release_sha256', 'fence_sha256',
                'native_material', 'control_material', 'clearances', 'units', 'databases',
                'closures', 'socket_roots'}
                and (row['schema'], row['installation_sha256'], row['release_sha256']) ==
                ('uif.foo-retirement-enrollment/1', config.installation_sha256, config.release_sha256)
                and pinned_sha(row['fence_sha256']) == os.environ.get(PIN_ENV)
                and set(row['units']) == _ROLES and len(set(row['units'].values())) == len(_ROLES)
                and row['units']['native'] == profile['native_unit']
                and row['units']['source'] == profile['source_unit']
                and row['units']['control'] == config.control_unit
                and set(row['closures']) == _ROLES
                and set(row['databases']) == set(row['socket_roots']) == {'candidate', 'standby'}
                and len({_path(root) for root in row['socket_roots'].values()}) == 2
                and _path(row['control_material']['path']) == CONTROL_CONFIG
                and _path(row['native_material']['path']) == NATIVE_CONFIG, 'foo_retirement_enrollment')
        self.fence = _path(os.environ.get(FILE_ENV))
        self.clearances = _path(row['clearances'])
        self.databases = {k: _path(v) for k, v in row['databases'].items()}
        require(len(set(self.databases.values())) == 2, 'foo_retirement_alias')
        self.native = _pinned(row['native_material'])
        self.control = _pinned(row['control_material'])
        endpoint = OwnerEndpoint(_path(row['socket_roots']['candidate']) / 'control.sock', 0)
        _, _, self.records = validate_retirement_material(config=config, control=self.control,
            native=self.native, authority_endpoint=endpoint)
        roots = (config.plan_heads, config.plan_records, config.stage_policies, self.records,
                 config.admission_leaves, config.publisher_journal, config.workspace_root,
                 *self.databases.values(), self.fence, _path(self.reference['path']))
        require(all(not self.clearances.is_relative_to(root) and not root.is_relative_to(self.clearances)
                    for root in roots), 'foo_retirement_clearance_overlap')

    def original(self, hint):
        subject = digest(asdict(hint))
        row = protected_record(self.clearances / ('clearance-' + subject + '.json'))
        require(set(row) == {'schema', 'subject_sha256', 'rotation_sha256', 'enrollment_sha256',
                'participants', 'inventory_sha256', 'holds_sha256', 'issue_identifier'}
                and row['schema'] == 'uif.foo-retirement-clearance/1'
                and row['subject_sha256'] == subject
                and row['enrollment_sha256'] == self.reference['sha256']
                and re.fullmatch(r'UIF-[1-9][0-9]*', row['issue_identifier'])
                and set(row['participants']) == _ROLES
                and len({p['pid'] for p in row['participants'].values()}) == len(_ROLES)
                and len({p['invocation'] for p in row['participants'].values()}) == len(_ROLES)
                and all(row['participants'][k]['unit'] == self.enrollment['units'][k] for k in _ROLES),
                'foo_retirement_clearance')
        return row

    @contextmanager
    def guard(self, hint, rotation, grants, identifiers):
        from .stokowski_foo_retirement_custody import verify_retirement_custody
        from .stokowski_foo_retirement_stores import verify_retirement_stores
        approval = self.original(hint)
        identifier = approval['issue_identifier']
        require(os.getresuid() == (0, 0, 0) and hint.project == 'UIF'
                and approval['rotation_sha256'] == digest(rotation)
                and identifiers == (identifier, identifier)
                and all(g.scope.key.issue_id == hint.issue_id for g in grants),
                'foo_retirement_binding')
        config, enrolled = self.config, self.enrollment
        uids = dict(native=config.native_workspace_endpoint.uid, control=config.control_endpoint.uid)
        def verify_idle():
            for role, identity in approval['participants'].items():
                _participant(role, identity, uids.get(role, 0), self.fence, self.databases.get(role), enrolled)
            _idle(_native_state(approval['participants']['native']['pid']),
                  hint.issue_id, identifier, approval['holds_sha256'])
            require(verify_retirement_stores(databases=self.databases, issue_id=hint.issue_id,
                    installation=config.installation_sha256, epoch=self.control['coordinator_epoch']) is True
                    and verify_retirement_custody(config=config, hint=hint, control=self.control,
                    native=self.native, issue_identifier=identifier, grants=grants,
                    inventory_sha256=pinned_sha(approval['inventory_sha256'])) is True,
                    'foo_retirement_occupied')

        # Do not take the exclusive lock on a known-busy host. Re-read every
        # predicate under exclusion and at each durable mutation boundary.
        verify_idle()
        with retirement_lock(exclusive=True) as current:
            deadline = time.monotonic() + 15
            def check():
                require(time.monotonic() < deadline and current() == dict(schema=SCHEMA,
                        installation_sha256=config.installation_sha256, release_sha256=config.release_sha256)
                        and _pinned(self.reference) == enrolled and self.original(hint) == approval
                        and _pinned(enrolled['control_material']) == self.control
                        and _pinned(enrolled['native_material']) == self.native, 'foo_retirement_drift')
                verify_idle()
                require(time.monotonic() < deadline, 'foo_retirement_timeout')
                return True
            yield check

    async def reconcile(self, site):
        for hint in tuple(site.candidates()):
            try:
                approval = self.original(hint)
                rotation = site._rotation_original(approval['subject_sha256'])
                if rotation is None or digest(rotation) != approval['rotation_sha256']:
                    continue
                completed = site._completed_rotation(hint)
                try:
                    matched = site.matched_heads(hint)
                except Hold as error:
                    if str(error) != 'foo_metadata_owner_stale_head':
                        raise
                    matched = 0
                if completed is not None:
                    if matched < 2:
                        await site.prelaunch()
                        return
                    continue
                if matched == 2:
                    pair = site._paired_approvals(hint, roots=(site.approval_root, site.stage_root))
                    if tuple(p['approved_policy_sha256'] for p in pair) == (
                            rotation['plan_policy_sha256'], rotation['stage_policy_sha256']):
                        continue
            except (ValueError, OSError, KeyError, TypeError):
                continue
            # One attempted mutation per tick, including a held operation.
            try:
                if await site.retire_expired(hint, guard=self.guard):
                    await site.prelaunch()
            except (ValueError, OSError, KeyError, TypeError, sqlite3.Error, subprocess.SubprocessError):
                # Missing or uncertain evidence cannot authorize replacement.
                return
            return
