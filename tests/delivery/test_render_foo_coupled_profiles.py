from hashlib import sha256
from copy import deepcopy
from pathlib import Path
from unittest import TestCase

from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from tools.delivery.render_foo_coupled_profiles import control_site, render_profiles, render_source_metadata, validate_source_profile


class CoupledProfileTests(TestCase):
    def setUp(self):
        self.intent = HeldOverlayIntent('1'*64, '2'*64, '3'*64, 'before', '4'*64, '5'*64, '6'*64)
        prior = dict(schema='uif.foo-normal-owner-configuration/1', installation_sha256='1'*64,
                     release_sha256='7'*64)
        self.config = dict(prior, schema='uif.foo-normal-owner-configuration/3',
            writer_barrier=dict(directory='/barrier', device=1, inode=2, operation_sha256='4'*64))
        registration = dict(schema='uif.foo-independent-probe-readers/1', owner='/old/config',
                            owner_sha256=digest(prior), accounting_sha256='8'*64)
        shared = dict(destination=dict(unit='native.service', selection_path='/delivery/selection',
                      entry_path='/base/launch.py'), publisher_enrollment_sha256='9'*64,
                      install_enrollment_sha256='a'*64, probe_enrollment_sha256='b'*64,
                      input_root='/inputs', install_root='/installs')
        probe = dict(shared, schema='uif.foo-independent-probe-site/1',
                     callback_enrollment_sha256=digest(registration))
        self.args = dict(intent=self.intent, prior_owner=prior, owner_path=Path('/new/config'),
            selector=dict(schema='uif.stokowski-commissioned-normal/1', stage='/base', mode='normal',
                          unit='native.service', release_sha256='2'*64,
                          launcher_sha256=sha256(b'before').hexdigest()),
            previous_launcher=b'before', launcher=b'after', probe=probe, probe_path=Path('/new/probe'),
            registration=registration, installer=dict(shared, schema='uif.foo-install-site/1',
                native_unit='native.service', release_sha256='7'*64, installation_sha256='1'*64,
                probe_profile_path='/old/probe', probe_profile_sha256=digest(probe)),
            previous_control_owner=Path('/old/control'), retained_source_records=Path('/retained'),
            previous_control=control_site(configuration_path=Path('/old/control'),
                configuration_sha256=digest(prior), retained_source_records=Path('/retained'),
                publication_only=True))

    def test_complete_chain_in_both_directions(self):
        for direction, pin in [('forward', '3'*64), ('inverse', '6'*64)]:
            owner = dict(self.config, physical_release_sha256=pin)
            result = render_profiles(direction=direction, selected_owner=owner, **self.args)
            registration, probe, installer = (decode(result[k]) for k in ('registration', 'probe', 'installer'))
            self.assertEqual(registration['owner_sha256'], digest(owner))
            self.assertEqual(probe['callback_enrollment_sha256'], digest(registration))
            self.assertEqual(installer['probe_profile_sha256'], digest(probe))
            self.assertEqual(installer['destination'], self.args['installer']['destination'])
            self.assertEqual(decode(result['selector'])['release_sha256'], pin)
            self.assertIn(b"'publication_only': True", result['control'])
            self.assertIn(digest(owner).encode(), result['control'])

    def test_rejects_prior_drift_and_wrong_direction(self):
        for update in (dict(previous_launcher=b'other'), dict(previous_control=b'other'),
                       dict(registration=dict(self.args['registration'], owner_sha256='e'*64)),
                       dict(probe=dict(self.args['probe'], input_root='/other'))):
            with self.assertRaises(Hold):
                render_profiles(direction='forward', selected_owner=dict(self.config,
                    physical_release_sha256='3'*64), **dict(self.args, **update))
        with self.assertRaises(Hold):
            render_profiles(direction='inverse', selected_owner=dict(self.config,
                physical_release_sha256='3'*64), **self.args)



def source_metadata_inputs(*, physical_release_sha256='3'*64):
    """Synthetic complete v1/v3 owner fixture; never a production grant."""
    prior = dict(schema='uif.foo-normal-owner-configuration/1',installation_sha256='1'*64,
        release_sha256='2'*64,control_unit='control.service',workspace_root='/workspace',
        plan_heads='/plan-heads',plan_records='/plan-records',stage_policies='/stage-policies',
        admission_leaves='/admissions',publisher_journal='/publisher-journal',
        publisher_endpoint=dict(path='/run/publisher/socket',uid=0),
        control_endpoint=dict(path='/run/control/socket',uid=983),
        native_workspace_endpoint=dict(path='/run/native/socket',uid=1000))
    selected = dict(deepcopy(prior),schema='uif.foo-normal-owner-configuration/3',
        physical_release_sha256=physical_release_sha256,
        writer_barrier=dict(directory='/writer-barrier',device=1,inode=2,operation_sha256='4'*64))
    profile_pin = '5'*64
    metadata = dict(schema='uif.foo-source-metadata/1',source_profile_sha256=profile_pin,
        owner_sha256=digest(prior),approval_root='/metadata-approvals',
        stage_approval_root='/metadata-stage',outbox='/metadata-outbox',event_root='/native-events')
    return dict(prior_owner=prior,selected_owner=selected,metadata=metadata,profile_sha256=profile_pin)


class SourceMetadataProjectionTests(TestCase):
    def test_only_owner_digest_changes_in_each_direction_and_inputs_stay_exact(self):
        for pin in ('3'*64,'6'*64):
            args = source_metadata_inputs(physical_release_sha256=pin)
            before = deepcopy(args)
            result = render_source_metadata(**args)
            self.assertEqual(result,wire(dict(args['metadata'],owner_sha256=digest(args['selected_owner']))))
            self.assertEqual(decode(result)['source_profile_sha256'],args['profile_sha256'])
            self.assertEqual(before,args)
            self.assertEqual(set(decode(result)),set(args['metadata']))

    def test_exact_metadata_schema_and_both_original_pins_required(self):
        for mutate in (lambda m:m.update(extra=True), lambda m:m.pop('event_root'),
                       lambda m:m.update(schema='uif.foo-source-metadata/2'),
                       lambda m:m.update(owner_sha256='f'*64),
                       lambda m:m.update(source_profile_sha256='e'*64)):
            args = source_metadata_inputs()
            mutate(args['metadata'])
            with self.subTest(metadata=args['metadata']),self.assertRaisesRegex(Hold,'metadata_pin'):
                render_source_metadata(**args)
        with self.assertRaises(Hold):
            render_source_metadata(**(source_metadata_inputs()|dict(profile_sha256='not-a-pin')))

    def test_v3_cannot_change_grants_endpoints_or_roots(self):
        updates = (dict(release_sha256='7'*64),dict(installation_sha256='8'*64),
                   dict(workspace_root='/other-workspace'),dict(publisher_journal='/other-journal'),
                   dict(control_endpoint=dict(path='/new-control/socket',uid=983)),dict(control_unit='other.service'))
        for update in updates:
            args = source_metadata_inputs()
            args['selected_owner'].update(update)
            with self.subTest(update=update),self.assertRaisesRegex(Hold,'owner_changed'):
                render_source_metadata(**args)

    def test_owner_and_barrier_schemas_are_exact(self):
        for which,key,value in (('prior_owner','extra',True),('selected_owner','extra',True),
                                ('prior_owner','schema','uif.foo-normal-owner-configuration/2'),
                                ('selected_owner','schema','uif.foo-normal-owner-configuration/2')):
            args = source_metadata_inputs()
            args[which][key] = value
            with self.subTest(which=which,key=key),self.assertRaisesRegex(Hold,'owner_schema'):
                render_source_metadata(**args)
        for gate in (dict(directory='/barrier',device=True,inode=2,operation_sha256='4'*64),
                     dict(directory='/barrier',device=1,inode=0,operation_sha256='4'*64)):
            args = source_metadata_inputs()
            args['selected_owner']['writer_barrier'] = gate
            with self.assertRaisesRegex(Hold,'barrier'):
                render_source_metadata(**args)
        with self.assertRaisesRegex(Hold,'barrier'):
            render_source_metadata(**source_metadata_inputs(physical_release_sha256='2'*64))

    def test_canonical_disjoint_roots_required_without_repairing_paths(self):
        for field,value in (('approval_root','relative'),('approval_root','/'),
                            ('stage_approval_root','/metadata-approvals/child'),
                            ('event_root','/workspace/events'),('outbox','/metadata-outbox/'),
                            ('event_root','/metadata-outbox/../events'),('outbox','/writer-barrier/outbox')):
            args = source_metadata_inputs()
            args['metadata'][field] = value
            with self.subTest(field=field,value=value),self.assertRaises(Hold):
                render_source_metadata(**args)
        args = source_metadata_inputs()
        args['prior_owner']['plan_records'] = '/plan-heads/records'
        args['selected_owner']['plan_records'] = '/plan-heads/records'
        args['metadata']['owner_sha256'] = digest(args['prior_owner'])
        with self.assertRaisesRegex(Hold,'roots'):
            render_source_metadata(**args)

    def test_normal_owner_fixture_matches_real_reader_exact_fields(self):
        from dataclasses import fields
        from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
        args = source_metadata_inputs()
        names = {'schema',*(field.name for field in fields(FooNormalOwnerConfiguration))}
        self.assertEqual(set(args['prior_owner']),names-{'writer_barrier','physical_release_sha256'})
        self.assertEqual(set(args['selected_owner']),names)


def source_profile():
    return dict(schema='uif.foo-normal-source-owner-profile/1',installation_sha256='1'*64,
        release_sha256='2'*64,socket='/run/source.sock',source_unit='source.service',
        native_unit='native.service',native_gid=1000,source_root='/source',approval_root='/approvals',
        publication_journal='/journal-pub',refresh_journal='/journal-refresh')


class CoupledSourceProfileTests(TestCase):
    def check(self, profile, **changes):
        f = source_metadata_inputs()
        metadata = dict(f['metadata'], source_profile_sha256=digest(profile), **changes)
        return validate_source_profile(profile=profile,metadata=metadata,prior_owner=f['prior_owner'])

    def test_profile_pins_and_all_root_pairs(self):
        profile = source_profile()
        self.assertTrue(self.check(profile))
        for key in ('source_root','approval_root','publication_journal','refresh_journal'):
            for name in ('approval_root','stage_approval_root','outbox','event_root'):
                with self.subTest(key=key,metadata=name),self.assertRaisesRegex(Hold,'overlap'):
                    self.check(profile,**{name:profile[key]+'/nested'})
        for key,value in [('schema','wrong'),('native_unit','source.service'),('native_gid',True),
                          ('release_sha256','9'*64),('socket','/run/native/socket'),
                          ('approval_root','/source/approvals')]:
            with self.subTest(field=key),self.assertRaises(Hold):
                self.check(dict(profile,**{key:value}))
