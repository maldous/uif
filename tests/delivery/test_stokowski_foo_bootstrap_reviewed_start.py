"""Cold-start checks never authorize from a fabricated later start receipt."""
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif import stokowski_foo_bootstrap_reviewed_start as start


class ReviewedStartTests(TestCase):
    def setUp(self):
        self.directory = Path('/owner/coupled-release/operation')
        self.intent = HeldOverlayIntent('1'*64, '2'*64, '3'*64, 'a'*32,
            sha256(b'operation').hexdigest(), '4'*64, '5'*64)
        self.projects = ('ANQR', 'CIX', 'CQ', 'Cloud', 'OffMenu', 'UIF')
        self.installer = ControlProcessIdentity(40, 'f'*32)
        self.native = ControlProcessIdentity(41, 'c'*32)
        self.probe = ControlProcessIdentity(42, 'e'*32)
        self.excluded = True

    def bind(self, direction):
        intent = self.intent
        previous = intent.predecessor_invocation if direction == 'forward' else 'b'*32
        release = intent.successor_release_sha256 if direction == 'forward' else intent.inverse_release
        checkpoint = dict(direction=direction)
        site = dict(schema='uif.foo-isolation-native-start/1', installation_sha256=intent.installation_sha256,
                    operation_sha256=intent.operation_sha256, intent_sha256=digest(asdict(intent)),
                    manifest_sha256='6'*64, projects=list(self.projects), native_unit='native.service')
        selection = dict(unit=site['native_unit'], release_sha256=release, launcher_sha256='8'*64)
        destination = dict(selection_path='/owner/selection.json')
        site['directions'] = {direction: dict(destination=destination, launcher_sha256='8'*64)}
        row = dict(destination=destination, isolated_direction=direction, operation_sha256=intent.operation_sha256,
                   installation_sha256=intent.installation_sha256, release_sha256=release,
                   continuation_sha256=digest(checkpoint), selection_sha256=digest(selection))
        pins = dict(binding_sha256=digest(row), checkpoint_sha256=digest(checkpoint))
        original = dict(operation='operation', manifest='6'*64, held_intent_sha256=site['intent_sha256'],
                        isolated_readers={direction:pins})
        site['original_sha256'] = digest(original)
        switch = {k:site[k] for k in ('installation_sha256','operation_sha256','intent_sha256',
                                       'manifest_sha256','original_sha256')}
        switch.update(schema='uif.foo-isolation-switch-owner/1', observer_unit='bootstrap.service',
                      effective_plan_sha256='9'*64, native_start=dict(path='/owner/start.json', sha256=digest(site)))
        marker = dict(schema='uif.foo-isolation-switch/1', direction=direction, operation_sha256=intent.operation_sha256,
                      original_sha256=digest(original), intent_sha256=site['intent_sha256'], manifest_sha256='6'*64,
                      predecessor_invocation=previous, stop_entry_sha256='0'*64, stop_receipt_sha256='7'*64,
                      selection_sha256=digest(selection), release_sha256=release, **pins)
        action = dict(schema='uif.foo-isolation-native-start-action/1', operation_sha256=intent.operation_sha256,
                      direction=direction, entry_sha256=digest(marker), enrollment_sha256=digest(site),
                      stop_entry_sha256='0'*64, stop_receipt_sha256='7'*64, unit='native.service',
                      previous_pid=39, previous_invocation=previous, launcher_sha256='8'*64)
        folder = Path('/owner/operation')/('forward' if direction == 'forward' else 'inverse')
        self.docs = {Path('/owner/switch.json'):switch, Path('/owner/start.json'):site,
                     Path('/owner/selection.json'):selection, folder/'checkpoint.json':checkpoint,
                     self.directory/'intent.json':original, self.directory/('held-switch-'+direction+'.json'):marker,
                     self.directory/('native-start-'+direction+'.json'):action}
        self.enterContext(patch.object(start, 'protected_record', side_effect=self.docs.__getitem__))
        reader = SimpleNamespace(row=row, destination=SimpleNamespace(selection_path=Path('/owner/selection.json')),
            units=('native.service','probe.service','bootstrap.service'),
            current=lambda role:(self.native,self.probe,self.installer))
        self.factory = self.enterContext(patch.object(start,'HeldReadBinding',return_value=reader))
        self.check = start.bind_foo_bootstrap_reviewed_start(intent=intent, manifest_sha256='6'*64,
            operation_directory=self.directory, switch_path=Path('/owner/switch.json'), switch_sha256=digest(switch),
            effective_plan_sha256='9'*64, verify_installer_exclusion=lambda:self.excluded)
        self.args = (intent,'6'*64,direction,digest(row),digest(checkpoint),(self.installer,self.native),self.projects)
        self.assertTrue(self.check(*self.args))
        self.assertEqual(self.factory.call_args.kwargs['path'], folder/'readers/native.json')

    def test_forward_requires_actual_installer_native_pair_and_exclusion(self):
        self.bind('forward')
        with self.assertRaisesRegex(Hold, 'identity'):
            self.check(*self.args[:5], (self.native,self.probe), self.projects)
        self.excluded = False
        with self.assertRaisesRegex(Hold, 'scope'):
            self.check(*self.args)

    def test_inverse_rejects_old_action_and_replaced_selection(self):
        self.bind('rollback')
        action = self.docs[self.directory/'native-start-rollback.json']
        action['previous_pid'] = self.native.pid
        with self.assertRaisesRegex(Hold, 'action'):
            self.check(*self.args)
        action['previous_pid'] = 39
        self.docs[Path('/owner/selection.json')]['release_sha256'] = self.intent.successor_release_sha256
        with self.assertRaisesRegex(Hold, 'selection'):
            self.check(*self.args)

    def test_probe_replacement_between_samples_refuses(self):
        self.bind('forward')
        replacement = ControlProcessIdentity(51, '7'*32)
        self.factory.return_value.current = lambda role, values=iter((self.probe,replacement)): (
            self.native, next(values), self.installer)
        with self.assertRaisesRegex(Hold, 'changed'):
            self.check(*self.args)
