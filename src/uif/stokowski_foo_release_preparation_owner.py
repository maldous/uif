"""Independent protected preparation producer; never approves or installs a release."""
from dataclasses import asdict
import os
import re
from pathlib import Path

from .effect_authority import pinned_sha
from .handoff_store import digest, require, wire
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from .stokowski_foo_independent_probe_owner import (
    ProbeOriginalLocator, bind_protected_probe_original_reader,
)
from .stokowski_foo_install_owner_ports import ProtectedInstallOriginals
from .stokowski_foo_install_preparation import PreparationPins, bind_foo_install_preparation
from .stokowski_foo_install_site import _path, _separate
from .stokowski_foo_normal_install_handoff import DeploymentOwnerIdentity, Locator, _canonical
from .stokowski_foo_production_readbacks import FooSelectedDestination
from .stokowski_foo_release_owner import ReleaseInputs


def _preparation_paths(input_root, canonical, operation, others):
    """Permit the install receiver's exact sibling of publish-<operation>.json.

    Existing independently supplied canonical exports remain separate. No
    other profile input may share the protected publication directory.
    """
    require(type(operation) is str and re.fullmatch('[0-9a-f]{32}', operation),
            'foo_preparation_owner_operation')
    paths = [input_root, *others]
    if canonical != input_root / ('canonical-' + operation + '.json'):
        paths.append(canonical)
    _separate(paths)


def _fields(cls, fields):
    require(type(fields) is dict and set(fields) == set(cls.__dataclass_fields__),
            'foo_preparation_owner_fields')
    return cls(**{key: pinned_sha(value) if key.endswith('_sha256') else _path(value)
                  for key, value in fields.items()})


def _mapping(value):
    return {k: str(v) if isinstance(v, Path) else v for k, v in asdict(value).items()}


def prepare_foo_install_original(*, profile_path, profile_sha256, check_only=False):
    """Consume independently provisioned protected inputs, retaining only exact bytes.

    The profile is an existing release-owner enrollment, not an approval generated
    by this function. Invocation accepts no input paths, pins or verdict overrides.
    Check mode performs the same observations without creating a file or lock.
    """
    require(type(check_only) is bool, 'foo_preparation_owner_check')
    path = _path(str(profile_path))
    row = protected_record(path)
    require(type(row) is dict and set(row) == {'schema', 'owner_unit', 'installer_unit',
        'native_unit', 'preparation_root', 'install_root', 'input_root',
        'publisher_enrollment_sha256', 'locator', 'canonical_path', 'canonical_sha256',
        'inputs', 'pins', 'destination'}
        and row['schema'] == 'uif.foo-release-preparation-owner/1'
        and digest(row) == pinned_sha(profile_sha256), 'foo_preparation_owner_profile')
    units = [row[k] for k in ('owner_unit', 'installer_unit', 'native_unit')]
    require(all(type(u) is str and u.endswith('.service') for u in units)
            and len(set(units)) == 3, 'foo_preparation_owner_roles')
    owner, installer, native = [bind_control_systemd_identity(u) for u in units]
    roots = [_path(row[k]) for k in ('preparation_root', 'install_root', 'input_root')]
    canonical_path = _path(row['canonical_path'])
    inputs, pins = _fields(ReleaseInputs, row['inputs']), _fields(PreparationPins, row['pins'])
    raw = row['destination']
    require(type(raw) is dict and set(raw) == {'repository', 'unit', 'selection_path',
        'receipt_root', 'entry_path'}, 'foo_preparation_owner_destination')
    destination = FooSelectedDestination(**{k: _path(v) if k.endswith(('_path', '_root')) else v
                                           for k, v in raw.items()})
    require(destination.unit == row['native_unit'], 'foo_preparation_owner_destination')
    locator = Locator(**row['locator'])
    _preparation_paths(roots[2], canonical_path, locator.operation,
              [*roots[:2], path, destination.selection_path,
               destination.receipt_root, destination.entry_path, inputs.helper,
               inputs.bundle, inputs.baseline, *[getattr(pins, k) for k in
                   pins.__dataclass_fields__ if k.endswith('_path')]])
    selected = ProbeOriginalLocator(locator.operation, locator.continuation_sha256)
    pinned_sha(locator.canonical_sha256)
    read = bind_protected_probe_original_reader(input_root=roots[2],
        publisher_enrollment_sha256=row['publisher_enrollment_sha256'])

    def current():
        principal, peer, active = owner(), installer(), native()
        require(os.getresuid() == (0, 0, 0) and principal.pid == os.getpid()
                and len({principal.pid, peer.pid, active.pid}) == 3
                and protected_record(path) == row, 'foo_preparation_owner_process')
        return principal, peer, active

    identities = current()
    proof = read(selected)
    canonical = protected_record(canonical_path)
    witness = _canonical(proof, canonical)
    require(digest(canonical) == pinned_sha(row['canonical_sha256'])
            and digest(witness) == locator.canonical_sha256,
            'foo_preparation_owner_canonical')
    ports = bind_foo_install_preparation(inputs=inputs, pins=pins, destination=destination,
        originals=ProtectedInstallOriginals(roots[1]),
        observe_owner=lambda: DeploymentOwnerIdentity(pins.enrollment_sha256, installer()))
    prior = ports['observe_active']()
    require(prior.process == identities[2], 'foo_preparation_owner_native_process')
    prepared = ports['prepare'](locator, witness['merge_commit'], prior)
    # The successor overlay is reviewed before its process exists. Reuse its
    # immutable provenance schema; no predicted PID or installation receipt.
    successor = protected_record(pins.successor_source_path)
    require(type(successor) is dict and set(successor) == {'schema', 'repository', 'unit',
        'source_commit', 'release_sha256', 'argv_sha256', 'entry_sha256', 'selection_sha256',
        'manifest_sha256', 'baseline_sha256'}
        and digest(successor) == pins.successor_source_sha256
        and successor == dict(schema='uif.foo-preparation-source/1',
            repository=destination.repository, unit=destination.unit,
            source_commit=prepared.source_commit, release_sha256=prepared.release_sha256,
            argv_sha256=prepared.argv_sha256, entry_sha256=prepared.entry_sha256,
            selection_sha256=prepared.selection_sha256, manifest_sha256=inputs.manifest_sha256,
            baseline_sha256=inputs.baseline_sha256), 'foo_preparation_owner_successor')
    record = dict(schema='uif.foo-prepared-install/1', operation=locator.operation,
        continuation_sha256=locator.continuation_sha256, inputs=_mapping(inputs), pins=_mapping(pins))
    raw = wire(record)
    require(0 < len(raw) <= 65536, 'foo_preparation_owner_size')

    def unchanged():
        require(current() == identities and read(selected) == proof
                and protected_record(canonical_path) == canonical
                and protected_record(pins.successor_source_path) == successor
                and ports['prepare'](locator, witness['merge_commit'], prior) == prepared,
                'foo_preparation_owner_changed')

    name = 'prepared-' + locator.operation + '.json'
    with _handoff_directory(roots[0]) as fd:
        unchanged()
        try:
            existing = _retained_handoff_bytes(fd, name, 65536)
        except FileNotFoundError:
            existing = None
        require(existing is None or existing == raw, 'foo_preparation_owner_conflict')
        if not check_only:
            try:
                _publish_private_original(fd, name, raw, prefix='.release-preparation-',
                                          before_publish=unchanged)
            except FileExistsError:
                pass
            require(_retained_handoff_bytes(fd, name, 65536) == raw,
                    'foo_preparation_owner_readback')
            os.fsync(fd)
        unchanged()
    return record
