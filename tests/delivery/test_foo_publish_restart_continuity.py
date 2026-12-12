"""Offline restart ingress joined to retained publication and Core refill.

Reuse the existing protected-seal/install/probe/release fixtures. OS peer and
Control/tracker ports are synthetic; no socket, deployment or tracker effect is
performed. The real restart route, seal, same-attempt checks, publication journal
and (when the pinned Core is supplied) release-driven dispatch are exercised.
"""
import asyncio
from dataclasses import replace
from datetime import datetime, timezone
import os
import socket
import threading
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

import test_stokowski_foo_publish_restart as restart
import test_stokowski_foo_publication_refill as refill
from uif.handoff_store import Hold, wire
from uif.stokowski_foo_restarted_publish_owner import (
    bind_foo_restarted_publish_owner, bind_paused_publish_restore,
)
from uif import stokowski_foo_restarted_publish_transport as transport


def join_authenticated_restore(fixture):
    """Add a cold Native owner on its own loop to the existing install fixture."""
    f, proof, expected = fixture.f, fixture.proof, fixture.expected
    loop = asyncio.new_event_loop()
    ready = threading.Event()

    def run():
        asyncio.set_event_loop(loop)
        ready.set()
        loop.run_forever()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    if not ready.wait(3):
        raise AssertionError('synthetic Native loop failed to start')

    def close():
        loop.call_soon_threadsafe(loop.stop)
        thread.join(3)
        if thread.is_alive():
            raise AssertionError('synthetic Native loop failed to stop')
        loop.close()
    fixture.addCleanup(close)

    issue = NS(id=expected.issue_id, identifier=fixture.binding.issue)
    owner = NS(project_name='UIF', pool=NS(is_paused=Mock(return_value=True)),
        running={}, claimed=set(), _tasks={}, _issue_current_state={},
        _issue_state_runs={}, _pending_gates={},
        cfg=NS(tracker=NS(project_slug='fixture')),
        _ensure_linear_client=lambda:NS(fetch_issue=AsyncMock(return_value=issue)),
        _publication_comments=AsyncMock(return_value=[]),
        _settlement_path=lambda _:proof.workspace)

    async def resolve(original, comments):
        fixture.assertIs(original, issue)
        owner.claimed.add(issue.id)
        owner.running[issue.id] = NS(state_name='publish', status='settling',
                                    settlement_record=fixture.record)
        owner._issue_current_state[issue.id] = 'publish'
        owner._issue_state_runs[issue.id] = expected.run
    owner._resolve_current_state = AsyncMock(side_effect=resolve)
    current = Mock(return_value=None)

    def reopen(o, i, scope, before_restore):
        fixture.assertIs(o, owner)
        fixture.assertIs(i, issue)
        fixture.assertEqual(scope, expected.scope_sha256)
        fixture.assertTrue(before_restore(proof))
        current.return_value = (proof, proof.claim)
    control = Mock(side_effect=reopen)
    composition = NS(ordinary_native_broker=lambda:NS(_owner=lambda _:(owner,loop)),
        remote=NS(identity=object(), read_claim=Mock(return_value=proof.claim),
            verify_claim=Mock(return_value=True),
            clock=lambda:datetime.fromtimestamp(f.now, timezone.utc)),
        _normal_delivery_reader=control)
    restore = bind_paused_publish_restore(composition=composition,
        publication=NS(scope=lambda _:expected.scope_sha256), fence=fixture.fence,
        native_uid=1000, observe_native=lambda:expected.selected)
    args = dict(composition=composition, native_uid=1000,
        installation_sha256=proof.installation_sha256, installer_uid=0,
        observe_native=lambda:expected.selected, observe_installer=lambda:expected.previous)
    restore_ingress = bind_foo_restarted_publish_owner(**args, restore=restore)
    read_ingress = bind_foo_restarted_publish_owner(**args)
    peer = Mock()
    prefix = 'uif.stokowski_foo_restarted_publish_owner.'
    fixture.enterContext(patch(prefix+'current_verified_delivery', current))
    fixture.enterContext(patch(prefix+'read_restarted_publish_settlement',
                               return_value=wire(fixture.record)))
    fixture.enterContext(patch.object(transport, '_peer_equals', peer))
    calls = []

    def invoke(route, schema, locator=expected):
        connection = Mock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        with patch.object(transport, 'os',
                NS(geteuid=lambda:1000, getpid=lambda:expected.selected.pid)):
            route(connection, wire(transport._request(proof.installation_sha256, locator, schema)))
        peer.assert_called_with(connection, 0, expected.previous.pid)
        connection.sendall.assert_called_once_with(wire(transport._response(
            proof.installation_sha256, locator, schema)))

    rehydrate = f.ports.rehydrate
    def restored(intent, active):
        fixture.assertEqual(intent, fixture.intent)
        fixture.assertEqual(active, f.target)
        # A foreign installer cannot reopen Control or Native's cold map.
        peer.side_effect = Hold('synthetic unauthenticated installer')
        with fixture.assertRaisesRegex(Hold, 'unauthenticated'):
            invoke(restore_ingress, transport._RESTORE)
        control.assert_not_called()
        owner._resolve_current_state.assert_not_awaited()
        peer.side_effect = None
        with fixture.assertRaises(Hold):
            invoke(restore_ingress, transport._RESTORE,
                   replace(expected, publish_attempt_id='foreign-attempt'))
        fixture.assertIsNone(current())
        owner._resolve_current_state.assert_not_awaited()
        control.reset_mock()
        invoke(restore_ingress, transport._RESTORE)
        invoke(restore_ingress, transport._RESTORE)
        invoke(read_ingress, transport._SCHEMA)
        owner._resolve_current_state.assert_awaited_once()
        control.assert_called_once()
        fixture.assertEqual(owner._issue_state_runs[issue.id], expected.run)
        fixture.assertIs(current()[1], proof.claim)
        fixture.assertTrue(owner.pool.is_paused('UIF'))
        fixture.assertEqual(owner._tasks, {})
        calls.append(expected.publish_attempt_id)
        return rehydrate(intent, active)
    f.ports = replace(f.ports, rehydrate=restored)
    return calls


class PublishRestartContinuity(unittest.IsolatedAsyncioTestCase):
    async def test_authenticated_restart_reaches_reconciled_publication_release(self):
        fixture = restart.Restart()
        fixture.addCleanup = self.addCleanup
        fixture.setUp()
        restored = join_authenticated_restore(fixture)
        await fixture.test_lost_install_reply_to_independent_probe_and_publication_release()
        self.assertEqual(restored, [fixture.expected.publish_attempt_id])
        self.assertEqual((fixture.f.installs, fixture.f.rollbacks), (1, 0))

    async def test_authenticated_restart_release_drives_core_refill(self):
        if not os.environ.get('UIF_FULL_NATIVE_CORE'):
            self.skipTest('parent must supply pinned UIF_FULL_NATIVE_CORE')
        original = restart.Restart.setUp
        restored = []
        def setup(fixture):
            original(fixture)
            restored.append(join_authenticated_restore(fixture))
        scenario = refill.PublicationRefill()
        scenario.addCleanup = self.addCleanup
        with patch.object(restart.Restart, 'setUp', setup):
            await scenario.test_reconciled_publication_starts_distinct_issue_without_linear_done()
        self.assertEqual(len(restored), 1)
        self.assertEqual(len(restored[0]), 1)


if __name__ == '__main__':
    unittest.main()
