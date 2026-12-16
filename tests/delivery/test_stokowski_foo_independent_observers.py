from dataclasses import asdict
from hashlib import sha256
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest, decode, wire
from uif.stokowski_foo_independent_observers import (
    _read_accounting_reply, bind_foo_installed_source_observer, bind_foo_accounted_read_trace,
)
from uif.stokowski_foo_independent_probe_service import bind_foo_probe_observation_callbacks
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_production_readbacks import FooSelectedDestination

M = 'uif.stokowski_foo_independent_observers.'


class ProductionObservers(unittest.TestCase):
    def setUp(self):
        self.destination = FooSelectedDestination('fixture/repo', 'native.service',
            Path('/fixture/selector'), Path('/fixture/receipts'), Path('/fixture/entry'))
        self.selected = ControlProcessIdentity(101, 'a'*32)
        self.owner = ControlProcessIdentity(102, 'b'*32)
        self.live = Mock(return_value=(self.selected, 'c'*64, 'd'*64))
        self.enterContext(patch(M+'bind_foo_live_destination_observer', return_value=self.live))

    def source_fixture(self):
        formation = dict(repository='fixture/repo', source_commit='e'*40,
                         release_sha256='f'*64, installation_sha256='1'*64)
        original = dict(schema='uif.foo-enrolled-install-original/1', enrollment_sha256='2'*64,
            operation='3'*32, continuation_sha256='4'*64, formation=formation,
            previous=asdict(ControlProcessIdentity(100, '5'*32)), selected=asdict(self.selected),
            previous_selection_sha256=None, argv_sha256='c'*64, entry_sha256='d'*64)
        row = dict(schema='uif.foo-independent-installed-source/1', **formation,
            selected=asdict(self.selected), argv_sha256='c'*64, entry_sha256='d'*64,
            install_original_path='/fixture/install/install-'+'3'*32+'.json',
            install_original_sha256=digest(original), install_enrollment_sha256='2'*64)
        selector = dict(schema='uif.foo-active-install-selection/1', unit='native.service',
            **formation, invocation_id=self.selected.invocation, argv_sha256='c'*64, entry_sha256='d'*64)
        row.update(selector_path='/fixture/active', selector_sha256=digest(selector))
        files = {Path('/fixture/source'): row, Path('/fixture/active'): selector,
                 Path(row['install_original_path']): original}
        reader = self.enterContext(patch(M+'protected_record', side_effect=files.__getitem__))
        observe = bind_foo_installed_source_observer(destination=self.destination,
            source_path=Path('/fixture/source'), source_sha256=digest(row))
        return row, original, selector, reader, observe

    def test_source_checks_protected_selector_original_and_live_bytes(self):
        _, _, _, reader, observe = self.source_fixture()
        result = observe(self.destination)
        self.assertEqual(result.source_commit, 'e'*40)
        self.assertEqual(result.selected, self.selected)
        self.assertEqual(reader.call_count, 6)
        self.assertEqual(self.live.call_count, 2)

    def test_source_drift_and_wrong_original_rejected(self):
        row, original, selector, _, observe = self.source_fixture()
        for key, value in [('source_commit', '9'*40), ('entry_sha256', '8'*64),
                           ('invocation_id', '7'*32)]:
            saved = selector[key]
            selector[key] = value
            with self.assertRaises(Hold):
                observe(self.destination)
            selector[key] = saved
        original['selected'] = asdict(self.owner)
        with self.assertRaisesRegex(Hold, 'install_original'):
            observe(self.destination)
        original['selected'] = asdict(self.selected)
        row['source_commit'] = '9'*40
        with self.assertRaisesRegex(Hold, 'attestation'):
            observe(self.destination)

    def accounting_fixture(self, mutate=None, include_coverage=False):
        enrollment = dict(schema='uif.foo-effect-accounting-enrollment/1', unit='accounting.service',
            uid=103, socket='/fixture/accounting', destination_unit=self.destination.unit,
            coverage=['model-admission', 'external-effect-attempt'])
        self.enterContext(patch(M+'protected_record', return_value=enrollment))
        self.enterContext(patch(M+'bind_control_systemd_identity', return_value=Mock(return_value=self.owner)))
        self.clock = 100
        def clock():
            self.clock += 10
            return self.clock
        self.enterContext(patch(M+'monotonic_ns', side_effect=clock))
        connection = Mock()
        self.connection = connection
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        self.enterContext(patch(M+'socket.socket', return_value=connection))
        self.peer = self.enterContext(patch(M+'_peer_equals'))
        self.requests = []
        def reply(*args, **kwargs):
            request = decode(connection.sendall.call_args.args[0])
            self.requests.append(request)
            after = request['phase'] == 'after'
            value = dict(schema=request['schema'], request_sha256=digest(request), owner=asdict(self.owner),
                selected=asdict(self.selected), probe=asdict(ControlProcessIdentity(request['probe_pid'], 'c'*32)),
                probe_pid=request['probe_pid'], coverage=enrollment['coverage'], epoch='6'*64,
                sequence=2 if after else 1, coverage_start_ns=1, covered_through_ns=request['through_ns'],
                native_startup_sha256='a'*64, probe_startup_sha256='b'*64,
                lost_events=0, model_calls=17, live_effects=23, pending_model_calls=0, pending_live_effects=0)
            if mutate:
                mutate(value, after)
            return wire(value)
        self.enterContext(patch(M+'_read_accounting_reply', side_effect=reply))
        trace = bind_foo_accounted_read_trace(enrollment_path=Path('/fixture/accounting.json'),
            enrollment_sha256=digest(enrollment), destination=self.destination,
            include_coverage=include_coverage)
        return trace

    def test_accounting_brackets_actual_reads_and_measures_nonzero_baseline(self):
        trace = self.accounting_fixture()
        def sample():
            self.assertEqual([r['phase'] for r in self.requests], ['before'])
            return self.selected, '7'*64
        result = trace(sample, '8'*64, '9'*64)
        self.assertEqual((result.model_calls, result.live_effects), (0, False))
        self.assertEqual([r['phase'] for r in self.requests], ['before', 'after'])
        self.assertEqual(self.requests[0]['nonce'], self.requests[1]['nonce'])
        self.assertEqual(self.peer.call_args.args[1:], (103, self.owner.pid))

    def test_accounting_trace_records_only_canonical_request_correlations(self):
        trace = self.accounting_fixture()
        with patch(M+'held_read_diagnostic') as observed:
            trace(lambda: (self.selected, '7'*64), '8'*64, '9'*64)
        calls = [call for call in observed.call_args_list if call.args[:3] ==
                 ('probe', 'authenticated', 'response_verified')]
        self.assertEqual(len(calls), 2)
        self.assertEqual([call.kwargs['operation'] for call in calls],
                         [sha256(wire(request)).hexdigest() for request in self.requests])
        self.assertTrue(all('parent' not in call.kwargs for call in calls))

    def test_accounting_trace_classifies_lost_reply_without_resending(self):
        trace = self.accounting_fixture()
        self.connection.recv.return_value = b''
        with patch(M+'held_read_diagnostic') as observed, \
             patch(M+'_read_accounting_reply', side_effect=_read_accounting_reply):
            with self.assertRaisesRegex(Hold, 'snapshot_unavailable'):
                trace(lambda: (self.selected, '7'*64), '8'*64, '9'*64)
        observed.assert_called_once()
        self.assertEqual(observed.call_args.args[:3], ('probe', 'eof', 'evidence_missing'))
        self.assertEqual(self.requests, [])

    def test_accounting_trace_retains_allowlisted_owner_refusal_only(self):
        trace = self.accounting_fixture()
        self.peer.side_effect = Hold('foo_accounting_owner_changed')
        with patch(M+'held_read_diagnostic') as observed:
            with self.assertRaisesRegex(Hold, 'owner_changed'):
                trace(lambda: (self.selected, '7'*64), '8'*64, '9'*64)
        self.assertEqual(observed.call_args.args[:3],
                         ('probe', 'hold', 'foo_accounting_owner_changed'))

    def test_coverage_baseline_commits_paired_startup_digests(self):
        trace = self.accounting_fixture(include_coverage=True)
        _, epoch, baseline, calls, effects = trace(lambda: (self.selected, '7'*64), '8'*64, '9'*64)
        self.assertEqual((calls, effects), (17, 23))
        self.assertEqual(baseline, digest(dict(owner=asdict(self.owner), selected=asdict(self.selected),
            probe_pid=os.getpid(), epoch=epoch, coverage_start_ns=1,
            probe=asdict(ControlProcessIdentity(os.getpid(), 'c'*32)),
            native_startup_sha256='a'*64, probe_startup_sha256='b'*64,
            model_calls=17, live_effects=23)))

    def test_accounting_rejects_effects_resets_gaps_and_incomplete_coverage(self):
        for change in (dict(probe_pid=-1), dict(model_calls=18), dict(live_effects=24), dict(model_calls=16),
                       dict(epoch='0'*64), dict(sequence=1), dict(coverage_start_ns=2),
                       dict(native_startup_sha256='b'*64),
                       dict(covered_through_ns=0), dict(lost_events=1), dict(pending_model_calls=1),
                       dict(pending_live_effects=1), dict(model_calls=False), dict(coverage=[])):
            with self.subTest(change=change):
                trace = self.accounting_fixture(lambda v, after: v.update(change) if after else None)
                with self.assertRaises(Hold):
                    trace(lambda: (self.selected, '7'*64), '8'*64, '9'*64)

    def test_missing_accounting_peer_or_snapshot_never_becomes_zero(self):
        trace = self.accounting_fixture()
        self.peer.side_effect = Hold('wrong_peer')
        sample = Mock()
        with self.assertRaises(Hold):
            trace(sample, '8'*64, '9'*64)
        sample.assert_not_called()

    def test_launcher_factory_wires_concrete_observers(self):
        row = dict(schema='uif.foo-probe-observation-enrollment/1', source_path='/fixture/source',
            source_sha256='1'*64, accounting_path='/fixture/account', accounting_sha256='2'*64)
        service = 'uif.stokowski_foo_independent_probe_service.'
        with patch(service+'protected_record', return_value=row), \
             patch(M+'bind_foo_installed_source_observer') as source, \
             patch(M+'bind_foo_accounted_read_trace') as accounting:
            callbacks = bind_foo_probe_observation_callbacks(enrollment_path=Path('/fixture/enrollment'),
                enrollment_sha256=digest(row), destination=self.destination, expected_status=object(),
                observe_status=Mock(), observe_listener=Mock(), observe_canonical=Mock(), observe_current_claim=Mock())
            self.assertIs(callbacks.observe_installed_source, source.return_value)
            self.assertIs(callbacks.observe_effect_trace, accounting.return_value)
            self.assertEqual(callbacks.enrollment_sha256, digest(row))

    def test_accounting_witness_runs_existing_health_composition(self):
        from test_stokowski_foo_independent_health import IndependentHealth
        health = IndependentHealth()
        health.addCleanup = self.addCleanup
        health.setUp()
        self.destination, self.selected = health.case.dest, health.case.selected
        self.live.return_value = health.case.live.return_value
        health.args['observe_effect_trace'] = self.accounting_fixture()
        result = health.sample()
        self.assertEqual((result.selected, result.model_calls, result.live_effects),
                         (self.selected, 0, False))
        self.assertEqual((health.status.call_count, health.listener.call_count), (2, 2))
