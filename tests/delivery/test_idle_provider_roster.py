"""Diagnostic lifecycle only; no provider transport or native allocator is installed."""
from pathlib import Path
import os
import select
import subprocess
import sys
import time
import unittest

from uif.stokowski_cloudflare import launcher


class IdleProviderRosterTests(unittest.TestCase):
    def test_default_roster_is_explicitly_unmounted_and_has_no_sender(self):
        discovery = launcher.no_route_provider_discovery()
        self.assertFalse(discovery.active)
        self.assertEqual(discovery.adapters, ())
        self.assertIsNone(discovery.diagnostics[0].read)
        row = next(row for row in discovery.roster()['metadata_candidates']
                   if row['route_id'] == 'codex-app-server')
        self.assertEqual((row['route_id'],row['reader_status'],row['metadata_state']),
                         ('codex-app-server','reader-unmounted','unavailable'))
        self.assertEqual(row['dispatch_hold'],'same-session-entitlement-and-fenced-sender-required')

    def test_no_route_supervisor_refuses_sender_adapters_before_start(self):
        discovery = launcher.no_route_provider_discovery()
        discovery.adapters = (object(),)
        with self.assertRaisesRegex(ValueError,'diagnostic-only'):
            launcher.serve_commissioned_no_route_idle(lambda: True,provider_discovery=discovery)

    def test_real_idle_process_refreshes_and_backs_off_metadata_then_stops_its_lifecycle(self):
        source = '''
import asyncio
import time
from uif.provider_discovery import MetadataAdapter, NormalProviderDiscovery, ProviderReadCooldown
from uif.handoff_store import Hold
from uif.stokowski_cloudflare import launcher
launcher._COMMISSIONED_IDLE_POLL_SECONDS = .005
calls = 0
async def read():
    global calls
    calls += 1
    print('READ:' + str(calls) + ':' + str(time.monotonic()),flush=True)
    if calls == 1:
        raise ProviderReadCooldown(1)
    if calls == 2:
        return 'fresh synthetic metadata'
    raise Hold('synthetic_metadata_unavailable')
observer = NormalProviderDiscovery((),clock=time.time,interval=.02,timeout=.01,
    diagnostics=(MetadataAdapter('existing-owner-metadata',read,
        lambda evidence,**_: {'metadata_state':'current' if evidence else 'unavailable',
                             'dispatch_hold':'sender-unqualified'}),))
launcher.serve_commissioned_no_route_idle(lambda: True,provider_discovery=observer)
print('AFTER:' + str(observer.active) + ':' + str(observer.observed('existing-owner-metadata')),flush=True)
'''
        env = os.environ | {'PYTHONPATH':str(Path(__file__).resolve().parents[2] / 'src')}
        with subprocess.Popen([sys.executable,'-B','-c',source],env=env,text=True,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE) as process:
            try:
                deadline = time.monotonic()+5
                # Read bytes through the raw descriptor: TextIO.readline may
                # buffer later lines that are invisible to select().
                data = b''
                while time.monotonic() < deadline and b'READ:3:' not in data:
                    if select.select([process.stdout],[],[],.1)[0]:
                        data += os.read(process.stdout.fileno(),4096)
                    self.assertIsNone(process.poll(),data.decode())
                self.assertIn(b'READ:3:',data)
                # Let the same existing authority supervisor publish the latest
                # reader label before its ordinary signal-driven shutdown.
                time.sleep(.03)
                process.terminate()
                output,error = process.communicate(timeout=3)
                text = data.decode()+output
                self.assertEqual(process.returncode,0,error)
                self.assertIn('reader-throttled',text)
                self.assertIn('observed',text)
                self.assertIn('reader-unavailable',text)
                self.assertIn('admissions and effects closed',text)
                self.assertIn('AFTER:False:None',text)
                reads = [float(line.split(':')[2]) for line in text.splitlines() if line.startswith('READ:')]
                self.assertGreaterEqual(reads[1]-reads[0],.9)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=3)
