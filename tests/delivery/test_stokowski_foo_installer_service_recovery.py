"""Offline queue/site joins with real synthetic install and probe originals."""
import asyncio
from contextlib import nullcontext
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import test_stokowski_foo_install_execution as execution_fixtures
import test_stokowski_foo_install_site as site_fixtures
from uif import stokowski_foo_install_notice as notice
from uif import stokowski_foo_install_site as site_module
from uif.handoff_store import Hold, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_independent_probe_owner import ProbeOriginalLocator
from uif.stokowski_foo_install_site import InstallSiteBindings


class InstallerServiceRecovery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.execution = execution_fixtures.InstallExecution()
        self.execution.addCleanup = self.addCleanup
        self.execution.setUp()
        self.profile = site_fixtures.InstallSite()
        self.profile.addCleanup = self.addCleanup
        self.profile.setUp()
        self.proof = self.execution.r.proof
        self.locator = self.execution.locator
        principal = ControlProcessIdentity(os.getpid(), '1'*32)
        processes = {'installer.service': principal,
            'native.service': ControlProcessIdentity(os.getpid()+1, '2'*32),
            'probe.service': ControlProcessIdentity(os.getpid()+2, '3'*32)}
        self.enterContext(patch.object(site_module, 'bind_control_systemd_identity',
            side_effect=lambda unit: lambda: processes[unit]))
        self.enterContext(patch.object(site_module.os, 'getresuid', return_value=(0, 0, 0)))
        self.enterContext(patch.object(site_module.os, 'fstat',
            return_value=SimpleNamespace(st_dev=1, st_ino=2)))
        self.enterContext(patch.object(site_module, 'continuation_fingerprint',
            return_value=self.locator.continuation_sha256))
        self.enterContext(patch.object(site_module, 'bind_protected_probe_original_reader',
            return_value=lambda _: self.proof))
        self.preparation_present = False
        self.preparation_checks = 0
        self.pins = SimpleNamespace(enrollment_path=Path('/enrollment'),
            enrollment_sha256=self.profile.row['install_enrollment_sha256'])
        def prepared(**_):
            self.preparation_checks += 1
            if not self.preparation_present:
                raise FileNotFoundError('synthetic preparation not delivered')
            return 'synthetic-inputs', self.pins
        self.attestation = SimpleNamespace(ready=AsyncMock(return_value=True),
            current=Mock(), canonical=Mock(), claim=Mock(return_value=self.proof.claim))
        deps = InstallSiteBindings(Mock(return_value=self.attestation), prepared, Mock(return_value=Mock()))
        self.enterContext(patch.object(site_module, 'bind_foo_install_preparation', return_value={}))
        self.enterContext(patch.object(site_module, 'bind_dynamic_publish_installer', return_value=Mock()))
        self.enterContext(patch.object(site_module, 'bind_foo_install_execution',
            return_value=self.execution.execute))
        self.site = self.profile.bind(bindings=deps)
        self.enterContext(patch.object(notice, 'bind_control_systemd_identity', return_value=lambda: principal))
        self.enterContext(patch('uif.stokowski_foo_process_listener.owner_listener',
            return_value=nullcontext(None)))
        self.enterContext(patch.object(notice, '_handoff_directory', return_value=nullcontext(43)))
        self.enterContext(patch.object(notice, 'bind_install_original_reader', return_value=Mock()))
        self.enterContext(patch.object(notice, 'bind_install_notice_receiver', return_value=AsyncMock()))
        self.enterContext(patch.object(notice.time, 'time', return_value=self.proof.claim.lease.expires_at-20))
        async def inline(fn, *args, **kwargs):
            return fn(*args, **kwargs)
        self.enterContext(patch.object(notice.asyncio, 'to_thread', inline))

    async def run_queue(self, *, duplicate=False):
        stale = ProbeOriginalLocator('0'*32, '0'*64)
        later = ProbeOriginalLocator('f'*32, self.locator.continuation_sha256)
        locators = [stale, self.locator, later]
        names = ['publish-'+l.operation+'.json' for l in locators]
        records = {name: wire({'continuation_sha256': l.continuation_sha256})
                   for name, l in zip(names, locators)}
        stop, finished = asyncio.Event(), asyncio.Event()
        calls = []
        def source(locator):
            if locator == stale:
                raise Hold('synthetic stale owner')
            return self.proof
        def execute(locator):
            calls.append(locator)
            if locator == later:
                finished.set()
                return
            return self.site.execute(locator)
        async def serve(**kwargs):
            # Release preparation only after the actual queue has observed absence.
            while not self.preparation_checks:
                await asyncio.sleep(0)
            self.preparation_present = True
            await finished.wait()
            if duplicate:
                raw = notice._request(notice.FooInstallNotice(self.locator,
                    notice.OrdinaryAdmissionCandidate('UIF', self.proof.candidate.binding.issue_id,
                        self.proof.candidate.binding.scope_sha256)))
                await kwargs['receive'](None, raw)
                await kwargs['receive'](None, raw)
                await asyncio.sleep(0)
            stop.set()
        with patch.object(notice.os, 'listdir', return_value=names), \
             patch.object(notice, '_retained_handoff_bytes', side_effect=lambda fd, name, limit: records[name]), \
             patch('uif.stokowski_foo_independent_probe_owner.bind_protected_probe_original_reader',
                   return_value=source), patch.object(notice, 'serve_install_notices', serve):
            with self.assertLogs(notice.__name__, level='ERROR'):
                await asyncio.wait_for(notice.run_install_notice_owner(config=self.profile.config,
                    native_unit='native.service', installer_unit='installer.service',
                    endpoint=notice.OwnerEndpoint(Path('/installer/socket'), 0), native_gid=1001,
                    input_root=Path('/synthetic/inbox'), publisher_enrollment_sha256='7'*64,
                    stop=stop, execute=execute, ready=self.site.ready), timeout=3)
        self.assertEqual(calls, [self.locator, later])
        self.assertEqual(records, {name: wire({'continuation_sha256': l.continuation_sha256})
                                  for name, l in zip(names, locators)})

    async def test_delayed_preparation_lost_install_reply_restart_and_distinct_work(self):
        self.execution.r.lose_activation_response = True
        await self.run_queue()
        self.assertGreaterEqual(self.preparation_checks, 2)
        self.assertEqual(self.execution.r.installs, 1)
        self.execution.trigger.assert_not_called()
        # A fresh service observes the same retained activation, never reactivates.
        await self.run_queue(duplicate=True)
        self.assertEqual(self.execution.r.installs, 1)
        self.execution.trigger.assert_called_once()

    async def test_lost_probe_reply_and_duplicate_notice_do_not_repeat_probe(self):
        self.execution.lost_reply = True
        await self.run_queue(duplicate=True)
        await self.run_queue(duplicate=True)
        self.assertEqual(self.execution.r.installs, 1)
        self.execution.trigger.assert_called_once()

    async def test_restart_without_affirmative_activation_original_never_reinstalls(self):
        self.execution.r.lose_activation_response = True
        await self.run_queue()
        # Simulate a crash with no matching active successor on recovery.
        self.execution.r.active = self.execution.r.prior
        await self.run_queue()
        self.assertEqual(self.execution.r.installs, 1)
        self.execution.trigger.assert_not_called()

    async def test_preparation_pin_mismatch_refuses_readiness(self):
        self.preparation_present = True
        self.pins.enrollment_sha256 = '0'*64
        with self.assertRaisesRegex(Hold, 'preparation_enrollment'):
            await self.site.ready(self.locator, self.proof)
        self.assertEqual(self.execution.r.installs, 0)
