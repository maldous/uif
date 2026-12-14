from hashlib import sha256
from pathlib import Path
from unittest import TestCase

from uif.handoff_store import Hold, decode, digest
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from tools.delivery.render_foo_coupled_profiles import control_site, render_profiles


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
