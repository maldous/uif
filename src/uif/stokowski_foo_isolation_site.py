"""Bind actual cold service entry points to their protected installer handoff.

The renderer fixes the role, operation and handoff location before the release
digest exists. The installer writes the direction-specific handoff separately,
after verification. A stale file cannot admit a writer: the seal, enrolled
installer process, current selection and successor receipt are checked live.
"""
from dataclasses import asdict, fields, replace
from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
from time import monotonic
from uuid import UUID

from .effect_authority import pinned_sha
from .handoff_store import Hold, digest, require
from .quota_handoff import token
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from .stokowski_foo_held_cutover import HeldOverlayIntent
from .stokowski_foo_held_transport import HeldReadBinding, _path
from .stokowski_foo_isolation_observer import bind_isolation_observer
from .stokowski_foo_isolation_roles import IsolatedRoleLaunch
from .stokowski_diagnostics import record_diagnostic

ROLES = ('control', 'custody', 'native', 'probe', 'publisher', 'source')
_SITE = 'uif.foo-isolation-site/1'
_HANDOFF = 'uif.foo-isolation-handoff/1'
_LOG = logging.getLogger(__name__)


def _listener_refusal(role, stage, exc, started):
    """Emit bounded local evidence; a bad read must not terminate its listener."""
    try:
        if isinstance(exc, Hold):
            known = ('relay_retirement_unavailable', 'relay_writer_unavailable',
                     'relay_controller_identity', 'relay_controller_boot',
                     'foo_isolation_control_changed', 'foo_held_transport_exclusion',
                     'relay_start_already_recorded', 'foo_held_transport_identity')
            code = exc.args[0] if len(exc.args) == 1 and exc.args[0] in known else 'held'
            kind = 'hold'
        elif isinstance(exc, AssertionError):
            code, kind = 'AssertionError', 'assertion'
        else:
            code, kind = type(exc).__name__, 'local_error'
        trace = exc.__traceback__
        while trace and trace.tb_next:
            trace = trace.tb_next
        check = 'unknown'
        if trace:
            source = Path(trace.tb_frame.f_code.co_filename).stem
            if source.isidentifier() and len(source) <= 80:
                check = f'{source}:{trace.tb_lineno}'
        _LOG.warning('%s', json.dumps({'event': 'foo_isolation_listener_refusal',
            'role': role, 'stage': stage, 'kind': kind, 'code': code, 'check': check},
            sort_keys=True, separators=(',', ':')))
        # This existing bounded diagnostic intentionally carries no request or
        # response material. The structured local line above holds the stable
        # role/stage/code needed to correlate the closed connection.
        record_diagnostic('installer', 'held_read', 'hold', 'installer_unresolved', started,
                          error=exc)
    except Exception:
        pass


def role_enrollment(*, role, role_unit, role_uid, installer_unit, observer_socket,
                    operation_sha256, installation_sha256, direction, projects,
                    custody_issue_id, handoff_path):
    """Render data only. No installer original or writer permit is created."""
    require(role in ROLES and direction in ('forward', 'rollback')
            and role_unit != installer_unit and type(role_uid) is int and 0 <= role_uid < 2**32-1
            and type(projects) in (tuple, list) and len(projects) == 6
            and all(token(p) for p in projects) and list(projects) == sorted(set(projects))
            and 'UIF' in projects and type(custody_issue_id) is str
            and str(UUID(custody_issue_id)) == custody_issue_id,
            'foo_isolation_site_role')
    for unit in (role_unit, installer_unit):
        bind_control_systemd_identity(unit)
    endpoint = _path(observer_socket)
    private_control = role == 'control' and endpoint.parent.name == 'control-read-' + pinned_sha(operation_sha256)[:16]
    require((private_control or endpoint.parent.parent == Path('/run'))
            and endpoint.suffix == '.sock' and len(os.fsencode(endpoint)) < 108
            and _path(handoff_path) != endpoint, 'foo_isolation_site_endpoint')
    return dict(schema=_SITE, role=role, role_unit=role_unit, role_uid=role_uid,
                installer_unit=installer_unit, observer_socket=observer_socket,
                operation_sha256=pinned_sha(operation_sha256),
                installation_sha256=pinned_sha(installation_sha256),
                direction=direction, projects=list(projects), custody_issue_id=custody_issue_id,
                handoff_path=handoff_path)


def _enrollment(path, pin, role):
    doc = protected_record(path)
    require(type(doc) is dict and digest(doc) == pinned_sha(pin) and doc.get('role') == role
            and doc.get('schema') == _SITE, 'foo_isolation_site_enrollment')
    options = {k: v for k, v in doc.items() if k != 'schema'}
    require(role_enrollment(**options) == doc, 'foo_isolation_site_enrollment')
    return doc


def _scope(site, binding, intent, manifest):
    role = site['role']
    require(type(binding) is HeldReadBinding and type(intent) is HeldOverlayIntent
            and binding.units[2] == site['installer_unit']
            and site['direction'] == binding.row['isolated_direction']
            and site['operation_sha256'] == intent.operation_sha256 == binding.row['operation_sha256']
            and site['installation_sha256'] == intent.installation_sha256 == binding.row['installation_sha256']
            and binding.row['release_sha256'] == (intent.successor_release_sha256
                if site['direction'] == 'forward' else intent.inverse_release)
            and _path(site['observer_socket']) not in binding.endpoints
            and binding.barrier.read_immutable_seal_evidence(intent, pinned_sha(manifest)).manifest_sha256
                == manifest, 'foo_isolation_site_scope')
    if role in ('native', 'probe'):
        i = ('native', 'probe').index(role)
        require((site['role_unit'], site['role_uid']) == (binding.units[i], binding.uids[i]),
                'foo_isolation_site_identity')
    else:
        require(site['role_unit'] not in binding.units, 'foo_isolation_site_identity')


def _options(site, binding):
    return dict(endpoint=OwnerEndpoint(_path(site['observer_socket']), 0),
                binding_sha256=binding.pin, **{k: site[k] for k in (
                    'operation_sha256', 'role', 'role_unit', 'role_uid', 'installer_unit', 'custody_issue_id')})


def role_handoff(*, sites, binding, intent, manifest_sha256):
    """Derive one handoff from the exact six reviewed records and sealed operation."""
    require(type(sites) is dict and set(sites) == set(ROLES), 'foo_isolation_site_roster')
    for role, site in sites.items():
        require(role == site['role'] and site == role_enrollment(
            **{k: v for k, v in site.items() if k != 'schema'}), 'foo_isolation_site_enrollment')
        _scope(site, binding, intent, manifest_sha256)
    require(all(len({s[k] for s in sites.values()}) == len(ROLES)
                for k in ('role_unit', 'observer_socket'))
            and all(len({digest(s[k]) for s in sites.values()}) == 1
                    for k in ('handoff_path', 'projects', 'custody_issue_id')),
            'foo_isolation_site_roster')
    return dict(schema=_HANDOFF, intent=asdict(intent), manifest_sha256=manifest_sha256,
                binding_path=str(binding.path), binding_sha256=binding.pin,
                role_pins={k: digest(sites[k]) for k in ROLES})


def bind_isolated_role(path, sha256, role):
    """Called from a pinned wrapper in its own systemd MainPID."""
    site = _enrollment(path, sha256, role)
    handoff = _path(site['handoff_path'])
    entry = protected_record(handoff)
    require(type(entry) is dict and set(entry) == {'schema', 'intent', 'manifest_sha256',
            'binding_path', 'binding_sha256', 'role_pins'} and entry['schema'] == _HANDOFF
            and type(entry['role_pins']) is dict and set(entry['role_pins']) == set(ROLES)
            and entry['role_pins'][role] == sha256
            and len({pinned_sha(p) for p in entry['role_pins'].values()}) == len(ROLES)
            and type(entry['intent']) is dict
            and set(entry['intent']) == {f.name for f in fields(HeldOverlayIntent)},
            'foo_isolation_site_handoff')
    intent = HeldOverlayIntent(**entry['intent'])
    manifest = pinned_sha(entry['manifest_sha256'])
    current = bind_control_systemd_identity(site['role_unit'])
    identity = current()

    def verify():
        require(current() == identity and os.getpid() == identity.pid
                and os.getresuid() == (site['role_uid'],)*3
                and protected_record(path) == site and protected_record(handoff) == entry
                and digest(protected_record(binding.path)) == binding.pin,
                'foo_isolation_site_changed')
        _scope(site, binding, intent, manifest)
        return scope() is True

    binding = HeldReadBinding(path=_path(entry['binding_path']), sha256=entry['binding_sha256'],
                              verify_exclusion=verify)
    _scope(site, binding, intent, manifest)
    _, successor, custody, scope = bind_isolation_observer(**_options(site, binding))
    require(verify(), 'foo_isolation_site_exclusion')
    launch = IsolatedRoleLaunch(binding, intent, manifest, tuple(site['projects']), successor, verify)
    if (role in ('native','probe') and site['direction'] == 'forward'
            and binding.row.get('schema') == 'uif.foo-isolated-readers/3'):
        from .stokowski_foo_isolation_control import bind_role_resume
        resume = (bind_isolation_observer(**_options(site, binding), resume_reader=True)
                  if role == 'native' else None)
        launch = replace(launch, resume=bind_role_resume(launch=launch, role=role,
            folder=handoff.parent, read_custody=custody, read_resume=resume))
    return launch, custody


def bind_installer_observers(*, site_paths, handoff, binding, intent, manifest_sha256,
                             read_successor, read_custody, verify_writer_scope, read_resume=None):
    """Produce six separately authenticated read handlers inside the installer."""
    require(type(site_paths) is dict and set(site_paths) == set(ROLES)
            and type(handoff) is dict and handoff.get('schema') == _HANDOFF,
            'foo_isolation_site_handoff')
    sites = {role: _enrollment(path, handoff['role_pins'][role], role)
             for role, path in site_paths.items()}
    def checked():
        require(role_handoff(sites=sites, binding=binding, intent=intent,
                manifest_sha256=manifest_sha256) == handoff
                and protected_record(sites['native']['handoff_path']) == handoff
                and digest(protected_record(binding.path)) == binding.pin
                and all(protected_record(path) == sites[k] for k, path in site_paths.items())
                and verify_writer_scope() is True, 'foo_isolation_installer_scope')
        return True
    checked()
    def handler(site):
        options = _options(site, binding)
        serve, *_ = bind_isolation_observer(**options, read_successor=read_successor,
            read_custody=read_custody, verify_writer_scope=checked,
            read_resume=read_resume if site['role'] == 'native' else None)
        # The authenticated server brackets every observation with checked().
        return options['endpoint'], serve
    return {role: handler(site) for role, site in sites.items()}


@contextmanager
def _control_listener(endpoint, custody):
    """Dedicated root-owned setgid directory, separate from the installer inbox."""
    import socket
    import stat

    path = endpoint.path
    require(os.getresuid() == (0,)*3 and endpoint.uid == 0
            and type(custody) is tuple and len(custody) == 3
            and all(type(v) is int and v > 0 for v in custody)
            and path.parent.resolve(strict=True) == path.parent
            and all(p.lstat().st_uid == 0 and not p.lstat().st_mode & 0o022 for p in path.parents),
            'foo_control_listener_role')
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        def verify_directory():
            d = os.fstat(directory)
            require((d.st_dev,d.st_ino,d.st_gid) == custody and d.st_uid == 0
                    and stat.S_IMODE(d.st_mode) == 0o2710 and os.path.samestat(d,path.parent.lstat()),
                    'foo_control_listener_directory')
        verify_directory()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            server.bind(str(path))
            node = os.stat(path.name,dir_fd=directory,follow_symlinks=False)
            require(stat.S_ISSOCK(node.st_mode) and (node.st_uid,node.st_gid) == (0,custody[2]),
                    'foo_control_listener_node')
            try:
                verify_directory()
                os.chmod(path.name,0o660,dir_fd=directory)
                current = path.lstat()
                require(os.path.samestat(current,node) and stat.S_IMODE(current.st_mode) == 0o660,
                        'foo_control_listener_node')
                server.listen(8)
                yield server
            finally:
                verify_directory()
                current = os.stat(path.name,dir_fd=directory,follow_symlinks=False)
                require(os.path.samestat(current,node), 'foo_control_listener_replaced')
                os.unlink(path.name,dir_fd=directory)
    finally:
        os.close(directory)


def serve_installer_observations(*, handlers, peer_gid, startup=None, control_directory=None):
    """Serve on process-owned sockets while the enrolled installer holds custody.

    A separate thread per endpoint keeps nested Native custody reads off the
    cold-start handler. A failed peer receives no reply. No request can start,
    stop, resume, switch or publish.
    """
    from contextlib import ExitStack
    from threading import Event, Thread

    from .stokowski_cloudflare.ordinary_owner_transport import _read_deadline
    from .stokowski_foo_process_listener import owner_listener

    @contextmanager
    def serving():
        require(type(handlers) is dict and set(handlers) == set(ROLES)
                and len({endpoint.path for endpoint, _ in handlers.values()}) == len(ROLES)
                and all(type(endpoint) is OwnerEndpoint and callable(handler)
                        for endpoint, handler in handlers.values()), 'foo_isolation_listeners')
        if startup is not None:
            endpoint, read = startup
            require(type(endpoint) is OwnerEndpoint and callable(read)
                    and all(endpoint.path != existing.path for existing, _ in handlers.values()),
                    'foo_isolation_start_listener')
        stop = Event()

        def listen(server, role, handle, cold):
            while not stop.is_set():
                try:
                    conn, _ = server.accept()
                except TimeoutError:
                    continue
                with conn:
                    started = monotonic()
                    try:
                        if cold:
                            handle(conn)
                        else:
                            reply = handle(conn, _read_deadline(conn, 5, limit=4096))
                            conn.settimeout(5)
                            conn.sendall(reply)
                    except (Hold, OSError, ValueError, TypeError, KeyError, AssertionError) as exc:
                        _listener_refusal(role, 'cold' if cold else 'read', exc, started)
                        continue

        with ExitStack() as stack:
            spec = [(role, *value) for role, value in handlers.items()]
            if startup is not None:
                spec.append(('startup', *startup))
            listeners = []
            for role, endpoint, handler in spec:
                if endpoint == handlers['control'][0] and control_directory is not None:
                    server = stack.enter_context(_control_listener(endpoint, control_directory))
                else:
                    server = stack.enter_context(owner_listener(endpoint, peer_gid))
                server.settimeout(0.1)
                listeners.append(Thread(target=listen, args=(server, role, handler,
                    startup is not None and endpoint == startup[0]), daemon=True))
            started = []
            try:
                for worker in listeners:
                    worker.start()
                    started.append(worker)
                yield lambda: not stop.is_set() and all(t.is_alive() for t in listeners)
            finally:
                stop.set()
                for worker in started:
                    worker.join(10)
                require(not any(t.is_alive() for t in started), 'foo_isolation_listener_drain')
    return serving()
