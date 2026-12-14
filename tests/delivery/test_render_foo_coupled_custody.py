"""Pure directional custody projection tests."""
from copy import deepcopy
import importlib.util
from pathlib import Path
from unittest import TestCase

from uif.handoff_store import Hold, decode, digest


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('coupled_custody', ROOT / 'tools/delivery/render_foo_coupled_custody.py')
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


class CoupledCustodyTests(TestCase):
    def setUp(self):
        self.prior = dict(schema='uif.foo-normal-owner-configuration/1', installation_sha256='1'*64,
            release_sha256='2'*64, workspace_root='/work', plan_heads='/heads', plan_records='/records',
            stage_policies='/stages', admission_leaves='/admissions', publisher_journal='/journal',
            publisher_endpoint=dict(path='/run/publisher', uid=0), control_endpoint=dict(path='/run/control', uid=983),
            native_workspace_endpoint=dict(path='/run/native', uid=1000), control_unit='control.service')
        self.selected = dict(self.prior, schema='uif.foo-normal-owner-configuration/3',
            writer_barrier=dict(directory='/writer',device=1,inode=2,operation_sha256='3'*64),
            physical_release_sha256='4'*64)
        stock = dict(release='stock',uid=1000,gid=1000,build_sha256='5'*64,policy_sha256='6'*64,
            workspace_root='/work',policy='/stock/policy',profile='/stock/profile',binary='/stock/bin',socket='/run/stock')
        self.launcher = dict(schema='uif.foo-configured-normal-launcher/1', owner=dict(path='/owner/prior.json',sha256=digest(self.prior)),
            publisher=dict(path='/publisher',sha256='7'*64),source=dict(path='/source',sha256='8'*64),
            review=dict(path='/review',sha256='9'*64),author_manifest='YWJj',author_manifest_sha256='a'*64,
            stock=stock,stock_metadata='/stock/meta',stock_class=dict(path='/class',sha256='b'*64),
            control_material='/control/material',deployment_socket='/run/deploy',deployment_unit='deploy.service',
            custody_unit='custody.service',journal_root='/launch/journal',event_root='/launch/events',evidence_root='/launch/evidence')
        self.selected_launcher = dict(self.launcher, owner=dict(path='/owner/forward.json',sha256=digest(self.selected)))
        self.profile = dict(schema='uif.foo-normal-custody-service/1',installation_sha256='1'*64,release_sha256='2'*64,
            socket='/run/custody',native_gid=1000,native_unit='native.service',namespace_site='/custody/site',
            namespace_sha256='c'*64,writer_root='/custody/writers',journal_root='/custody/journal',
            publisher_enrollment='/custody/publisher',publisher_profile='/publisher/profile',
            publisher_profile_sha256='d'*64,writer_launcher_profile='/launch/prior.json',
            writer_launcher_profile_sha256=digest(self.launcher))

    def render(self, **overrides):
        values = dict(profile=self.profile,prior_launcher=self.launcher,selected_launcher=self.selected_launcher,
            selected_launcher_path='/launch/forward.json',prior_owner=self.prior,selected_owner=self.selected,
            selected_owner_path='/owner/forward.json')
        return M.render_custody_profile(**(values | overrides))

    def test_changes_only_paired_writer_launcher_reference(self):
        before = deepcopy(self.profile)
        result = decode(self.render())
        self.assertEqual(result, self.profile | dict(writer_launcher_profile='/launch/forward.json',
            writer_launcher_profile_sha256=digest(self.selected_launcher)))
        self.assertEqual(before, self.profile)

    def test_recovered_optional_runtime_hooks_may_differ(self):
        selected = self.selected_launcher | dict(effect_stream=dict(path='/stream',sha256='d'*64),
                                                 publish_recovery=dict(path='/recovery',sha256='e'*64))
        self.assertEqual(decode(self.render(selected_launcher=selected))['writer_launcher_profile_sha256'],
                         digest(selected))

    def test_publisher_pair_and_independent_native_gid_are_preserved(self):
        profile = self.profile | dict(publisher_profile='/publisher/profile',
                                      publisher_profile_sha256='d'*64)
        self.assertEqual(decode(self.render(profile=profile))['publisher_profile_sha256'], 'd'*64)
        self.assertEqual(decode(self.render(profile=profile | dict(native_gid=1001)))['native_gid'],1001)
        for missing in ('publisher_profile','publisher_profile_sha256'):
            with self.assertRaisesRegex(Hold, 'profile'):
                self.render(profile={k:v for k,v in profile.items() if k!=missing})

    def test_refuses_launcher_pin_owner_or_protocol_drift(self):
        for values in (dict(profile=self.profile | dict(writer_launcher_profile_sha256='f'*64)),
                       dict(selected_launcher=self.selected_launcher | dict(stock_metadata='/other')),
                       dict(selected_owner=self.selected | dict(release_sha256='f'*64)),
                       dict(profile=self.profile | dict(release_sha256='f'*64))):
            with self.subTest(values=values), self.assertRaises(Hold):
                self.render(**values)

    def test_refuses_missing_writer_pair_and_unavailable_prior_launcher(self):
        profile = deepcopy(self.profile); profile.pop('writer_launcher_profile_sha256')
        with self.assertRaisesRegex(Hold, 'profile'):
            self.render(profile=profile)
        with self.assertRaises(Hold):
            self.render(prior_launcher={})
