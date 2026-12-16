"""Regression evidence for the one-way post-handback UIF resume boundary."""
import socket
from threading import Thread
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from uif.handoff_store import Hold
from uif.stokowski_cloudflare import launcher
from uif import stokowski_foo_isolation_resume_owner as resume
from uif import stokowski_foo_writer_barrier as writers

from tests.delivery import test_stokowski_foo_isolation_resume_owner as _resume_owner_tests
from tests.delivery import test_stokowski_foo_writer_barrier as _writer_barrier_tests


class PostHandbackResumeTests(IsolatedAsyncioTestCase):
    async def test_admitted_successor_cannot_turn_a_repaused_owner_into_a_second_resume(self):
        # Reuse the established real Native-owner fixture rather than a new
        # substitute manager or successor port. It has all six projects paused
        # and its receiver is bind_native_isolation_resume_owner().
        fixture = _resume_owner_tests.NativeResumeOwnerTests('runTest')
        await fixture.asyncSetUp()
        self.addCleanup(fixture.doCleanups)

        manager_type, original_resume = type(fixture.manager), type(fixture.manager).resume
        manager_type.resume = launcher._guard_native_resume(original_resume)
        self.addCleanup(setattr, manager_type, 'resume', original_resume)
        fixture.receiver = fixture.bind()

        # Complete the real, single-use owner action first. This is no longer
        # the cold-start successor-missing case.
        await fixture.invoke('resume')
        self.assertEqual(fixture.resume_calls, ['UIF'])
        self.assertEqual(tuple(sorted(fixture.paused)), tuple(p for p in fixture.projects if p != 'UIF'))

        # Materialize and reopen the existing successor record through the
        # real WriterBarrier API, with the exact active identity/selection.
        # A later normal manager action cannot substitute this for the consumed
        # Native resume original.
        barrier = _writer_barrier_tests.owner_directory(self, fixture.root / 'writer', fixture.intent)
        manifest = '0' * 64
        barrier.seal(fixture.intent, manifest, lambda: True)
        admitted = writers.SuccessorSendReadback(
            fixture.intent.operation_sha256, fixture.profile['selection_sha256'],
            fixture.intent.successor_release_sha256, fixture.native,
            tuple(project for project in fixture.projects if project != 'UIF'), fixture.row.reservations)
        barrier.activate_successor(fixture.intent, manifest, fixture.profile['selection_sha256'],
                                   expected_projects=fixture.projects,
                                   read_successor=lambda: admitted, verify_exclusion=lambda: True)
        successor = barrier.bind_successor(fixture.intent, manifest, expected_projects=fixture.projects,
                                           read_successor=lambda: admitted, verify_exclusion=lambda: True)
        self.assertEqual(successor.record['operation_sha256'], admitted.operation_sha256)
        self.assertEqual(successor.record['selection_sha256'], admitted.selection_sha256)
        self.assertEqual(successor.record['identity'], resume.asdict(admitted.identity))

        # Re-pausing UIF after successor admission makes the real read-only
        # Native pause ingress refuse. Run the receiver off the event loop, as
        # the installed Control reader does, so read_pauses is the actual
        # synchronous owner boundary rather than a replacement stub.
        fixture.paused.add('UIF')
        request = dict(schema=resume.SCHEMA, action='pauses', operation_sha256=fixture.intent.operation_sha256,
                       manifest_sha256='0'*64, entry_sha256=resume.digest(fixture.entry), entry=fixture.entry,
                       challenge='6'*64, event_protocol=True)

        def current():
            client, server = socket.socketpair()
            errors = []
            worker = Thread(target=lambda: _receive(server, errors))
            worker.start()
            try:
                self.assertEqual(client.recv(4096), b'')
            finally:
                client.close()
                worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertEqual(len(errors), 1)
            raise errors[0]

        def _receive(server, errors):
            try:
                fixture.receiver(server, resume.wire(request), request)
            except Exception as error:
                errors.append(error)

        deferred = writers.DeferredSuccessor(
            barrier, fixture.intent, manifest, fixture.profile['selection_sha256'], fixture.projects,
            lambda: (current, lambda: True))
        with patch.object(writers, '_active', None), \
             patch.object(writers, '_pending_successor', None), \
             patch.object(writers, '_active_successor', None):
            writers.enroll_writer(barrier, deferred=deferred)
            with self.assertRaisesRegex(Hold, 'foo_isolation_pause_changed'):
                fixture.manager.resume('UIF')
        self.assertEqual(fixture.resume_calls, ['UIF'])
        self.assertEqual(tuple(sorted(fixture.paused)), fixture.projects)

        # The original was consumed by the first owner transition; even an
        # admitted successor and a new pause state cannot replay it.
        fixture.receiver = fixture.bind()
        with self.assertRaisesRegex(Hold, 'replay'):
            await fixture.invoke('resume')
        self.assertEqual(fixture.resume_calls, ['UIF'])
        self.assertEqual(tuple(sorted(fixture.paused)), fixture.projects)
