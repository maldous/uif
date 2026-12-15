"""Exercise the integrated Native scope and local bounded logger without network I/O."""
import asyncio
from contextlib import contextmanager
import json
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
from uif import stokowski_diagnostics as monitor
from uif.stokowski_roster_readback import record_refresh
from uif.stokowski_cloudflare import launcher
from uif.provider_discovery import MetadataAdapter, NormalProviderDiscovery

class Events(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        monitor._SEEN.clear()
        self.issue = NS(id="01234567-89ab-cdef-abcd-123456789012")
        self.attempt = NS(session_id='1'*64)
        self.operation='2'*64

    def emit(self, outcome='authenticated', reason='response_verified'):
        monitor.record_diagnostic('native','observer',outcome,reason,time.monotonic(),operation=self.operation)

    async def test_async_settlement_binds_original_both_edges(self):
        @contextmanager
        def guard():
            self.emit()
            yield
            self.emit('eof','empty_response')
        class Owner:
            async def _resume_settlement(me, issue, attempt):
                return (issue,attempt)
            def _dispatch(me, issue, attempt_num=None):
                raise AssertionError
        launcher._install_native_retirement_admission(Owner)
        with patch.object(launcher,'shared_retirement_fence',guard), self.assertLogs(monitor._LOG,level='INFO') as capture:
            result=await Owner()._resume_settlement(issue=self.issue,attempt=self.attempt)
            self.assertEqual(result,(self.issue,self.attempt))
            self.emit()
        values=[json.loads(r.getMessage()) for r in capture.records]
        self.assertEqual([r['outcome'] for r in values],['authenticated','eof','authenticated'])
        for event in values[:2]:
            self.assertEqual((event['operation'],event['issue'],event['attempt']),
                             (self.operation,self.issue.id,self.attempt.session_id))
        self.assertFalse({'issue','attempt'} & values[-1].keys())

    async def test_author_then_provider_has_no_inherited_original(self):
        grant=NS(assignment=NS(attempts=('a'*64,)))
        with self.assertLogs(monitor._LOG,level='INFO') as capture:
            with monitor.diagnostic_scope(self.issue,grant,assignment=True):
                monitor.record_diagnostic('author','author_admission','hold','admission_refused',time.monotonic())
                record_refresh('dynamic-review-'+'b'*24,'observed',time.monotonic(),
                                       {'qualified_models':0,'untrusted':'PRIVATE'})
        author,review=[json.loads(r.getMessage()) for r in capture.records]
        self.assertEqual(author['attempt'],'a'*64)
        self.assertEqual(review['reason'],'empty_qualification')
        self.assertFalse({'issue','attempt'} & review.keys())
        self.assertNotIn('PRIVATE',str(capture.output))

    async def test_untrusted_data_never_logged_and_repeats_bounded(self):
        with self.assertLogs(monitor._LOG,level='INFO') as capture:
            with monitor.diagnostic_scope(NS(id='PRIVATE'),NS(session_id='PRIVATE')):
                for i in range(3):
                    monitor.record_diagnostic('native','observer','hold','PRIVATE',time.monotonic())
                    monitor.record_diagnostic('native','observer','hold','local_identity_refused',time.monotonic(),operation='PRIVATE')
                self.emit('hold','PRIVATE')
        self.assertEqual(len(capture.records),1)
        self.assertNotIn('PRIVATE',str(capture.output))
        self.assertEqual(set(json.loads(capture.records[0].getMessage())),
                         {'stage','role','event','outcome','reason','elapsed_ms'})

    async def test_discovery_reports_actual_empty_poll_and_resets(self):
        loop=asyncio.get_running_loop()
        observed=asyncio.Event()
        async def reader():return {'qualified_models':0}
        diagnostic=MetadataAdapter('dynamic-review-'+'a'*24,reader,lambda *_:None)
        discovery=NormalProviderDiscovery((), clock=loop.time, interval=10, timeout=2,diagnostics=(diagnostic,))
        discovery._roster_notice=lambda: observed.set() if discovery._state.get(diagnostic.route_id)=='observed' else None
        with self.assertLogs(monitor._LOG,level='INFO') as capture:
            await asyncio.wait_for(discovery.run(observed.wait),5)
        self.assertEqual(json.loads(capture.records[0].getMessage())['reason'],'empty_qualification')

    async def test_logger_failure_inert(self):
        with patch.object(monitor._LOG,'info',side_effect=OSError('PRIVATE')):
            self.emit()
            record_refresh('dynamic-stock-codex-author-abc','reader-timeout',time.monotonic(),None)
