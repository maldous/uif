"""Produce detached preparation review material from enrolled, retained originals.

The service's protected profile and its digest select one existing Publish
operation. Output is JSON containing the exact UTF-8 proposal files and their
consumer profile digest. The independent reviewer must provision the reviewed
files in the existing custody before prepare_foo_install_original can run.
"""
import argparse
from dataclasses import asdict
from hashlib import sha256
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT)]

from tools.delivery.render_foo_preparation_proposal import render
from uif.effect_authority import pinned_sha
from uif.handoff_store import decode, digest, require, wire
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_admission_publication_transport import (
    ControlProcessIdentity, bind_control_systemd_identity,
)
from uif.stokowski_foo_independent_probe_owner import (
    ProbeOriginalLocator, bind_protected_probe_original_reader,
)
from uif.stokowski_foo_install_owner_ports import ProtectedInstallOriginals
from uif.stokowski_foo_install_preparation import PreparationPins
from uif.stokowski_foo_install_site import _path
from uif.stokowski_foo_normal_install_handoff import Active, Locator, _canonical
from uif.stokowski_foo_production_readbacks import (
    FooSelectedDestination, bind_foo_live_destination_observer,
)
from uif.stokowski_foo_release_owner import FooReleaseOwner, ReleaseInputs
from uif.stokowski_foo_release_preparation_owner import _fields, _preparation_paths
from uif.stokowski_normal_delivery_transport import continuation_document

SCHEMA = 'uif.foo-release-preparation-production/1'
RELEASE_SCHEMA = 'uif.foo-release-preparation-build/1'
LIMIT = 65536


def _checkpoint(raw, proof):
    row = decode(raw, limit=LIMIT)
    binding = proof.candidate.binding
    expected = dict(issue_id=binding.issue_id, scope_sha256=binding.scope_sha256,
        run=binding.run, state='publish', normal_delivery_control_request_id=proof.control_request_id,
        normal_delivery_receipt_sha256=proof.receipt_sha256,
        normal_delivery_authority_attempt_id=proof.claim.attempt_id)
    require(row.get('phase') in ('report-unknown', 'transition')
            and all(row.get(k) == v for k, v in expected.items()), 'foo_production_checkpoint')


def _final_selection(destination):
    # The final evidence selector is a retained predecessor digest. The live
    # Native incarnation is independently verified against the raw bundle.
    try:
        return digest(protected_record(destination.selection_path))
    except FileNotFoundError:
        return None


def _bundle_originals(helper, inputs, manifest):
    rows = helper.bundle(inputs.bundle, inputs.manifest_sha256)
    require([effect for effect, _, _, _ in rows] == manifest.get('effects'),
            'foo_production_manifest')
    artifacts = {}
    for effect, target, forward, rollback in rows:
        helper.protected_parents(target)
        for kind, expected in (('forward', forward), ('rollback', rollback)):
            if expected is not None:
                name = kind + '/' + effect['member']
                path = inputs.bundle / name
                helper.protected_parents(path)
                raw = helper.read(path, root=True)
                require(raw == expected, 'foo_production_bundle_original')
                artifacts[name] = raw
    helper.preimages(rows, 'apply')
    helper.protected_sources(rows, 'rollback')
    helper.protected_sources(rows, 'apply')
    return artifacts


def produce_foo_install_preparation(*, profile_path, profile_sha256):
    """Authenticate retained originals and report candidate files from the owner unit.

    profile holds the renderer's consumer template (without locator or review
    digest), the full locator, the exact publication envelope digest, and an
    independently retained build-original path and digest. The build original
    binds the merge and full release inputs to the artifact, recipe, source
    tree, release, and successor argv pins. Its owner supplies those pins.
    """
    path = _path(str(profile_path))
    row = protected_record(path)
    require(set(row) == {'schema', 'profile', 'locator', 'publication_sha256',
                        'build_path', 'build_sha256'}
            and row['schema'] == SCHEMA and digest(row) == pinned_sha(profile_sha256),
            'foo_production_profile')
    profile = row['profile']
    require(type(profile) is dict and set(profile) == {'schema', 'owner_unit', 'installer_unit',
        'native_unit', 'preparation_root', 'install_root', 'input_root',
        'publisher_enrollment_sha256', 'canonical_path', 'canonical_sha256', 'inputs', 'pins',
        'destination'} and profile['schema'] == 'uif.foo-release-preparation-owner/1',
        'foo_production_consumer_profile')
    require(type(row['locator']) is dict and set(row['locator']) == set(Locator.__dataclass_fields__),
            'foo_production_locator')
    locator = Locator(**row['locator'])
    selected = ProbeOriginalLocator(locator.operation, locator.continuation_sha256)
    pinned_sha(locator.canonical_sha256)
    require(type(profile['pins']) is dict and set(profile['pins'])
            == set(PreparationPins.__dataclass_fields__) - {'review_sha256'}, 'foo_production_pins')
    pins = profile['pins']

    raw = profile['destination']
    require(type(raw) is dict and set(raw) == set(FooSelectedDestination.__dataclass_fields__)
            and raw['unit'] == profile['native_unit'], 'foo_production_destination')
    destination = FooSelectedDestination(**{k: _path(v) if k.endswith(('_path', '_root')) else v
                                           for k, v in raw.items()})
    inputs = _fields(ReleaseInputs, profile['inputs'])
    roots = {k: _path(profile[k]) for k in ('input_root', 'install_root', 'preparation_root')}
    canonical_path, build_path = _path(profile['canonical_path']), _path(row['build_path'])
    _preparation_paths(roots['input_root'], canonical_path, locator.operation,
        [path, build_path, roots['install_root'], roots['preparation_root'], inputs.helper, inputs.bundle,
        inputs.baseline, destination.selection_path, destination.receipt_root,
        destination.entry_path, *(_path(v) for k, v in pins.items() if k.endswith('_path'))])
    for key in ('publication_sha256', 'build_sha256'):
        pinned_sha(row[key])
    for key, value in pins.items():
        if key.endswith('_sha256'):
            pinned_sha(value)

    units = [profile[k] for k in ('owner_unit', 'installer_unit', 'native_unit')]
    observe_units = [bind_control_systemd_identity(unit) for unit in units]
    require(len(set(units)) == 3, 'foo_production_roles')
    read_proof = bind_protected_probe_original_reader(input_root=roots['input_root'],
        publisher_enrollment_sha256=profile['publisher_enrollment_sha256'])
    publication_path = roots['input_root'] / ('publish-' + locator.operation + '.json')
    observe_live = bind_foo_live_destination_observer(destination)
    loader = FooReleaseOwner(originals=ProtectedInstallOriginals(roots['install_root']), inputs=inputs,
        verify_prepared=lambda *_: False, verify_sealed_claim=lambda *_: False,
        observe_active=lambda: observe_live(destination))

    def identities():
        require(os.getresuid() == (0, 0, 0) and protected_record(path) == row,
                'foo_production_owner_custody')
        owner, installer, native = [observe() for observe in observe_units]
        require(all(type(p) is ControlProcessIdentity for p in (owner, installer, native))
                and owner.pid == os.getpid() and len({owner.pid, installer.pid, native.pid}) == 3
                and len({owner.invocation, installer.invocation, native.invocation}) == 3,
                'foo_production_owner_process')
        return owner, installer, native

    def snapshot():
        owner, installer, native = identities()
        publication = protected_record(publication_path, secret=True)
        proof = read_proof(selected)
        require(digest(publication) == row['publication_sha256']
                and wire(publication.get('continuation')) == wire(continuation_document(proof)),
                'foo_production_publication')
        canonical = protected_record(canonical_path)
        witness = _canonical(proof, canonical)
        require(digest(canonical) == pinned_sha(profile['canonical_sha256'])
                and digest(witness) == locator.canonical_sha256
                and destination.repository == proof.candidate.binding.repo,
                'foo_production_canonical')
        build = protected_record(build_path)
        expected = dict(schema=RELEASE_SCHEMA, locator=asdict(locator), repository=destination.repository,
            source_commit=witness['merge_commit'], inputs=profile['inputs'])
        require(set(build) == {*expected, 'prepared'} and digest(build) == row['build_sha256']
                and all(build[k] == v for k, v in expected.items()), 'foo_production_build')

        helper = loader._helper()

        def read_original(path, pin, maximum=1024 * 1024):
            helper.protected_parents(path)
            raw = helper.read(path, root=True, maximum=maximum)
            require(sha256(raw).hexdigest() == pin, 'foo_production_original_pin')
            return raw

        enrollment = protected_record(_path(pins['enrollment_path']))
        source = protected_record(_path(pins['source_path']))
        require(digest(enrollment) == pins['enrollment_sha256']
                and digest(source) == pins['source_sha256'], 'foo_production_provenance')
        process, argv, entry = observe_live(destination)
        require(process == native, 'foo_production_native_process')
        prior = Active(process, source['source_commit'], source['release_sha256'],
                       _final_selection(destination), argv, entry)
        manifest = read_original(inputs.bundle / 'manifest.json', inputs.manifest_sha256)
        checkpoint = read_original(_path(pins['checkpoint_path']), pins['checkpoint_sha256'], LIMIT)
        _checkpoint(checkpoint, proof)
        artifacts = dict(helper=read_original(inputs.helper, inputs.helper_sha256),
            manifest=manifest, baseline=read_original(inputs.baseline, inputs.baseline_sha256, LIMIT),
            checkpoint=checkpoint, enrollment=wire(enrollment), source=wire(source),
            rollback_original=read_original(_path(pins['rollback_path']), pins['rollback_sha256']))
        artifacts.update(_bundle_originals(helper, inputs, decode(manifest, limit=1024 * 1024)))
        request = dict(profile=profile, publication=publication, canonical=canonical,
            operation=locator.operation,
            observations=dict(owner=asdict(owner), installer=asdict(installer), prior=asdict(prior)),
            prepared=build['prepared'])
        require(identities() == (owner, installer, native)
                and observe_live(destination) == (process, argv, entry),
                'foo_production_owner_changed')
        return request, artifacts

    request, artifacts = snapshot()
    files = render(request, artifacts)
    require(snapshot() == (request, artifacts)
            and decode(files['profile-proposal.json'], limit=LIMIT)['locator'] == row['locator'],
            'foo_production_changed')
    return files


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', type=Path, required=True)
    parser.add_argument('--profile-sha256', required=True)
    args = parser.parse_args(argv)
    files = produce_foo_install_preparation(profile_path=args.profile, profile_sha256=args.profile_sha256)
    print(wire(dict(status='proposal', profile_sha256=digest(decode(files['profile-proposal.json'],
        limit=LIMIT)), files={name: raw.decode() for name, raw in files.items()})).decode())


if __name__ == '__main__':
    main()
