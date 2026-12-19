"""Protected installer composition; inbox locators select deferred release inputs."""
import asyncio
from dataclasses import dataclass
import os
from pathlib import Path
import time
from typing import Callable

from .effect_authority import pinned_sha
from .handoff_store import Hold, digest, require
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from .stokowski_foo_independent_probe_owner import ProbeOriginalLocator, bind_protected_probe_original_reader
from .stokowski_foo_independent_probe_service import _trigger_enrollment
from .stokowski_foo_install_execution import bind_foo_install_execution
from .stokowski_foo_install_notice import run_install_notice_owner
from .stokowski_foo_install_owner_ports import ProtectedInstallOriginals
from .stokowski_foo_install_preparation import bind_foo_install_preparation
from .stokowski_foo_normal_install_handoff import DeploymentOwnerIdentity
from .stokowski_foo_production_readbacks import FooSelectedDestination
from .stokowski_foo_publish_fence import PublishFence
from .stokowski_foo_release_owner import bind_dynamic_publish_installer
from .stokowski_normal_terminal_completion import continuation_fingerprint


@dataclass(frozen=True)
class InstallSiteBindings:
    """Trusted launcher dependencies, never executable names from profile data."""
    attestation: Callable
    prepared: Callable
    source: Callable


def _bindings():
    # Peers are separately delivered. Check mode needs neither peer import.
    from .stokowski_foo_install_attestation import bind_foo_install_attestation
    from .stokowski_foo_install_source import read_prepared_install, bind_observed_install_source
    return InstallSiteBindings(bind_foo_install_attestation, read_prepared_install,
                               bind_observed_install_source)


def _path(value):
    require(type(value) is str, 'foo_install_site_path')
    path = Path(value)
    require(path.is_absolute() and path != Path('/') and '..' not in path.parts
            and str(path) == value, 'foo_install_site_path')
    return path


def _separate(paths):
    require(all(not a.is_relative_to(b) and not b.is_relative_to(a)
                for i, a in enumerate(paths) for b in paths[i+1:]),
            'foo_install_site_separation')


@dataclass(frozen=True)
class FooInstallSite:
    execute: Callable
    ready: Callable
    run: Callable


def bind_foo_install_site(*, config, profile_path, profile_sha256, check_only=False,
                          bindings=None, clock=time.time):
    """Validate without effects, or compose the existing enrolled transaction.

    No rollback is attempted without an independently supplied verdict. This
    service retains uncertain originals for reconciliation by their owner.
    """
    require(type(check_only) is bool and callable(clock), 'foo_install_site_binding')
    path = _path(str(profile_path))
    row = protected_record(path)
    fields = {'schema', 'installation_sha256', 'release_sha256', 'installer_unit',
        'native_unit', 'native_gid', 'socket', 'input_root', 'preparation_root',
        'install_root', 'probe_root', 'evidence_root', 'fence_root',
        'publisher_enrollment_sha256', 'install_enrollment_path', 'install_enrollment_sha256',
        'probe_enrollment_sha256', 'probe_profile_path', 'probe_profile_sha256', 'destination'}
    require(type(row) is dict and set(row) == fields and digest(row) == pinned_sha(profile_sha256)
        and (row['schema'], row['installation_sha256'], row['release_sha256']) ==
        ('uif.foo-install-site/1', config.installation_sha256, config.release_sha256),
        'foo_install_site_profile')
    pins = [pinned_sha(row[k]) for k in ('publisher_enrollment_sha256',
        'install_enrollment_sha256', 'probe_enrollment_sha256')]
    require(len(set(pins)) == 3 and type(row['native_gid']) is int and row['native_gid'] > 0,
            'foo_install_site_enrollment')
    roots = {k: _path(row[k]) for k in ('input_root', 'preparation_root', 'install_root',
                                     'probe_root', 'evidence_root', 'fence_root')}
    endpoint = OwnerEndpoint(_path(row['socket']), 0)
    probe_path = _path(row['probe_profile_path'])
    enrollment_path = _path(row['install_enrollment_path'])
    _separate([*roots.values(), path, probe_path, enrollment_path, endpoint.path])
    for other in (config.native_workspace_endpoint, config.publisher_endpoint, config.control_endpoint):
        require(endpoint.path != other.path, 'foo_install_site_socket')
    raw = row['destination']
    require(type(raw) is dict and set(raw) == {'repository', 'unit', 'selection_path',
            'receipt_root', 'entry_path'}, 'foo_install_site_destination')
    destination = FooSelectedDestination(**{k: _path(v) if k.endswith(('_path', '_root')) else v
                                            for k, v in raw.items()})
    _separate([*roots.values(), destination.receipt_root, destination.selection_path,
               destination.entry_path])
    probe = protected_record(probe_path)
    require(type(probe) is dict and digest(probe) == pinned_sha(row['probe_profile_sha256'])
        and probe.get('schema') == 'uif.foo-independent-probe-site/1'
        and all(probe.get(k) == row[k] for k in ('destination', 'input_root', 'install_root',
            'publisher_enrollment_sha256', 'install_enrollment_sha256', 'probe_enrollment_sha256'))
        and probe.get('receipt_root') == row['probe_root']
        and probe.get('peer_unit') == row['native_unit']
        and probe.get('peer_uid') == config.native_workspace_endpoint.uid,
        'foo_install_site_probe_agreement')
    trigger = _trigger_enrollment(probe)
    require(trigger is not None and trigger['installer_unit'] == row['installer_unit'],
            'foo_install_site_trigger')
    units = (row['installer_unit'], row['native_unit'], probe['owner_unit'], config.control_unit)
    require(len(set(units)) == len(units) and all(type(u) is str and u.endswith('.service') for u in units)
            and destination.unit == row['native_unit'], 'foo_install_site_roles')
    _separate([*roots.values(), _path(probe['journal_root']), _path(probe['health_root'])])
    enrollment = protected_record(enrollment_path)
    require(type(enrollment) is dict and digest(enrollment) == row['install_enrollment_sha256'],
            'foo_install_site_enrollment')
    # Validate existing custody; never create directories, locks or a fence in check mode.
    from .stokowski_cloudflare.ordinary_provisioning import _protected_directory
    from .stokowski_cloudflare.native_composition import _handoff_directory
    for key, root in roots.items():
        if key in ('input_root', 'preparation_root', 'install_root'):
            with _handoff_directory(root):
                pass
        else:
            with _protected_directory(root, 0):
                pass
    if check_only:
        return None
    bindings = _bindings() if bindings is None else bindings
    require(type(bindings) is InstallSiteBindings and all(callable(getattr(bindings, k))
            for k in ('attestation', 'prepared', 'source')), 'foo_install_site_dependencies')
    installer = bind_control_systemd_identity(row['installer_unit'])
    native = bind_control_systemd_identity(row['native_unit'])
    probe_owner = bind_control_systemd_identity(probe['owner_unit'])

    # The installer and independent Probe are the cold-start prerequisites.
    # Native deliberately starts later, so its identity is checked only when
    # a request, readiness check, or service loop actually needs it.
    principal, independent = installer(), probe_owner()
    require(os.getresuid() == (0, 0, 0) and principal.pid == os.getpid()
            and principal.pid != independent.pid, 'foo_install_site_changed')

    def current_site():
        principal, peer, independent = installer(), native(), probe_owner()
        require(os.getresuid() == (0, 0, 0) and principal.pid == os.getpid()
                and len({principal.pid, peer.pid, independent.pid}) == 3
                and protected_record(path) == row and protected_record(probe_path) == probe
                and protected_record(enrollment_path) == enrollment
                and _trigger_enrollment(probe) == trigger, 'foo_install_site_changed')
        return DeploymentOwnerIdentity(row['install_enrollment_sha256'], principal)

    with _protected_directory(roots['fence_root'], 0) as fd:
        info = os.fstat(fd)
    fence = PublishFence(roots['fence_root'], config.installation_sha256, info.st_dev, info.st_ino)
    originals = ProtectedInstallOriginals(roots['install_root'])
    read = bind_protected_probe_original_reader(input_root=roots['input_root'],
        publisher_enrollment_sha256=row['publisher_enrollment_sha256'])

    def selected(locator):
        require(type(locator) is ProbeOriginalLocator, 'foo_install_site_locator')
        current_site()
        proof = read(locator)
        require(continuation_fingerprint(proof) == locator.continuation_sha256,
                'foo_install_site_original')
        attestation = bindings.attestation(config=config, proof=proof, operation=locator.operation,
            native_unit=row['native_unit'], caller_unit=row['installer_unit'], role='installer')
        return proof, attestation

    def preparation(locator):
        inputs, pins = bindings.prepared(preparation_root=roots['preparation_root'], locator=locator,
            install_enrollment_sha256=row['install_enrollment_sha256'])
        require(pins.enrollment_path == enrollment_path
                and pins.enrollment_sha256 == row['install_enrollment_sha256'],
                'foo_install_site_preparation_enrollment')
        return inputs, pins

    async def ready(locator, proof):
        original, attestation = selected(locator)
        require(original == proof, 'foo_install_site_original')
        result = await attestation.ready(locator, proof)
        require(type(result) is bool and read(locator) == proof, 'foo_install_site_readiness')
        if result:
            try:
                preparation(locator)
            except FileNotFoundError:
                return False
        require(read(locator) == proof, 'foo_install_site_original')
        current_site()
        return result

    def execute(locator):
        proof, attestation = selected(locator)
        inputs, pins = preparation(locator)
        prepared = bind_foo_install_preparation(inputs=inputs, pins=pins, destination=destination,
            originals=originals, observe_owner=current_site)

        def no_rollback(*_):
            raise Hold('foo_install_site_rollback_verdict_unavailable')

        install = bind_dynamic_publish_installer(**prepared, originals=originals, fence=fence,
            config=config, installer_unit=row['installer_unit'], native_unit=row['native_unit'],
            enrollment_sha256=row['install_enrollment_sha256'], read_current=attestation.current,
            read_canonical=attestation.canonical, authorize_rollback=lambda *_: None,
            rollback=no_rollback, clock=clock)
        source = bindings.source(destination=destination, preparation_root=roots['preparation_root'],
            install_root=roots['install_root'], install_enrollment_sha256=row['install_enrollment_sha256'],
            installer_unit=row['installer_unit'], locator=locator,
            verify_sealed_claim=lambda intent: fence.frozen(intent, proof)
                and attestation.claim(proof) == proof.claim)
        run = bind_foo_install_execution(install=install, input_root=roots['input_root'],
            publisher_enrollment_sha256=row['publisher_enrollment_sha256'],
            install_root=roots['install_root'], probe_root=roots['probe_root'],
            install_enrollment_sha256=row['install_enrollment_sha256'],
            probe_enrollment_sha256=row['probe_enrollment_sha256'], profile_path=probe_path,
            profile_sha256=row['probe_profile_sha256'], destination=destination,
            evidence_root=roots['evidence_root'], observe_current_claim=attestation.claim,
            observe_installed_source=source, observe_canonical=attestation.canonical, clock=clock)
        require(read(locator) == proof, 'foo_install_site_original')
        current_site()
        result = run(locator)
        current_site()
        return result

    async def run(stop):
        # Cold installer/Probe may be healthy before Native has an invocation.
        # Wait only for the documented systemd identity refusal; do not turn
        # arbitrary custody or profile failures into retryable startup state.
        while not stop.is_set():
            try:
                native()
                break
            except Hold as exc:
                if str(exc) != 'foo_admission_control_process':
                    raise
                if stop.is_set():
                    return
                await asyncio.sleep(.5)
        if stop.is_set():
            return
        current_site()
        await run_install_notice_owner(config=config, native_unit=row['native_unit'],
            installer_unit=row['installer_unit'], endpoint=endpoint, native_gid=row['native_gid'],
            input_root=roots['input_root'], publisher_enrollment_sha256=row['publisher_enrollment_sha256'],
            stop=stop, execute=execute, ready=ready)

    return FooInstallSite(execute, ready, run)
