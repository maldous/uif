"""Run one commissioned Foo listener under its enrolled system account."""

import argparse
from contextlib import contextmanager
from dataclasses import asdict
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import signal
import stat
import sys
from threading import Event, Thread
from types import ModuleType

from ..effect_authority import pinned_sha
from ..handoff_store import Hold, digest, require
from .native_composition import OrdinaryCompletionSignal
from .ordinary_assignment_writer import bind_protected_assignment_writer
from .ordinary_completion_recovery import bind_native_completion_recovery_source
from .ordinary_completion_recovery_transport import (
    bind_native_completion_page_ingress, bind_native_completion_result_ingress,
)
from .ordinary_owner_runtime import bind_evidenced_workspace
from .ordinary_native_source import bind_live_native_completion_source
from .ordinary_pool_review_transport import bind_native_pool_review_ingress
from .ordinary_role_driver import drive_enrolled_role
from .ordinary_workspace_transport import bind_evidenced_native_workspace_read

_SITE_LIMIT = 128_000
_ROLES = ('native', 'control', 'reviewer', 'writer')
_OBSERVATION_LOGGER = 'uif.native.observation'
_CONTROL_HANDLER = '_uif_control_observation_handler'


def _enable_control_observation_logging():
    """Make bounded Control observations visible without configuring root logging."""
    logger = logging.getLogger(_OBSERVATION_LOGGER)
    handler = getattr(logger, _CONTROL_HANDLER, None)
    if handler not in logger.handlers:
        handler = logging.StreamHandler()
        handler.setLevel(logging.INFO)
        handler.setFormatter(logging.Formatter('%(message)s'))
        logger.addHandler(handler)
        setattr(logger, _CONTROL_HANDLER, handler)
    logger.setLevel(logging.INFO)
    # The dedicated handler avoids relying on a standalone service's root
    # WARNING threshold and avoids duplicate root emission.
    logger.propagate = False
    return logger


def build_native_role_ports(*, assembly, evidence, journal_root, workspace_roots,
                            projects, composition, read_current=None, read_result=None,
                            evidence_ingress=None, review_pool=None, historical_review=None,
                            settlement_wake=None, normal_workspace=None, root_publisher_evidence=None):
    """Mount Native's enrolled workspace and retained-completion interfaces."""
    peers = dict(assembly.peer_uids)
    control_uid = peers['control-read']
    reviewer_uid = peers['review-read']
    require(control_uid != reviewer_uid and peers['workspace'] == peers['workspace-read'] == control_uid,
            'ordinary_native_launch_peers')
    guard_uid = peers.get('guard-source')
    guarded = assembly.schema in ('uif.ordinary-role-assembly/4', 'uif.ordinary-role-assembly/5',
                                  'uif.ordinary-role-assembly/6')
    pool = assembly.schema in ('uif.ordinary-role-assembly/5', 'uif.ordinary-role-assembly/6')
    settlement_events = assembly.schema == 'uif.ordinary-role-assembly/6'
    require((not guarded and guard_uid is None)
            or (guard_uid == 879 and guard_uid not in (control_uid, reviewer_uid)),
            'ordinary_native_guard_source')
    require((pool and review_pool is not None and peers.get('review-pool') == guard_uid)
            or (not pool and review_pool is None), 'ordinary_native_review_pool')
    require((settlement_events and callable(settlement_wake)
             and peers.get('completion-ready') == control_uid)
            or (not settlement_events and settlement_wake is None),
            'ordinary_native_settlement_wake')
    require(set(projects) <= workspace_roots.keys(), 'ordinary_native_launch_roster')
    roots = {project: workspace_roots[project] for project in projects}
    binding = {'native_uid': assembly.uid, 'release_sha256': assembly.release_sha256}
    historical_signal = None
    if historical_review is not None:
        require(pool and type(historical_review) is dict and set(historical_review) == {
            'signal', 'read_native', 'read_result', 'prepare', 'profile_sha256'}
            and type(historical_review['signal']) is OrdinaryCompletionSignal
            and all(callable(historical_review[key]) for key in
                    ('read_native', 'read_result', 'prepare')),
            'ordinary_native_historical_review')
        historical_signal = historical_review['signal']
    if read_current is None:
        read = bind_live_native_completion_source(
            native_uid=assembly.uid, projects=projects, composition=composition)
    else:
        read = bind_native_completion_recovery_source(
            native_uid=assembly.uid, projects=projects, composition=composition, read_current=read_current)
    normal_result = read_result if read_result is not None else getattr(
        composition, 'resolve_current_ordinary_result', None)
    if historical_review is not None:
        require(callable(normal_result), 'ordinary_native_guard_source')
        from .ordinary_completion_recovery import CompletionRecoveryPage
        historical_page, historical_result = (historical_review['read_native'],
                                               historical_review['read_result'])
        historical_cursor = 'historical-' + digest({'signal': asdict(historical_signal)})
        normal_page = read

        def observe_historical(limit):
            try:
                return historical_page(limit, None)
            except (Hold, OSError):
                return CompletionRecoveryPage((), None, 1)

        def read(limit, cursor=None):
            if cursor == historical_cursor:
                return observe_historical(limit)
            page = normal_page(limit, cursor)
            if page.next_cursor is not None:
                return page
            available = limit - len(page.items) - page.held
            if available:
                retained = observe_historical(available)
                return CompletionRecoveryPage(page.items + retained.items, None, page.held + retained.held)
            return CompletionRecoveryPage(page.items, historical_cursor, page.held)

        def read_result(signal):
            if signal != historical_signal:
                return normal_result(signal)
            try:
                result = normal_result(signal)
            except (Hold, OSError):
                result = None
            return result if result is not None else historical_result(signal)
    else:
        read_result = normal_result
    require(root_publisher_evidence is None or
            normal_workspace is not None and callable(root_publisher_evidence),
            'ordinary_native_root_evidence_scope')
    if normal_workspace is None:
        workspace_ports = {
            'workspace': bind_evidenced_workspace(
                evidence=evidence, release_binding_sha256=assembly.release_sha256,
                requesting_uid=control_uid, root=journal_root, workspace_roots=roots),
            'workspace-read': bind_evidenced_native_workspace_read(
                control_uid=control_uid, evidence=evidence, journal_root=journal_root,
                workspace_roots=roots, evidence_ingress=evidence_ingress, **binding),
        }
    else:
        # Only the already pinned Native site may supply this reference. Resolve
        # it in the owner process, not from a request or the issue's metadata.
        from .ordinary_admission_evidence import OrdinaryAdmissionEvidence
        from ..stokowski_foo_normal_owner_configuration import (
            build_foo_configured_native_workspace, read_foo_normal_owner_configuration,
        )
        require(type(normal_workspace) is tuple and len(normal_workspace) == 3
                and callable(normal_workspace[2]) and type(evidence) is OrdinaryAdmissionEvidence,
                'ordinary_native_normal_workspace_binding')
        path, pin, observe_source = normal_workspace
        config = read_foo_normal_owner_configuration(path, pin)
        workspace_ports = build_foo_configured_native_workspace(
            config=config, assembly=assembly, observe_source=observe_source,
            journal_root=journal_root, workspace_roots=roots, evidence_ingress=evidence_ingress,
            ordinary_resolve=lambda hint: evidence.workspace_for_mount(hint, roots),
            root_publisher_evidence=root_publisher_evidence)
    ports = {
        **workspace_ports,
        'review-read': bind_native_completion_page_ingress(
            owner_uid=reviewer_uid, read_native=read, read_result=read_result, **binding),
        'control-read': bind_native_completion_page_ingress(
            owner_uid=control_uid, read_native=read, read_result=read_result, **binding),
    }
    if guarded:
        require(callable(read_result), 'ordinary_native_guard_source')
        ports['guard-source'] = bind_native_completion_result_ingress(
            owner_uid=guard_uid, read_result=read_result, **binding)
    if pool:
        profile_sha256, lookup, settle = review_pool
        if historical_review is not None:
            require(profile_sha256 == historical_review['profile_sha256'],
                    'ordinary_native_historical_review')
            def prepare(request):
                if request.signal == historical_signal:
                    return historical_review['prepare'](request)
                return composition.prepare_current_ordinary_review(request.signal, request)
        ports['review-pool'] = bind_native_pool_review_ingress(
            controller_uid=guard_uid, profile_sha256=profile_sha256,
            prepare=(prepare if historical_review is not None else
                     lambda request: composition.prepare_current_ordinary_review(request.signal, request)),
            lookup=lookup, settle=settle, **binding)
    if settlement_events:
        # Import only for the v6 capability: older protected assemblies retain
        # their exact transport and listener construction.
        from .ordinary_owner_transport import CONTROL_OUTCOME_WAKE, settlement_wake_ingress
        ports['completion-ready'] = settlement_wake_ingress(
            kind=CONTROL_OUTCOME_WAKE, sender_uid=control_uid,
            release_sha256=assembly.release_sha256, receive=settlement_wake)
    return ports, None


def build_writer_role_ports(*, assembly, workspace_uid, identity, workspace_roots,
                            resolve_reviewed, observe_grant):
    """Accept only the enrolled Control hint and publish the exact retained grant."""
    writer = bind_protected_assignment_writer(
        release_sha256=assembly.release_sha256, control_uid=dict(assembly.peer_uids)['assignment'],
        workspace_uid=workspace_uid, identity=identity, installation_sha256=assembly.installation_sha256,
        workspace_roots=workspace_roots, resolve_reviewed=resolve_reviewed, observe_grant=observe_grant)
    return {'assignment': writer}, None


def _load_site_inputs(source, expected_sha256):
    """Load only the site source pinned by the protected service invocation."""
    p = Path(source)
    require(p.is_absolute() and '..' not in p.parts, 'ordinary_role_site_path')
    for parent in p.parents:
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
                'ordinary_role_site_custody')
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
                and not info.st_mode & 0o022, 'ordinary_role_site_custody')
        raw = stream.read(_SITE_LIMIT + 1)
    require(len(raw) <= _SITE_LIMIT and sha256(raw).hexdigest() == pinned_sha(expected_sha256),
            'ordinary_role_site_pin')
    module = ModuleType('_uif_ordinary_role_site')
    module.__file__ = str(p)
    exec(compile(raw, str(p), 'exec', dont_inherit=True), module.__dict__)
    get_inputs = getattr(module, 'get_inputs', None)
    require(callable(get_inputs), 'ordinary_role_site_inputs')
    return get_inputs


def _builder(role):
    if role == 'control':
        from .ordinary_control_launch import build_control_role_ports
        return build_control_role_ports
    if role == 'reviewer':
        from .ordinary_reviewer_launch import build_reviewer_role_ports
        return build_reviewer_role_ports
    return {'native': build_native_role_ports, 'writer': build_writer_role_ports}[role]


def _report(**record):
    print(json.dumps(record, sort_keys=True), flush=True)


def run_role(*, role, manifest, manifest_sha256, site, site_sha256, recovery_interval, stop,
             native_composition=None, listeners_ready=None):
    """Serve the independently pinned role and site sources in one owner process."""
    require(role in _ROLES, 'ordinary_role_launch_role')
    if role == 'control':
        _enable_control_observation_logging()

    def make_ports(assembly):
        require(assembly.role == role and assembly.schema in (
                    'uif.ordinary-role-assembly/3', 'uif.ordinary-role-assembly/4',
                    'uif.ordinary-role-assembly/5', 'uif.ordinary-role-assembly/6',
                    'uif.ordinary-role-assembly/7', 'uif.ordinary-role-assembly/8'),
                'ordinary_role_launch_manifest_role')
        site_inputs = _load_site_inputs(site, site_sha256)
        if role == 'native' and native_composition is not None:
            inputs = site_inputs(assembly=assembly, stop=stop, composition=native_composition)
        else:
            inputs = site_inputs(assembly=assembly, stop=stop)
        require(type(inputs) is dict and not {'assembly', 'stop'} & inputs.keys(),
                'ordinary_role_site_inputs')
        if role == 'native' and native_composition is not None:
            require(not {'composition', 'read_current', 'read_result'} & inputs.keys(),
                    'ordinary_role_native_source_replaced')
            inputs = {**inputs, 'composition': native_composition}
        if role == 'reviewer':
            inputs = {**inputs, 'stop': stop.is_set}
        return _builder(role)(assembly=assembly, **inputs)

    def on_bound(assembly):
        _report(event='listeners_bound', role=role, uid=assembly.uid, gid=assembly.gid,
                installation_sha256=assembly.installation_sha256,
                release_binding_sha256=assembly.release_sha256)
        if listeners_ready is not None:
            listeners_ready.set()

    drive_enrolled_role(manifest=manifest, manifest_sha256=manifest_sha256, make_ports=make_ports,
                        stop=stop, recovery_interval=recovery_interval, on_bound=on_bound,
                        on_hold=lambda lane: _report(event='request_held', role=role, lane=lane),
                        on_failure=lambda lane, exception_type: _report(
                            event='listener_failed', role=role, lane=lane,
                            exception_type=exception_type))


@contextmanager
def serve_selected_native_role(*, composition, manifest, manifest_sha256, site,
                               site_sha256, recovery_interval):
    """Use the selected Native process's real current ownership and recovery state."""
    ready, stop = Event(), Event()

    def run():
        try:
            run_role(role='native', manifest=manifest, manifest_sha256=manifest_sha256,
                     site=site, site_sha256=site_sha256, recovery_interval=recovery_interval,
                     stop=stop, native_composition=composition, listeners_ready=ready)
        except Exception:
            stop.set()
            _report(event='listener_failed', role='native')
        finally:
            ready.set()

    worker = Thread(target=run, name='ordinary-native-role', daemon=True)
    worker.start()
    try:
        require(ready.wait(10) and not stop.is_set() and worker.is_alive(),
                'ordinary_native_role_startup')
        yield
    finally:
        stop.set()
        worker.join(timeout=6)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('role', choices=_ROLES)
    parser.add_argument('--manifest', required=True)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--site', required=True)
    parser.add_argument('--site-sha256', required=True)
    parser.add_argument('--recovery-interval', required=True, type=int)
    args = parser.parse_args(argv)
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        parser.exit(78, 'Launch the installed role under the isolated interpreter with -I -B.\n')
    stop = Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())
    try:
        run_role(**vars(args), stop=stop)
    except (Hold, OSError, TypeError, ValueError, ImportError, SyntaxError):
        parser.exit(78, 'Commissioned role launch held. Check the protected role and site bindings.\n')


if __name__ == '__main__':
    main()
