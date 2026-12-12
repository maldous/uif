"""Read-only source observations from independent preparation and install originals.

No final deployment evidence, predicted process, installer lock or apply is used.
These observations do not attest a live claim or authorize any effect.
"""
from dataclasses import asdict
from pathlib import Path

from .effect_authority import pinned_sha
from .handoff_store import digest, require
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from .stokowski_foo_independent_probe import InstalledSourceObservation
from .stokowski_foo_independent_probe_owner import ProbeOriginalLocator
from .stokowski_foo_install_owner_ports import ProtectedInstallOriginals
from .stokowski_foo_install_preparation import PreparationPins, bind_foo_install_preparation
from .stokowski_foo_normal_install_handoff import DeploymentOwnerIdentity
from .stokowski_foo_release_owner import FooReleaseOwner, ReleaseInputs


def _root(path):
    require(isinstance(path, Path) and path.is_absolute() and path != Path('/')
            and '..' not in path.parts, 'foo_install_source_root')


def read_prepared_install(*, preparation_root, locator, install_enrollment_sha256):
    """Read the release owner's private original, never caller-selected helper pins."""
    _root(preparation_root)
    require(type(locator) is ProbeOriginalLocator, 'foo_install_source_locator')
    enrollment = pinned_sha(install_enrollment_sha256)
    path = preparation_root / ('prepared-' + locator.operation + '.json')
    row = protected_record(path, secret=True)
    require(type(row) is dict and set(row) == {'schema', 'operation',
            'continuation_sha256', 'inputs', 'pins'} and
            (row['schema'], row['operation'], row['continuation_sha256']) ==
            ('uif.foo-prepared-install/1', locator.operation, locator.continuation_sha256),
            'foo_install_source_preparation')
    values = []
    for cls, fields in ((ReleaseInputs, row['inputs']), (PreparationPins, row['pins'])):
        require(type(fields) is dict and set(fields) == set(cls.__dataclass_fields__),
                'foo_install_source_fields')
        converted = {}
        for key, value in fields.items():
            require(type(value) is str, 'foo_install_source_field')
            if key.endswith('_sha256'):
                pinned_sha(value)
            else:
                value = Path(value)
                _root(value)
            converted[key] = value
        values.append(cls(**converted))
    inputs, pins = values
    require(pins.enrollment_sha256 == enrollment
            and digest(protected_record(pins.enrollment_path)) == enrollment
            and protected_record(path, secret=True) == row,
            'foo_install_source_enrollment')
    return inputs, pins


def bind_observed_install_source(*, destination, preparation_root, install_root,
        install_enrollment_sha256, installer_unit, locator, verify_sealed_claim):
    """Bind protected read-only observations usable under a read-only install mount.

    Reuse the exact activation phase verifier with the consumer's independently
    authenticated live claim and persistent Publish seal.
    """
    require(callable(verify_sealed_claim), "foo_install_source_seal")
    _root(install_root)
    _root(preparation_root)
    require(not install_root.is_relative_to(preparation_root)
            and not preparation_root.is_relative_to(install_root),
            'foo_install_source_custody')
    inputs, pins = read_prepared_install(preparation_root=preparation_root,
        locator=locator, install_enrollment_sha256=install_enrollment_sha256)
    installer = bind_control_systemd_identity(installer_unit)
    originals = ProtectedInstallOriginals(install_root)

    # Existing parsers and phase checks need only _read. Avoid the writer's
    # exclusive lock: the independent probe has read-only access to this root.
    def read(selected, name):
        require(selected.operation == locator.operation
                and selected.continuation_sha256 == locator.continuation_sha256
                and '/' not in name and name not in ('.', '..'),
                'foo_install_source_original_locator')
        try:
            return protected_record(install_root / name, secret=True)
        except FileNotFoundError:
            return None
    originals._read = read
    preparation = bind_foo_install_preparation(inputs=inputs, pins=pins,
        destination=destination, originals=originals,
        observe_owner=lambda: DeploymentOwnerIdentity(pins.enrollment_sha256, installer()))

    def observe(expected):
        require(expected == destination, 'foo_install_source_destination')
        require(read_prepared_install(preparation_root=preparation_root, locator=locator,
                install_enrollment_sha256=install_enrollment_sha256) == (inputs, pins),
                'foo_install_source_preparation_changed')
        # The canonical locator is authenticated by the retained intent, then
        # independently compared to the release owner's reviewed preparation.
        row = protected_record(install_root / ('intent-' + locator.operation + '.json'), secret=True)
        from .stokowski_foo_normal_install_handoff import Locator
        selected = Locator(**row['locator'])
        intent = originals.read_intent(selected)
        require(intent is not None and intent.locator == selected,
                'foo_install_source_intent')
        require(preparation['verify_protected_prepared'](selected, intent.prepared) is True,
                'foo_install_source_review')
        active = preparation['observe_active']()
        original = originals.read_original(selected)
        p = intent.prepared
        require(type(original) is dict and set(original) == {'schema', 'enrollment_sha256',
                'operation', 'continuation_sha256', 'formation', 'previous', 'selected',
                'previous_selection_sha256', 'argv_sha256', 'entry_sha256'}
                and (original['schema'], original['enrollment_sha256'], original['operation'],
                     original['continuation_sha256']) == ('uif.foo-enrolled-install-original/1',
                     install_enrollment_sha256, locator.operation, locator.continuation_sha256)
                and original['previous'] == asdict(p.prior.process)
                and original['selected'] == asdict(active.process)
                and original['previous_selection_sha256'] == p.prior.selection_sha256
                and original['argv_sha256'] == active.argv_sha256 == p.argv_sha256
                and original['entry_sha256'] == active.entry_sha256 == p.entry_sha256,
                'foo_install_source_original')
        formation = original['formation']
        require(type(formation) is dict and set(formation) == {'issue_id', 'scope_sha256',
                'candidate', 'repository', 'run', 'installation_sha256', 'source_commit', 'release_sha256'}
                and (formation['repository'], formation['source_commit'], formation['release_sha256'])
                == (destination.repository, p.source_commit, p.release_sha256),
                'foo_install_source_formation')
        release = FooReleaseOwner(originals=originals, inputs=inputs,
            verify_prepared=preparation['verify_release_inputs'],
            verify_sealed_claim=verify_sealed_claim,
            observe_active=preparation['observe_active'])
        require(release.read_release_original(intent) is not None
                and originals.read_intent(selected) == intent
                and originals.read_original(selected) == original
                and preparation['observe_active']() == active
                and read_prepared_install(preparation_root=preparation_root, locator=locator,
                    install_enrollment_sha256=install_enrollment_sha256) == (inputs, pins),
                'foo_install_source_changed')
        return InstalledSourceObservation(active.process, destination.repository,
            active.source_commit, active.release_sha256, active.entry_sha256, digest(original))

    return observe
