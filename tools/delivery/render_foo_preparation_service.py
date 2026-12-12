"""Render or run the enrolled Foo preparation service for one retained operation.

The stable unit template starts only by explicit invocation of an instance.
It selects a private operation record by the validated instance ID. That
record points to the existing pinned production profile and, once separately
provisioned, the pinned reviewed preparation profile. The proposal and
preparation runs use the same instance name and distinct MainPID lifetimes.
"""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT)]

from tools.delivery.produce_foo_install_preparation import (
    LIMIT, SCHEMA as PRODUCTION_SCHEMA, produce_foo_install_preparation,
)
from uif.effect_authority import pinned_sha
from uif.handoff_store import decode, digest, require, wire
from uif.stokowski_cloudflare.native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from uif.stokowski_foo_install_site import _path, _separate
from uif.stokowski_foo_release_preparation_owner import prepare_foo_install_original

SCHEMA = 'uif.foo-release-preparation-service/1'
INVOCATION = 'uif.foo-release-preparation-service-invocation/1'
UNIT_PREFIX = 'uif-normal-release-preparation@'
UNIT = UNIT_PREFIX + '.service'
PROPOSAL_LIMIT = 1024 * 1024
PLAN_FIELDS = {'schema', 'native_unit', 'installer_unit', 'interpreter', 'entry',
               'invocation_root', 'proposal_root'}


def _unit_path(value):
    path = _path(value)
    require(re.fullmatch(r'/[A-Za-z0-9._/-]+', value), 'foo_preparation_service_path')
    return path


def _plan(row, expected_sha256):
    require(type(row) is dict and set(row) == PLAN_FIELDS and row['schema'] == SCHEMA
            and digest(row) == pinned_sha(expected_sha256), 'foo_preparation_service_plan')
    peers = [row['native_unit'], row['installer_unit']]
    require(all(type(unit) is str and re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.@-]*\.service', unit)
                and not unit.startswith(UNIT_PREFIX) for unit in peers)
            and peers[0] != peers[1], 'foo_preparation_service_peers')
    return {key: _unit_path(row[key]) for key in ('interpreter', 'entry', 'invocation_root',
                                                 'proposal_root')}


def render(plan, *, plan_path, plan_sha256):
    """Return exact reviewable systemd asset bytes from the pinned service plan."""
    paths = _plan(plan, plan_sha256)
    path = _unit_path(str(plan_path))
    _separate([path, *paths.values()])
    peers = f"{plan['native_unit']} {plan['installer_unit']}"
    service = (
        '[Unit]\nDescription=UIF enrolled release preparation for %i\n'
        f'After={peers}\n\n'
        '[Service]\nType=exec\nUser=0\nGroup=0\nUMask=0077\n'
        'NoNewPrivileges=yes\nRestart=no\nStandardOutput=journal\nStandardError=journal\n'
        f"ExecStart={paths['interpreter']} -I -B {paths['entry']} "
        f'run --plan {path} --plan-sha256 {plan_sha256} --operation %i\n'
    )
    return {UNIT: service.encode()}


def _profile(reference):
    require(type(reference) is dict and set(reference) == {'path', 'sha256'},
            'foo_preparation_service_profile')
    return _path(reference['path']), pinned_sha(reference['sha256'])


def run(*, plan_path, plan_sha256, operation):
    """Run as the exact owner unit; retain a proposal or consume a reviewed profile."""
    require(type(operation) is str and re.fullmatch(r'[0-9a-f]{32}', operation),
            'foo_preparation_service_operation')
    path = _unit_path(str(plan_path))
    plan = protected_record(path)
    paths = _plan(plan, plan_sha256)
    _separate([path, *paths.values()])
    owner_unit = UNIT_PREFIX + operation + '.service'
    read_owner = bind_control_systemd_identity(owner_unit)
    owner = read_owner()
    require(os.getresuid() == (0, 0, 0) and owner.pid == os.getpid(),
            'foo_preparation_service_owner')
    invocation_path = paths['invocation_root'] / ('invocation-' + operation + '.json')
    invocation = protected_record(invocation_path, secret=True)
    require(set(invocation) == {'schema', 'operation', 'production_profile', 'reviewed_profile'}
            and (invocation['schema'], invocation['operation']) == (INVOCATION, operation),
            'foo_preparation_service_invocation')
    production_path, production_sha256 = _profile(invocation['production_profile'])
    production = protected_record(production_path)
    template = production.get('profile')
    locator = production.get('locator')
    require(production.get('schema') == PRODUCTION_SCHEMA
            and digest(production) == production_sha256 and type(template) is dict
            and type(locator) is dict and locator.get('operation') == operation
            and template.get('owner_unit') == owner_unit
            and all(template.get(k) == plan[k] for k in ('installer_unit', 'native_unit')),
            'foo_preparation_service_production')
    proposal_root = paths['proposal_root']
    for location in (production_path, *(_path(template[k]) for k in
                     ('input_root', 'install_root', 'preparation_root'))):
        _separate([proposal_root, location])

    def current():
        require(read_owner() == owner and protected_record(path) == plan
                and protected_record(invocation_path, secret=True) == invocation
                and protected_record(production_path) == production,
                'foo_preparation_service_changed')

    current()
    files = produce_foo_install_preparation(profile_path=production_path,
                                           profile_sha256=production_sha256)
    consumer = decode(files['profile-proposal.json'], limit=LIMIT)
    consumer_sha256 = digest(consumer)
    # The private original fixes both profile pins for the independently
    # reviewed operation. Candidate files and paths stay out of the journal.
    proposal = wire(dict(status='proposal', operation=operation,
                         production_profile_sha256=production_sha256,
                         profile_sha256=consumer_sha256,
                         files={name: raw.decode('utf-8') for name, raw in files.items()}))
    require(0 < len(proposal) <= PROPOSAL_LIMIT, 'foo_preparation_service_proposal_size')
    leaf = 'proposal-' + operation + '.json'

    with _handoff_directory(proposal_root) as fd:
        def exact_proposal():
            require(_retained_handoff_bytes(fd, leaf, PROPOSAL_LIMIT) == proposal,
                    'foo_preparation_service_proposal_conflict')

        current()
        if invocation['reviewed_profile'] is not None:
            profile_path, profile_sha256 = _profile(invocation['reviewed_profile'])
            _separate([proposal_root, profile_path])
            require(consumer_sha256 == profile_sha256, 'foo_preparation_service_review_changed')
            exact_proposal()
            current()
            prepare_foo_install_original(profile_path=profile_path, profile_sha256=profile_sha256)
            exact_proposal()
            current()
            return dict(status='prepared', profile_sha256=profile_sha256,
                        installation_performed=False)

        try:
            _publish_private_original(fd, leaf, proposal, prefix='.preparation-proposal-',
                                      before_publish=current)
        except FileExistsError:
            pass
        exact_proposal()
        os.fsync(fd)
        current()
    return dict(status='proposal', leaf=leaf, proposal_sha256=sha256(proposal).hexdigest(),
                profile_sha256=consumer_sha256, installation_performed=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest='action', required=True)
    for action in ('render', 'run'):
        command = subcommands.add_parser(action)
        command.add_argument('--plan', type=Path, required=True)
        command.add_argument('--plan-sha256', required=True)
        if action == 'run':
            command.add_argument('--operation', required=True)
    args = parser.parse_args(argv)
    if args.action == 'render':
        with args.plan.open('rb') as stream:
            plan = decode(stream.read(LIMIT + 1), limit=LIMIT)
        sys.stdout.buffer.write(render(plan, plan_path=args.plan, plan_sha256=args.plan_sha256)[UNIT])
    else:
        print(wire(run(plan_path=args.plan, plan_sha256=args.plan_sha256,
                       operation=args.operation)).decode())


if __name__ == '__main__':
    main()
