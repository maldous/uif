"""Offline cross-owner joins; synthetic host ports and isolated original stores."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

import test_stokowski_foo_install_execution as execution_fixture
import test_stokowski_foo_install_preparation as preparation_fixture
import test_stokowski_foo_install_site as site_fixture
import test_stokowski_foo_independent_probe_service as service_fixture
import test_stokowski_foo_publish_restart as restart_fixture
from uif.effect_authority import SourcePin
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from uif.stokowski_foo_install_owner_ports import ProtectedInstallOriginals
from uif.stokowski_foo_normal_install_handoff import Intent, OutcomeUnknown
from uif.stokowski_foo_release_owner import FooReleaseOwner
from uif.stokowski_foo_refill import (
    RefillSourceReceipt, bind_foo_refill, bind_publication_release_observer,
)
from uif import stokowski_foo_publication_settlement as settlement


def fixture(case, cls):
    value = cls()
    value.addCleanup = case.addCleanup
    value.setUp()
    return value


class CoordinatedOwnerBindings(TestCase):
    def test_execution_rebind_reconciles_lost_install_reply_and_retained_probe(self):
        from uif.stokowski_foo_install_execution import bind_foo_install_execution
        captured = {}
        def bind(**kwargs):
            captured.update(kwargs)
            return bind_foo_install_execution(**kwargs)
        with patch.object(execution_fixture, 'bind_foo_install_execution', side_effect=bind):
            e = fixture(self, execution_fixture.InstallExecution)
        e.r.lose_activation_response = True
        with self.assertRaises(OutcomeUnknown):
            e.execute(e.locator)
        e.trigger.assert_not_called()
        e.lost_reply = True
        restarted = bind_foo_install_execution(**captured)
        result = restarted(e.locator)
        self.assertEqual(bind_foo_install_execution(**captured)(e.locator), result)
        self.assertEqual(e.r.installs, 1)
        e.trigger.assert_called_once_with(e.locator)
        self.assertTrue(e.w.dest.selection_path.exists())

    def test_real_preparation_is_consumed_by_release_and_restart_never_reapplies(self):
        p = fixture(self, preparation_fixture.PreparationTests)
        root = Path(self.enterContext(TemporaryDirectory()))
        (root/'installer.lock').touch(mode=0o600)
        originals = ProtectedInstallOriginals(root)
        intent = Intent(p.locator, p.prepare())
        calls = Mock(side_effect=TimeoutError('synthetic lost helper reply'))
        p.helper.process.return_value = {
            'MainPID': str(p.prior.process.pid), 'InvocationID': p.prior.process.invocation}

        def owner():
            return FooReleaseOwner(originals=originals, inputs=p.inputs,
                verify_prepared=p.ports['verify_release_inputs'],
                verify_sealed_claim=lambda _: True, observe_active=p.ports['observe_active'])

        # Only host/helper I/O is synthetic. Review/payload/source validation,
        # release reservation and the reconstructed owner's no-replay path are real.
        with patch.object(FooReleaseOwner, '_phases', return_value=dict.fromkeys(
                 ('intent', 'stopped', 'files', 'started', 'terminal'))), \
             patch('uif.stokowski_foo_release_owner.subprocess.run', calls):
            with originals.lock(intent.locator):
                originals.create_intent(intent)
                with self.assertRaises(OutcomeUnknown):
                    owner().release_transaction(intent)
                reserved = originals._read(intent.locator, 'release-'+intent.locator.operation+'.json')
                self.assertIsNotNone(reserved)
                with self.assertRaises(OutcomeUnknown):
                    owner().release_transaction(intent)
                self.assertEqual(originals._read(intent.locator,
                    'release-'+intent.locator.operation+'.json'), reserved)
                p.files[p.pins.checkpoint_path] += b'substituted'
                with self.assertRaises(OutcomeUnknown):
                    owner().release_transaction(intent)
                with self.assertRaisesRegex(Hold, 'foo_preparation_original_pin'):
                    p.ports['verify_release_inputs'](intent, p.inputs)
        calls.assert_called_once()
        self.assertEqual(calls.call_args.args[0][-2:], ['--action', 'apply'])

    def test_same_probe_profile_passes_both_real_site_validators(self):
        s = fixture(self, site_fixture.InstallSite)
        p = fixture(self, service_fixture.ProbeOwnerServiceTests)
        # Use the complete service profile, rather than the install unit test's
        # abbreviated peer record, for the installer/probe contract join.
        p.profile.update({k: s.probe[k] for k in (
            'destination', 'input_root', 'install_root', 'publisher_enrollment_sha256',
            'install_enrollment_sha256', 'probe_enrollment_sha256', 'receipt_root',
            'peer_unit', 'peer_uid', 'owner_unit', 'journal_root', 'health_root')})
        p.profile['callback_enrollment_sha256'] = p.callbacks.enrollment_sha256
        trigger = dict(schema='uif.foo-probe-trigger-enrollment/1',
            installer_unit=s.row['installer_unit'], installer_uid=0,
            owner_unit=p.profile['owner_unit'], socket=p.profile['socket'],
            probe_enrollment_sha256=p.profile['probe_enrollment_sha256'])
        p.profile.update(trigger_enrollment_path='/trigger', trigger_enrollment_sha256=digest(trigger))
        s.records[Path('/trigger')] = trigger
        s.records[Path('/probe-profile')] = p.profile
        s.row['probe_profile_sha256'] = digest(p.profile)
        self.enterContext(patch('uif.stokowski_foo_independent_probe_service.bind_control_systemd_identity',
            side_effect=lambda unit: p.owner if unit == 'probe.service' else p.peer))
        p.reader.side_effect = lambda path: p.profile if path == Path('/fixture/profile.json') else s.records[path]
        # Restore the actual enrollment validator replaced by the small site fixture.
        from uif.stokowski_foo_independent_probe_service import _trigger_enrollment, bind_foo_probe_service
        with patch('uif.stokowski_foo_install_site._trigger_enrollment', _trigger_enrollment):
            self.assertIsNone(s.bind(check_only=True))
            self.assertIsNone(bind_foo_probe_service(**p.args(), check_only=True))
            p.profile['install_enrollment_sha256'] = 'e'*64
            s.row['probe_profile_sha256'] = digest(p.profile)
            with self.assertRaisesRegex(Hold, 'foo_install_site_probe_agreement'):
                s.bind(check_only=True)


class CoordinatedPublication(IsolatedAsyncioTestCase):
    async def test_lost_install_probe_and_release_replies_reach_refill_once(self):
        r = fixture(self, restart_fixture.Restart)
        captured = {}
        real = settlement.install_foo_publication_settlement

        def bind(*args, **kwargs):
            captured.update(kwargs)
            return real(*args, **kwargs)

        with patch.object(settlement, 'install_foo_publication_settlement', side_effect=bind):
            await asyncio.wait_for(r.test_lost_install_reply_to_independent_probe_and_publication_release(), 20)
        pin = captured['notify_release'].await_args.args[2]
        journal, remote = captured['journal'], captured['composition'].remote
        capture, proof = journal.read_original(pin)
        repo = proof.assignment.source.repository
        source = SourcePin(repo, 'develop', '8'*40, '8'*40, '7'*40)
        retained = {}
        selected = None
        refreshes, wakes = [], []

        async def refresh(witness):
            nonlocal selected
            self.assertEqual(witness.verified_merge, capture['deployment']['source_commit'])
            refreshes.append(witness.operation)
            retained[witness.operation] = RefillSourceReceipt(witness.operation, source, witness.release_sha256)
            selected = CurrentOrdinarySource(source, source.base, r.f.path/'synthetic.bundle', '4'*64)

        paused = True
        receive = bind_foo_refill(project='UIF', repository=repo,
            observe_released=bind_publication_release_observer(remote=remote, repository=repo,
                read_retained=AsyncMock(side_effect=journal.read_original)),
            observe_refresh=AsyncMock(side_effect=retained.get), refresh_source=refresh,
            select_standing_source=AsyncMock(side_effect=lambda _: selected),
            can_refill=lambda: not paused, request_refill=lambda: wakes.append(pin) or True)
        self.assertFalse(await receive(pin))
        self.assertFalse(refreshes)
        paused = False
        self.assertEqual(await asyncio.gather(receive(pin), receive(pin)), [True, False])
        self.assertEqual((len(refreshes), wakes), (1, [pin]))
        remote.release.assert_called_once()
        self.assertTrue(journal.completed('UIF', proof.candidate.binding.issue_id,
                                         proof.candidate.binding.scope_sha256))
