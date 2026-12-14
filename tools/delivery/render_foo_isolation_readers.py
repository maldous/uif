"""Render the paired, direction-bound Foo held-reader enrollment offline.

The caller must extract and pin these fields from protected live records before
calling this renderer: Native owner configuration, the Native selected
destination and selection digest, Probe unit/socket/accounting enrollment,
the paired accounting epoch enrollment digest, continuation and deployment
pins, and the writer directory device/inode.  This module reads no paths and
does not create any of those records, a review, an operation, or a receipt.
"""
from dataclasses import dataclass
from pathlib import Path

from uif.effect_authority import pinned_sha
from uif.handoff_store import digest, require
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from uif.stokowski_foo_production_readbacks import FooSelectedDestination


def _path(value, code):
    require(isinstance(value, Path) and value.is_absolute() and value != Path('/')
            and '..' not in value.parts, code)
    return value


@dataclass(frozen=True)
class FooIsolationProbeReader:
    """Values extracted from the enrolled Probe profile and reader enrollment."""

    unit: str
    destination: FooSelectedDestination
    socket: Path
    accounting_path: Path
    accounting_sha256: str

    def __post_init__(self):
        require(type(self.unit) is str and self.unit.endswith('.service')
                and type(self.destination) is FooSelectedDestination,
                'foo_isolation_reader_probe_unit')
        _path(self.socket, 'foo_isolation_reader_probe_socket')
        _path(self.accounting_path, 'foo_isolation_reader_accounting_path')
        pinned_sha(self.accounting_sha256)


def render_isolated_readers(*, direction, operation_sha256, selector_path, selector,
                            destination, native_configuration, probe, installer_unit,
                            continuation_sha256, deployment_sha256, bootstrap_unit=None):
    """Return the reviewed directional readers. Version 3 pins an additional
    bootstrap process for observation across ordinary installer replacement.

    ``native_configuration`` is the decoded protected Native owner
    configuration. ``destination`` is the commissioned Native destination and
    ``probe.destination`` is the ordinary Probe profile destination. Their
    repository, unit, entry and receipt roots must agree. ``selector_path``
    and ``selector`` are the separately protected commissioned selector, whose
    canonical digest becomes the held selection pin. ``installer_unit`` is
    independently extracted from the protected installer profile because it
    is distinct from the owner configuration's Control unit. This renderer
    only joins those input objects.
    ``operation_sha256`` must be the pinned operation name digest already held
    by the Native configuration's writer barrier.
    """
    require(direction in ('forward', 'rollback')
            and type(destination) is FooSelectedDestination
            and type(native_configuration) is FooNormalOwnerConfiguration
            and type(probe) is FooIsolationProbeReader
            and type(installer_unit) is str and installer_unit.endswith('.service'),
            'foo_isolation_reader_inputs')
    operation = pinned_sha(operation_sha256)
    _path(selector_path, 'foo_isolation_reader_selector_path')
    require(selector_path == destination.selection_path
            and type(selector) is dict
            and selector.get('schema') == 'uif.stokowski-commissioned-normal/1'
            and selector.get('mode') == 'normal'
            and selector.get('unit') == destination.unit
            and type(selector.get('stage')) is str
            and _path(Path(selector['stage']), 'foo_isolation_reader_selector_stage') / 'launch.py'
                == destination.entry_path,
            'foo_isolation_reader_selector')
    continuation = pinned_sha(continuation_sha256)
    deployment = pinned_sha(deployment_sha256)
    config = native_configuration
    barrier = config.writer_barrier
    require(barrier is not None and barrier.operation_sha256 == operation
            and config.physical_release_sha256 is not None
            and config.installation_sha256 == barrier.installation_sha256
            and destination.repository == 'maldous/uif'
            and destination.unit != probe.unit
            and len({destination.unit, probe.unit, installer_unit}) == 3
            and (probe.destination.repository, probe.destination.unit,
                 probe.destination.receipt_root, probe.destination.entry_path)
                == (destination.repository, destination.unit,
                    destination.receipt_root, destination.entry_path),
            'foo_isolation_reader_roles')
    require(selector.get('release_sha256') == config.physical_release_sha256
            and selector_path != probe.destination.selection_path
            and installer_unit != config.control_unit,
            'foo_isolation_reader_selector')
    selection = digest(selector)
    paths = (selector_path, destination.receipt_root, destination.entry_path,
             config.native_workspace_endpoint.path, probe.socket, probe.accounting_path,
             barrier.directory)
    for path in paths:
        _path(path, 'foo_isolation_reader_path')
    require(len(set(paths)) == len(paths)
            and not any(left.is_relative_to(right) or right.is_relative_to(left)
                        for index, left in enumerate(paths) for right in paths[index + 1:]),
            'foo_isolation_reader_overlap')
    require(destination.unit != config.control_unit
            and probe.socket != config.native_workspace_endpoint.path
            and probe.accounting_path not in (probe.socket, config.native_workspace_endpoint.path)
            and config.native_workspace_endpoint.uid > 0,
            'foo_isolation_reader_join')
    separate = {}
    if bootstrap_unit is not None:
        from uif.stokowski_foo_admission_publication_transport import bind_control_systemd_identity
        for unit in (bootstrap_unit, installer_unit):
            bind_control_systemd_identity(unit)
        require(bootstrap_unit not in (installer_unit, config.control_unit, destination.unit, probe.unit),
                'foo_isolation_reader_bootstrap')
        separate['delivery_installer_unit'] = installer_unit
        installer_unit = bootstrap_unit
    return dict(
        schema='uif.foo-isolated-readers/3' if separate else 'uif.foo-isolated-readers/2',
        **separate,
        isolated_direction=direction,
        installation_sha256=config.installation_sha256,
        operation_sha256=operation,
        release_sha256=config.physical_release_sha256,
        owner_release_binding_sha256=config.release_sha256,
        selection_sha256=selection,
        continuation_sha256=continuation,
        deployment_sha256=deployment,
        accounting_sha256=probe.accounting_sha256,
        native_uid=config.native_workspace_endpoint.uid,
        native_socket=str(config.native_workspace_endpoint.path),
        probe_socket=str(probe.socket),
        probe_unit=probe.unit,
        installer_unit=installer_unit,
        destination=dict(repository=destination.repository, unit=destination.unit,
                         selection_path=str(selector_path),
                         receipt_root=str(destination.receipt_root),
                         entry_path=str(destination.entry_path)),
        accounting_path=str(probe.accounting_path),
        writer_directory=str(barrier.directory), writer_device=barrier.device,
        writer_inode=barrier.inode,
    )
