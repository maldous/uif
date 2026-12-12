"""Detached template qualification observes existing installer custody only."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tools.delivery import qualify_foo_preparation_service as qualification
from tools.delivery import render_foo_preparation_service as service
from uif.handoff_store import Hold, digest, wire


class PreparationServiceQualification(TestCase):
    def setUp(self):
        scratch = Path(self.enterContext(TemporaryDirectory()))
        self.plan = dict(schema=service.SCHEMA, installer_unit='installer.service',
                         native_unit='native.service', interpreter='/usr/bin/python3.12',
                         entry='/opt/uif/tools/delivery/render_foo_preparation_service.py',
                         invocation_root='/var/lib/uif/preparation-invocations',
                         proposal_root='/var/lib/uif/preparation-proposals')
        self.installer_profile = dict(installer_unit='installer.service', native_unit='native.service',
                                     input_root='/var/lib/uif/publication',
                                     install_root='/var/lib/uif/installer',
                                     preparation_root='/var/lib/uif/prepared')
        self.options = dict(configuration=Path('/etc/uif/config'), configuration_sha256='1'*64,
                            installer_profile=Path('/etc/uif/installer-profile'),
                            installer_profile_sha256=digest(self.installer_profile),
                            plan=scratch / 'plan.json', plan_target=Path('/etc/uif/preparation.json'),
                            unit_file=scratch / service.UNIT)
        self.config = object()
        self.enterContext(patch.object(qualification, 'read_foo_normal_owner_configuration',
                                       return_value=self.config))
        self.enterContext(patch.object(qualification, 'protected_record',
                                       return_value=self.installer_profile))
        self.bind = self.enterContext(patch.object(qualification, 'bind_foo_install_site'))

    def stage(self):
        self.options['plan_sha256'] = digest(self.plan)
        self.options['plan'].write_bytes(wire(self.plan))
        unit = service.render(self.plan, plan_path=self.options['plan_target'],
                              plan_sha256=self.options['plan_sha256'])[service.UNIT]
        self.options['unit_file'].write_bytes(unit)
        return unit

    def test_exact_template_uses_read_only_installer_binding(self):
        unit = self.stage()
        result = qualification.qualify(**self.options)
        self.assertEqual(result['status'], 'preparation-template-qualified')
        self.assertEqual(result['unit_sha256'], sha256(unit).hexdigest())
        self.assertEqual(self.options['unit_file'].read_bytes(), unit)
        self.bind.assert_called_once_with(config=self.config,
                                         profile_path=self.options['installer_profile'],
                                         profile_sha256=self.options['installer_profile_sha256'],
                                         check_only=True)

    def test_changed_unit_or_wrong_installer_peer_holds(self):
        unit = self.stage()
        self.options['unit_file'].write_bytes(unit + b'\nRestart=always\n')
        with self.assertRaisesRegex(Hold, 'foo_preparation_qualification_unit_bytes'):
            qualification.qualify(**self.options)
        self.plan['installer_unit'] = 'other.service'
        self.stage()
        with self.assertRaisesRegex(Hold, 'foo_preparation_qualification_peers'):
            qualification.qualify(**self.options)

    def test_proposal_root_cannot_overlap_installer_custody(self):
        self.plan['proposal_root'] = self.installer_profile['preparation_root'] + '/proposals'
        self.stage()
        with self.assertRaisesRegex(Hold, 'foo_install_site_separation'):
            qualification.qualify(**self.options)
