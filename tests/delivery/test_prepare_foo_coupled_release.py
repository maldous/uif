from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_isolation_artifacts import ROLES
from uif.stokowski_foo_isolation_effective import _plan
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from tools.delivery import prepare_foo_coupled_release as subject


class CoupledReleasePreparationTests(TestCase):
    def setUp(self):
        self.intent = HeldOverlayIntent('1' * 64, '2' * 64, '3' * 64, 'old',
                                        '4' * 64, '5' * 64, '6' * 64)
        self.members, directions = {}, {}
        for direction, release, mark in (('predecessor', '2'*64, 'a'),
                                         ('forward', '3'*64, 'b'), ('inverse', '6'*64, 'c')):
            roles, units = {}, {}
            for role in ROLES:
                targets = {}
                for kind in ('launcher', 'configuration', 'service'):
                    target = f'/installed/{role}/{kind}'
                    targets[kind] = target
                    row = self.members.setdefault(target, dict(role=role, kind='code' if kind == 'launcher' else kind))
                    row[direction] = dict(artifact=dict(path=f'/stage/{direction}/{role}-{kind}', sha256=mark*64),
                                          custody=dict(uid=0, gid=0, mode=0o444, acl=None))
                roles[role] = dict(**targets, startup=None, readers=[], sockets=[])
                units[role] = dict(unit=f'{role}.service', execstart_sha256=mark*64, socket_units=[])
            selector, configuration = '/installed/selector', '/installed/shared-configuration'
            for target, kind in ((selector, 'selector'), (configuration, 'configuration')):
                self.members.setdefault(target, dict(role='shared', kind=kind))[direction] = dict(
                    artifact=dict(path=f'/stage/{direction}/{kind}', sha256=mark*64),
                    custody=dict(uid=0, gid=0, mode=0o444, acl=None))
            directions[direction] = dict(release_sha256=release, roles=roles, selector=selector,
                                         configuration=configuration, units=units)
        self.manifest = dict(schema='uif.foo-isolation-coupled-artifacts/1', installation_sha256='1'*64,
            operation_sha256='4'*64, held_intent_sha256=digest(self.intent.__dict__), custody_sha256='5'*64,
            members=self.members, directions={key: {name: value for name, value in row.items() if name != 'units'}
                                              for key, row in directions.items()})
        self.predecessor = {name: directions['predecessor'][name] for name in ('selector', 'configuration', 'roles')}
        self.units = directions['predecessor']['units']
        self.plan = dict(schema='uif.foo-isolation-effective-plan/1', installation_sha256='1'*64,
            manifest_sha256=digest(self.manifest), directions={})
        for direction, selected in directions.items():
            self.plan['directions'][direction] = dict(release_sha256=selected['release_sha256'],
                roles=selected['roles'], selector=selected['selector'], configuration=selected['configuration'],
                members=subject._manifest_projection(self.manifest, direction), units=selected['units'])

    def test_actual_effective_plan_parser_and_all_directional_joins(self):
        plan = _plan(wire(self.plan))
        subject._verify_plan(plan=plan, manifest=self.manifest, predecessor=self.predecessor,
                             predecessor_units=self.units)
        changed = deepcopy(plan)
        changed['directions']['inverse']['members'].clear()
        with self.assertRaises(Hold):
            subject._verify_plan(plan=changed, manifest=self.manifest, predecessor=self.predecessor,
                                 predecessor_units=self.units)

    def test_real_assembler_output_joins_the_effective_parser(self):
        from tests.delivery.test_assemble_foo_coupled_images import CoupledImagesTests
        fixture = CoupledImagesTests('test_complete_images_pass_existing_protected_verifier_shape')
        fixture.setUp()
        _, manifest = fixture.assemble()
        plan = dict(schema='uif.foo-isolation-effective-plan/1', installation_sha256='1'*64,
                    manifest_sha256=digest(manifest), directions={})
        for direction, selected in manifest['directions'].items():
            units = {}
            for role, binding in selected['roles'].items():
                sockets = [dict(unit=f'{role}-{index}.socket', fragment=fragment,
                                state_sha256='d'*64)
                           for index, fragment in enumerate(binding['sockets'])]
                units[role] = dict(unit=f'{role}.service', execstart_sha256='c'*64,
                                   socket_units=sockets)
            plan['directions'][direction] = dict(release_sha256=selected['release_sha256'],
                roles=selected['roles'], selector=selected['selector'],
                configuration=selected['configuration'],
                members=subject._manifest_projection(manifest, direction), units=units)
        parsed = _plan(wire(plan))
        predecessor = {key: parsed['directions']['predecessor'][key]
                       for key in ('selector', 'configuration', 'roles')}
        subject._verify_plan(plan=parsed, manifest=manifest, predecessor=predecessor,
                             predecessor_units=parsed['directions']['predecessor']['units'])

    def test_refuse_directional_service_substitution(self):
        changed = deepcopy(self.plan)
        changed['directions']['inverse']['units']['native']['unit'] = 'unrelated.service'
        with self.assertRaisesRegex(Hold, 'manager_identity'):
            subject._verify_plan(plan=_plan(wire(changed)), manifest=self.manifest,
                                 predecessor=self.predecessor, predecessor_units=self.units)

    def test_check_brackets_reads_and_never_requests_stage_write(self):
        enrollment = dict(schema='uif.foo-coupled-stage-enrollment/1', stage_parent='/stage',
            installation_sha256='1'*64, operation_sha256='4'*64,
            held_intent_sha256=digest(self.intent.__dict__), manifest_sha256=digest(self.manifest))
        documents = {Path('/enrollment'): wire(enrollment), Path('/effective'): wire(self.plan)}
        checks = []
        def read(path, pin, custody=None):
            raw = documents[Path(path)]
            self.assertEqual(sha256(raw).hexdigest(), pin)
            return raw
        with patch.object(subject, '_read', side_effect=read), \
             patch.object(subject, 'read_predecessor', return_value=({}, '7'*64, self.predecessor, self.units)), \
             patch.object(subject, 'assemble', return_value=({}, self.manifest)) as assemble, \
             patch.object(subject, 'prepare', return_value={'status': 'not-prepared'}) as stage:
            result = subject.prepare_coupled_release(intent=self.intent, predecessor_path='/pre',
                predecessor_sha256='8'*64, stage_enrollment_path='/enrollment',
                stage_enrollment_sha256=sha256(documents[Path('/enrollment')]).hexdigest(), additions={},
                replacements={'forward': {}, 'inverse': {}}, directions=self.manifest['directions'],
                effective_plan_path='/effective', effective_plan_sha256=sha256(documents[Path('/effective')]).hexdigest(),
                unchanged_anchors={}, verify_installer_exclusion=lambda: checks.append(True) or True, check=True)
        self.assertEqual(result['status'], 'not-prepared')
        self.assertGreaterEqual(len(checks), 3)
        self.assertTrue(stage.call_args.kwargs['check'])
        self.assertEqual(assemble.call_args.kwargs['artifact_root'], Path('/stage') / ('4'*64))
