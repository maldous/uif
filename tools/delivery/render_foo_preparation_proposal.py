#!/usr/bin/env python3
"""Assemble detached review material from pinned offline exports; never approve.

render accepts an owner-supplied profile template (review_sha256 is omitted),
publication/canonical exports, observations, and a map of original file bytes.
The returned proposal must be independently reviewed and provisioned at the
protected review_path before the production preparation consumer can use it.
The CLI reads a JSON envelope with request and hex-encoded artifacts and prints
JSON containing detached UTF-8 files. It never writes files or observes services.
"""
import argparse
from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT)]
from tools.delivery import apply_foo_dynamic_release as dynamic_release
from uif.effect_authority import pinned_sha
from uif.handoff_store import decode, digest, require, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_install_preparation import PreparationPins
from uif.stokowski_foo_install_site import _path, _separate
from uif.stokowski_foo_normal_install_handoff import Active, _canonical
from uif.stokowski_foo_release_preparation_owner import _preparation_paths
from uif.stokowski_normal_delivery_transport import parse_continuation
from uif.stokowski_normal_terminal_completion import continuation_fingerprint


def _pin(raw):
    require(type(raw) is bytes, 'proposal_bytes')
    return sha256(raw).hexdigest()


def _safe_metadata(metadata):
    if type(metadata) is not dict or set(metadata) != {'uid', 'gid', 'mode', 'acl'}:
        return False
    uid, gid, mode, acl = (metadata[key] for key in ('uid', 'gid', 'mode', 'acl'))
    return (type(uid) is int and uid == 0 and type(gid) is int and gid >= 0
            and type(mode) is int and 0 < mode <= 0o777 and not mode & 0o022
            and (acl is None or type(acl) is str
                and re.fullmatch(r'(?:[0-9a-f]{2})+', acl) is not None))


def _payloads(manifest, original):
    require(manifest.get('schema') == 'uif.foo-dynamic-release/1'
            and manifest.get('installed') is False and manifest.get('state_effects') is False
            and type(manifest.get('effects')) is list, 'proposal_manifest')
    payloads = {}
    for effect in manifest['effects']:
        require(type(effect) is dict and {'member', 'target', 'before_sha256', 'after_sha256',
            'before_metadata', 'after_metadata', 'rollback'} <= effect.keys(), 'proposal_effect')
        member = effect['member']
        require(type(member) is str and member not in payloads, 'proposal_member')
        target = dynamic_release.target(member)
        require(effect['target'] == str(target), 'proposal_fixed_target')
        forward = original('forward/' + member, effect['after_sha256'])
        rollback = None if effect['before_sha256'] is None else original(
            'rollback/' + member, effect['before_sha256'])
        before, after = effect['before_metadata'], effect['after_metadata']
        require(_safe_metadata(after) and
                (before is None if rollback is None else _safe_metadata(before)),
                'proposal_target_metadata')
        if rollback is None and member.startswith('assess/'):
            require(after == {'uid': 0, 'gid': 1000, 'mode': 0o440, 'acl': None},
                    'proposal_assessment_metadata')
        require(effect['rollback'] == ('restore-verified-absence' if rollback is None
                                      else 'restore-preimage'), 'proposal_rollback')
        payloads[member] = forward, rollback
    require({'launch.py', 'selection.json'} <= payloads.keys()
            and any(member.startswith('assess/') for member in payloads), 'proposal_pair')
    return payloads


def render(request, artifacts):
    """Return deterministic proposal/profile bytes; supplied observations are untrusted.

    artifacts uses logical names helper, manifest, baseline, checkpoint,
    rollback_original, enrollment, source, plus forward/<member> and
    rollback/<member>. Expected byte pins come from the profile, not these bytes.
    prepared supplies only independently recorded release/artifact/recipe/tree
    and successor argv pins. No future process or approval can be supplied.
    """
    require(type(request) is dict and set(request) == {
        'profile', 'publication', 'canonical', 'operation', 'observations', 'prepared'},
        'proposal_request')
    require(type(artifacts) is dict, 'proposal_artifacts')
    profile = deepcopy(request['profile'])
    require(type(profile) is dict and set(profile) == {'schema', 'owner_unit', 'installer_unit', 'native_unit',
        'preparation_root', 'install_root', 'input_root', 'publisher_enrollment_sha256',
        'canonical_path', 'canonical_sha256', 'inputs', 'pins', 'destination'}
        and profile['schema'] == 'uif.foo-release-preparation-owner/1', 'proposal_profile')
    units = [profile[k] for k in ('owner_unit', 'installer_unit', 'native_unit')]
    require(all(type(u) is str and re.fullmatch(r'[A-Za-z0-9_.@-]+\.service', u)
                for u in units) and len(set(units)) == 3, 'proposal_roles')
    destination = profile['destination']
    require(type(destination) is dict and set(destination) == {'repository', 'unit', 'selection_path', 'receipt_root', 'entry_path'}
            and destination['unit'] == units[2], 'proposal_destination')
    inputs, pins = profile['inputs'], profile['pins']
    require(type(inputs) is dict and set(inputs) == {'helper', 'helper_sha256', 'bundle', 'manifest_sha256',
                           'baseline', 'baseline_sha256'}, 'proposal_inputs')
    require(type(pins) is dict and set(pins) == set(PreparationPins.__dataclass_fields__) - {'review_sha256'},
            'proposal_pins')
    for row in (inputs, pins):
        for key, value in row.items():
            if key.endswith('_sha256'):
                pinned_sha(value)
    _preparation_paths(_path(profile['input_root']), _path(profile['canonical_path']),
              request['operation'], [_path(profile[k]) for k in ('preparation_root', 'install_root')]
              + [_path(inputs[k]) for k in ('helper', 'bundle', 'baseline')]
              + [_path(v) for k, v in pins.items() if k.endswith('_path')]
              + [_path(destination[k]) for k in ('selection_path', 'receipt_root', 'entry_path')])

    def original(name, expected, maximum=4 * 1024 * 1024):
        raw = artifacts.get(name)
        require(type(raw) is bytes and len(raw) <= maximum
                and _pin(raw) == pinned_sha(expected), 'proposal_original_pin')
        return raw

    helper_pin = inputs['helper_sha256']
    require(_path(inputs['helper']).name in ('apply_foo_dynamic_release.py',
            f'apply_foo_dynamic_release.{helper_pin[:12]}.py'), 'proposal_helper_name')
    require(original('helper', helper_pin, 1024 * 1024), 'proposal_helper_empty')
    baseline = decode(original('baseline', inputs['baseline_sha256'], 65536), limit=65536)
    require(baseline.get('schema') == 'uif.foo-dynamic-baseline/1', 'proposal_baseline')
    original('checkpoint', pins['checkpoint_sha256'], 1024 * 1024)
    original('rollback_original', pins['rollback_sha256'], 1024 * 1024)
    enrollment = decode(artifacts.get('enrollment'), limit=128_000)
    require(digest(enrollment) == pins['enrollment_sha256'], 'proposal_enrollment')
    publication = request['publication']
    require(type(publication) is dict and set(publication) == {'schema',
        'publisher_enrollment_sha256', 'operation', 'continuation_sha256', 'continuation'}
        and publication['schema'] == 'uif.foo-protected-publish-probe-input/1'
        and publication['publisher_enrollment_sha256'] ==
            pinned_sha(profile['publisher_enrollment_sha256'])
        and publication['operation'] == request['operation']
        and type(request['operation']) is str
        and re.fullmatch('[0-9a-f]{32}', request['operation']), 'proposal_publication')
    proof = parse_continuation(publication['continuation'])
    require(continuation_fingerprint(proof) == publication['continuation_sha256'],
            'proposal_continuation')
    canonical = request['canonical']
    witness = _canonical(proof, canonical)
    require(digest(canonical) == pinned_sha(profile['canonical_sha256'])
            and destination['repository'] == proof.candidate.binding.repo, 'proposal_canonical')
    locator = dict(operation=request['operation'], continuation_sha256=continuation_fingerprint(proof),
                   canonical_sha256=digest(witness))
    observation = request['observations']
    require(type(observation) is dict and set(observation) == {'owner', 'installer', 'prior'}, 'proposal_observations')
    prior_row = deepcopy(observation['prior'])
    prior_row['process'] = ControlProcessIdentity(**prior_row['process'])
    prior = Active(**prior_row)
    processes = [ControlProcessIdentity(**observation[k]) for k in ('owner', 'installer')]
    require(len({p.pid for p in [*processes, prior.process]}) == 3, 'proposal_process_roles')
    recorded = request['prepared']
    require(type(recorded) is dict and set(recorded) == {'release_sha256', 'artifact_sha256', 'recipe_sha256',
                              'source_tree', 'argv_sha256'}, 'proposal_prepared')

    manifest_limit = 1024 * 1024
    manifest = decode(original('manifest', inputs['manifest_sha256'], manifest_limit),
                      limit=manifest_limit)
    payloads = _payloads(manifest, original)
    _separate([_path(destination['selection_path']), dynamic_release.SELECTION])
    require(_path(destination['entry_path']) == dynamic_release.target('launch.py')
            and destination['unit'] == dynamic_release.UNIT, 'proposal_entry')
    entry, prior_entry = payloads['launch.py']
    selection, prior_selection = payloads['selection.json']
    require(prior_entry is not None and prior_selection is not None, 'proposal_prior')
    for selector, launcher in ((prior_selection, prior_entry), (selection, entry)):
        selected = decode(selector, limit=4 * 1024 * 1024)
        require(selected.get('schema') == 'uif.stokowski-commissioned-normal/1'
                and selected.get('stage') == str(dynamic_release.STAGE)
                and selected.get('unit') == dynamic_release.UNIT
                and selected.get('launcher_sha256') == _pin(launcher), 'proposal_selection')
        pinned_sha(selected.get('interpreter_sha256'))
        pinned_sha(selected.get('authority_config_sha256'))
    source = decode(artifacts.get('source'), limit=128_000)
    require(digest(source) == pins['source_sha256'], 'proposal_source')

    def provenance(active, selection):
        return dict(schema='uif.foo-preparation-source/1', repository=destination['repository'],
            unit=destination['unit'], source_commit=active.source_commit,
            release_sha256=active.release_sha256, argv_sha256=active.argv_sha256,
            entry_sha256=active.entry_sha256, selection_sha256=selection,
            manifest_sha256=inputs['manifest_sha256'], baseline_sha256=inputs['baseline_sha256'])

    require(_pin(prior_entry) == prior.entry_sha256
            and source == provenance(prior, _pin(prior_selection)), 'proposal_prior')
    fields = dict(recorded, source_commit=witness['merge_commit'],
        checkpoint_sha256=pins['checkpoint_sha256'], prior=asdict(prior),
        selection_sha256=_pin(selection), entry_sha256=_pin(entry))
    for key in ('source_commit', 'source_tree'):
        require(type(fields[key]) is str and re.fullmatch('[0-9a-f]{40}', fields[key]),
                'proposal_source_identity')
    for key, value in fields.items():
        if key.endswith('_sha256'):
            pinned_sha(value)
    candidate = SimpleNamespace(**fields)
    successor = provenance(candidate, candidate.selection_sha256)
    require(digest(successor) == pins['successor_source_sha256'], 'proposal_successor')
    review = dict(inputs=inputs, locator=locator, prepared=fields,
        **{k: pins[k] for k in ('enrollment_sha256', 'source_sha256',
            'successor_source_sha256', 'rollback_sha256', 'checkpoint_sha256')})
    raw = wire(review)
    require(len(raw) <= 65536, 'proposal_size')
    profile['pins']['review_sha256'] = _pin(raw)
    PreparationPins(**{k: _path(v) if k.endswith('_path') else v
                       for k, v in profile['pins'].items()})
    profile['locator'] = locator
    return {'review-proposal.json': raw, 'profile-proposal.json': wire(profile),
            'successor-source-proposal.json': wire(successor)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True,
                        help='offline JSON envelope: request and artifacts (hex bytes)')
    args = parser.parse_args(argv)
    envelope = json.loads(args.input.read_bytes())
    require(set(envelope) == {'request', 'artifacts'}, 'proposal_envelope')
    files = render(envelope['request'], {k: bytes.fromhex(v)
                                       for k, v in envelope['artifacts'].items()})
    print(json.dumps({name: raw.decode('utf-8') for name, raw in files.items()}, sort_keys=True))


if __name__ == '__main__':
    main()
