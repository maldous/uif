from dataclasses import asdict, replace
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import test_stokowski_foo_publication_completion as fixtures
from uif.handoff_store import Hold, decode, digest
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_deployment_evidence_writer import FooVerifiedInstall
from uif.stokowski_foo_deployment_owner_originals import bind_foo_deployment_owner_originals
from uif.stokowski_foo_production_readbacks import FooDeploymentReadback, FooSelectedDestination
from uif.stokowski_foo_independent_probe import (
    InstalledSourceObservation, NoEffectHealthObservation, bind_foo_no_effect_probe_original,
)


class IndependentProbe(unittest.TestCase):
    def setUp(self):
        f = fixtures.PublicationCompletion()
        f.addCleanup = self.addCleanup
        f.setUp()
        self.proof, self.operation = f.proof, f.operation
        b = self.proof.candidate.binding
        self.canonical = Mock(return_value=f.canonical)
        self.formation = dict(issue_id=b.issue_id, scope_sha256=b.scope_sha256,
            repository=b.repo, run=b.run, candidate=b.candidate, installation_sha256=self.proof.installation_sha256,
            source_commit='a'*40, release_sha256='4'*64)
        self.previous, self.selected, probe_owner = (ControlProcessIdentity(i, str(i)*32) for i in (1,2,3))
        self.owner = Mock(return_value=probe_owner)
        self.install = Mock(return_value=FooVerifiedInstall(self.formation, self.previous, self.selected,
                                                            None, '3'*64, '5'*64))
        self.live = Mock(return_value=(self.selected, '3'*64, '5'*64))
        self.source = Mock(return_value=InstalledSourceObservation(self.selected, b.repo, 'a'*40, '4'*64, '5'*64))
        self.health = Mock(side_effect=lambda proof, deployed: NoEffectHealthObservation(
            self.selected, digest(asdict(deployed)), 'passed', 0, False, '6'*64))
        self.dest = FooSelectedDestination(b.repo, 'fixture.service', Path('/fixture/select'), Path('/fixture/receipts'),
                                          Path('/fixture/entry'))
        self.args = dict(destination=self.dest, install_enrollment_sha256='8'*64, probe_enrollment_sha256='9'*64,
            observe_probe_owner=self.owner, observe_install=self.install, observe_live=self.live,
            observe_installed_source=self.source, observe_canonical=self.canonical, observe_health=self.health)
        self.prepare = bind_foo_no_effect_probe_original(**self.args)

    def run_probe(self):
        return self.prepare(self.proof, self.operation)

    def test_exact_original_is_readable_by_shipped_consumer(self):
        result = self.run_probe()
        d = decode(result.raw)
        expected = self.health.call_args.args[1]
        self.assertIsInstance(expected, FooDeploymentReadback)
        self.assertEqual(d['deployment_sha256'], digest(asdict(expected)))
        self.assertEqual(d['probe']['receipt_sha256'], digest(decode(result.health_original)))
        self.assertEqual(self.health.call_count, 1)
        for dependency in (self.owner,self.live,self.source,self.install,self.canonical):
            self.assertEqual(dependency.call_count, 2)
        self.assertEqual(result.leaf, f"probe-{d['deployment_sha256']}.json")
        probe_root = Path('/fixture/probe')
        with patch('uif.stokowski_foo_deployment_owner_originals.protected_record', side_effect={
                    probe_root/result.leaf:d}.__getitem__):
            _, reader = bind_foo_deployment_owner_originals(install_root=Path('/fixture/installer'),
                probe_root=probe_root, install_enrollment_sha256='8'*64, probe_enrollment_sha256='9'*64)
            self.assertEqual(reader(self.proof, expected), d['probe'])

    def test_stale_install_and_override_source_refuse_before_health(self):
        original = self.install.return_value
        self.install.return_value = replace(original,selected=original.previous)
        with self.assertRaisesRegex(Hold, 'probe_install'):
            self.run_probe()
        self.install.return_value = original
        self.source.return_value = replace(self.source.return_value,source_commit='b'*40)
        with self.assertRaisesRegex(Hold, 'probe_source'):
            self.run_probe()
        self.health.assert_not_called()

    def test_live_change_after_probe_refuses(self):
        self.live.side_effect = [self.live.return_value,(self.previous,'3'*64,'5'*64)]
        with self.assertRaisesRegex(Hold, 'probe_changed'):
            self.run_probe()

    def test_canonical_change_after_probe_refuses(self):
        orig = self.canonical.return_value
        self.canonical.side_effect = [orig, dict(orig, pr=dict(orig['pr'], mergedAt='later'))]
        with self.assertRaisesRegex(Hold, 'probe_changed'):
            self.run_probe()

    def test_in_place_install_formation_drift_refuses(self):
        valid_health = self.health.side_effect
        def mutate(proof, dep):
            self.formation['source_commit'] = 'b'*40
            return valid_health(proof,dep)
        self.health.side_effect = mutate
        with self.assertRaisesRegex(Hold, 'probe_install'):
            self.run_probe()

    def test_no_effect_is_observed_not_set_by_builder(self):
        for bad in (dict(model_calls=1), dict(model_calls=False), dict(live_effects=True),
                    dict(deployment_sha256="0"*64), dict(outcome="held")):
            with self.subTest(bad=bad):
                self.health.side_effect = lambda proof, dep: replace(NoEffectHealthObservation(
                    self.selected, digest(asdict(dep)), 'passed', 0, False, '6'*64), **bad)
                with self.assertRaisesRegex(Hold, 'probe_health'):
                    self.run_probe()

    def test_same_owner_is_refused_by_enrollment_and_running_identity(self):
        with self.assertRaisesRegex(Hold, 'probe_binding'):
            bind_foo_no_effect_probe_original(**dict(self.args,probe_enrollment_sha256='8'*64))
        self.owner.return_value = self.selected
        with self.assertRaisesRegex(Hold, 'probe_source_identity'):
            self.run_probe()

    def test_production_factory_uses_shipped_guarded_readers(self):
        from uif.stokowski_foo_independent_probe import bind_enrolled_foo_no_effect_probe_original
        from uif.stokowski_normal_terminal_completion import continuation_fingerprint
        root = Path('/fixture/install')
        install = self.install.return_value
        original = dict(schema='uif.foo-enrolled-install-original/1', enrollment_sha256='8'*64,
            operation=self.operation, continuation_sha256=continuation_fingerprint(self.proof),
            formation=install.formation, previous=asdict(install.previous), selected=asdict(install.selected),
            previous_selection_sha256=install.previous_selection_sha256,
            argv_sha256=install.argv_sha256, entry_sha256=install.entry_sha256)
        with patch('uif.stokowski_foo_deployment_owner_originals.protected_record', side_effect={
                    root/('install-'+self.operation+'.json'):original}.__getitem__), patch(
                    'uif.stokowski_foo_production_readbacks.bind_foo_live_destination_observer',return_value=self.live):
            bound=bind_enrolled_foo_no_effect_probe_original(destination=self.dest,install_root=root,
                probe_root=Path('/fixture/probe'), install_enrollment_sha256='8'*64,probe_enrollment_sha256='9'*64,
                observe_probe_owner=self.owner,observe_installed_source=self.source,
                observe_canonical=self.canonical,observe_health=self.health)
            result=bound(self.proof,self.operation)
            self.assertEqual(decode(result.raw)['probe']['source_commit'], 'a'*40)
            original['enrollment_sha256']='9'*64
            with self.assertRaisesRegex(Hold,'original_install'):
                bound(self.proof,self.operation)

    def test_production_source_pin_requires_exact_operation_original(self):
        from uif.stokowski_normal_terminal_completion import continuation_fingerprint
        install = self.install.return_value
        original = dict(schema="uif.foo-enrolled-install-original/1", enrollment_sha256="8"*64,
            operation=self.operation, continuation_sha256=continuation_fingerprint(self.proof),
            formation=install.formation, previous=asdict(install.previous), selected=asdict(install.selected),
            previous_selection_sha256=install.previous_selection_sha256,
            argv_sha256=install.argv_sha256, entry_sha256=install.entry_sha256)
        self.source.return_value = replace(self.source.return_value, install_original_sha256=digest(original))
        self.assertTrue(self.run_probe().raw)
        original['operation'] = 'f'*32
        self.source.return_value = replace(self.source.return_value, install_original_sha256=digest(original))
        with self.assertRaisesRegex(Hold, 'exact_install_original'):
            self.run_probe()
