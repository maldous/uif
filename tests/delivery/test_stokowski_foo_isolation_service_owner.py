from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif import stokowski_foo_isolation_service_owner as service_owner
from uif.stokowski_foo_isolation_service_owner import (
    ServiceController, ServiceState, TransientHelper, _read_unit,
    _verified_transient_helper, TransientHelperGone, bind_foo_isolation_service_owner,
)


class IsolationServiceOwnerTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.root.chmod(0o700)
        self.intent = HeldOverlayIntent('1'*64, '2'*64, '3'*64, 'old', '4'*64, '5'*64, '6'*64)
        self.roles = ('accounting', 'control', 'custody', 'feed', 'installer', 'probe', 'publisher', 'source')
        self.native_unit = 'stokowski-foo.service'
        self.state = {}
        roster = {}
        for index, role in enumerate(self.roles):
            unit, socket = role + '.service', role + '.socket'
            part_of = (self.native_unit,) if role in ('accounting','feed','probe') else ()
            roster[role] = dict(unit=unit, invocation=(hex(index)[2:]*32)[:32],
                                control_group='/system.slice/' + unit, socket_units=[socket])
            self.state[unit] = ServiceState(unit, roster[role]['invocation'], 'active', 'running', index+10,
                                            roster[role]['control_group'], (index+10,), '', part_of)
            self.state[socket] = ServiceState(socket, (hex(index+8)[2:]*32)[:32], 'active', 'running', 0,
                                               '/system.slice/'+socket, (), '', ())
        feed = self.state['feed.service']
        self.state['feed.service'] = ServiceState(feed.unit, feed.invocation, 'failed', 'failed', 0,
                                                   '', (), '', feed.part_of)
        self.profile = dict(schema='uif.foo-isolation-service-group/1', installation_sha256='1'*64,
            operation_sha256='4'*64, intent_sha256=digest(asdict(self.intent)), manifest_sha256='6'*64,
            native_unit=self.native_unit, roles=roster,
            start_order=['accounting','feed','control','custody','installer','publisher','source','probe'])
        self.enrollment = self.root/'enrollment.json'; self.enrollment.write_bytes(wire(self.profile)); self.enrollment.chmod(0o600)
        self.calls, self.stop_fail = [], None
        self.start_fail_before = self.start_fail_after = None
        self.started = 0
        self.transient_helpers = set()
        self.helper_waits = []
        self.enterContext(patch('uif.stokowski_foo_isolation_service_owner.protected_record',
                                side_effect=lambda path: __import__('json').loads(Path(path).read_bytes())))
        self.enterContext(patch('uif.stokowski_foo_isolation_service_owner.os.getresuid', return_value=(0,0,0)))
        self.enterContext(patch('uif.stokowski_foo_isolation_service_owner._processes',
                                side_effect=lambda group: next(state.processes for state in self.state.values()
                                                              if state.group == group)))
        self.owner = self.bind()

    def read(self, unit): return self.state[unit]
    def stop(self, unit):
        self.calls.append(('stop',unit)); current=self.state[unit]
        self.state[unit] = ServiceState(unit,current.invocation,'inactive','dead',0,'',(),'',current.part_of)
        if self.stop_fail == unit: raise TimeoutError
    def reload(self): self.calls.append(('reload',))
    def start(self, unit):
        self.calls.append(('start',unit))
        if self.start_fail_before == unit:
            raise RuntimeError('failed before manager effect')
        current=self.state[unit]
        self.started += 1
        invocation = f'{256 + self.started:032x}'
        pid = 1000 + self.started if unit.endswith('.service') else 0
        group = current.group or '/system.slice/' + unit
        self.state[unit] = ServiceState(unit,invocation,'active',
            'running',pid,group,(pid,) if pid else (), '', current.part_of)
        if self.start_fail_after == unit:
            raise TimeoutError
    def verify_transient_helper(self, current, previous, pid):
        return (pid in self.transient_helpers and pid not in previous.processes
                and current.invocation == previous.invocation
                and current.pid == previous.pid and current.group == previous.group
                and TransientHelper(pid, -1))
    def wait_for_exit(self, helper):
        self.helper_waits.append(helper.pid)
        pid = helper.pid
        for unit, current in tuple(self.state.items()):
            if pid in current.processes:
                self.state[unit] = ServiceState(
                    current.unit, current.invocation, current.active, current.sub,
                    current.pid, current.group,
                    tuple(value for value in current.processes if value != pid),
                    current.job, current.part_of,
                )
                return True
        return False
    def bind(self, direction='forward'):
        return bind_foo_isolation_service_owner(enrollment_path=self.enrollment, enrollment_sha256=digest(self.profile),
            intent=self.intent, manifest_sha256='6'*64, operation_directory=self.root, direction=direction,
            verify_installer_exclusion=lambda:True, verify_persistent_exclusion=lambda *a:True,
            verify_files=lambda:True, verify_reloaded=lambda:True, read_switch_intent=lambda:{'switch':'approved'},
            read_prior_stop=lambda:{'stop':'approved'}, controller=ServiceController(
                self.read, self.stop, self.reload, self.start,
                self.verify_transient_helper, self.wait_for_exit,
            ))

    def test_stop_start_is_ordered_and_reconciles_without_resend(self):
        self.assertTrue(self.owner.stop()['stopped'])
        expected_stop = [('stop', unit) for role in reversed(self.profile['start_order'])
                         for unit in (*self.profile['roles'][role]['socket_units'],
                                      self.profile['roles'][role]['unit'])]
        self.assertEqual(self.calls, expected_stop)
        self.assertTrue(all(not row.group for row in self.state.values()))
        self.assertTrue(self.owner.reconcile_stop()['stopped'])
        self.assertTrue(self.owner.start()['started'])
        self.assertIn(('reload',), self.calls)
        expected_start = [('start', unit) for role in self.profile['start_order']
                          for unit in (*self.profile['roles'][role]['socket_units'],
                                       self.profile['roles'][role]['unit'])]
        reload_at = self.calls.index(('reload',))
        self.assertEqual(self.calls[reload_at + 1:], expected_start)
        self.assertTrue(self.owner.reconcile_start()['started'])

    def test_lost_stop_reply_never_resends(self):
        first = self.profile['roles'][self.profile['start_order'][-1]]['socket_units'][0]
        self.owner = self.bind(); self.stop_fail = first
        with self.assertRaises(TimeoutError): self.owner.stop()
        calls = list(self.calls)
        with self.assertRaises(Hold): self.owner.stop()
        self.assertEqual(self.calls, calls)

    def test_changed_saved_stop_is_rejected_before_manager_effect(self):
        publish = service_owner._publish_private_original
        def changed(fd, name, payload, **kwargs):
            publish(fd, name, payload, **kwargs)
            saved = __import__('json').loads((self.root/name).read_bytes())
            saved['operation_sha256'] = '0'*64
            (self.root/name).write_bytes(wire(saved))
        with patch.object(service_owner, '_publish_private_original', side_effect=changed):
            with self.assertRaisesRegex(Hold, 'original'):
                self.owner.stop()
        self.assertEqual(self.calls, [])

    def test_lost_final_start_reply_reconciles_terminal_without_resend(self):
        self.owner.stop()
        final = self.profile['roles'][self.profile['start_order'][-1]]['unit']
        self.start_fail_after = final
        with self.assertRaises(TimeoutError):
            self.owner.start()
        self.assertFalse((self.root/'service-group-started-forward.json').exists())
        calls = list(self.calls)
        with self.assertRaises(Hold):
            self.owner.start()
        self.assertEqual(self.calls, calls)
        self.start_fail_after = None
        self.assertTrue(self.owner.reconcile_start()['started'])
        self.assertEqual(self.calls, calls)
        self.assertTrue((self.root/'service-group-started-forward.json').exists())

    def test_reconcile_authenticates_saved_start_before_terminal_publish(self):
        self.owner.stop()
        final = self.profile['roles'][self.profile['start_order'][-1]]['unit']
        self.start_fail_after = final
        with self.assertRaises(TimeoutError):
            self.owner.start()
        action = self.root/'service-group-start-forward.json'
        saved = __import__('json').loads(action.read_bytes())
        saved['operation_sha256'] = '0'*64
        action.write_bytes(wire(saved))
        calls = list(self.calls)
        with self.assertRaisesRegex(Hold, 'original'):
            self.owner.reconcile_start()
        self.assertEqual(self.calls, calls)
        self.assertFalse((self.root/'service-group-started-forward.json').exists())

    def test_failed_feed_is_partial_and_reconciliation_never_restarts_it(self):
        self.owner.stop()
        self.start_fail_before = self.profile['roles']['feed']['unit']
        with self.assertRaises(RuntimeError):
            self.owner.start()
        calls = list(self.calls)
        with self.assertRaisesRegex(Hold, 'not_started'):
            self.owner.reconcile_start()
        with self.assertRaisesRegex(Hold, 'replay'):
            self.owner.start()
        self.assertEqual(self.calls, calls)
        self.assertFalse((self.root/'service-group-started-forward.json').exists())

    def test_rollback_stop_requires_every_exact_forward_identity(self):
        self.owner.stop(); self.owner.start()
        rollback = self.bind('rollback')
        for role in ('accounting','feed','probe'):
            unit = self.profile['roles'][role]['unit']
            current = self.state[unit]
            self.state[unit] = ServiceState(unit,current.invocation,'inactive','dead',0,'',(),'',current.part_of)
        socket = self.profile['roles']['publisher']['socket_units'][0]
        current = self.state[socket]
        self.state[socket] = ServiceState(socket, 'e'*32, current.active, current.sub,
            current.pid, current.group, current.processes, current.job, current.part_of)
        calls = list(self.calls)
        with self.assertRaisesRegex(Hold, 'forward_identity'):
            rollback.stop()
        self.assertEqual(self.calls, calls)
        self.state[socket] = current
        self.assertTrue(rollback.stop()['stopped'])

    def test_rollback_does_not_treat_unrelated_parked_unit_as_native_descendant(self):
        self.owner.stop(); self.owner.start()
        rollback = self.bind('rollback')
        unit = self.profile['roles']['control']['unit']
        current = self.state[unit]
        self.state[unit] = ServiceState(unit,current.invocation,'inactive','dead',0,'',(),'',())
        calls = list(self.calls)
        with self.assertRaisesRegex(Hold, 'forward_identity'):
            rollback.stop()
        self.assertEqual(self.calls, calls)

    def test_changed_saved_operation_or_terminal_is_never_accepted(self):
        self.owner.stop(); self.owner.start()
        terminal = self.root/'service-group-started-forward.json'
        saved = __import__('json').loads(terminal.read_bytes())
        saved['receipt']['action_sha256'] = '0'*64
        terminal.write_bytes(wire(saved))
        calls = list(self.calls)
        with self.assertRaisesRegex(Hold, 'original'):
            self.owner.reconcile_start()
        self.assertEqual(self.calls, calls)

    def test_manager_jobs_have_one_request_each_and_await_their_result(self):
        with patch.object(service_owner.subprocess, 'run') as run:
            service_owner._stop('feed.service')
            service_owner._reload()
            service_owner._start('feed.service')
        self.assertEqual([call.args[0][1] for call in run.call_args_list],
                         ['stop', 'daemon-reload', 'start'])
        for call in run.call_args_list:
            self.assertTrue(call.kwargs['check'])
            self.assertNotIn('timeout', call.kwargs)

    def test_socket_manager_read_does_not_invent_main_pid(self):
        raw = ('Id=feed.socket\nInvocationID=' + 'a'*32 + '\nActiveState=active\n'
               'SubState=running\nControlGroup=/system.slice/feed.socket\nJob=\n'
               'PartOf=stokowski-foo.service\n')
        with patch('uif.stokowski_foo_isolation_service_owner.subprocess.check_output',
                   return_value=raw), patch(
                   'uif.stokowski_foo_isolation_service_owner._processes', return_value=()):
            row = _read_unit('feed.socket')
        self.assertEqual((row.pid,row.processes,row.group,row.part_of),
                         (0,(),'/system.slice/feed.socket',(self.native_unit,)))

    def test_failed_service_manager_read_preserves_invocation_and_part_of(self):
        raw = ('Id=feed.service\nInvocationID=' + 'a'*32 + '\nActiveState=failed\n'
               'SubState=failed\nControlGroup=\nJob=\nPartOf=stokowski-foo.service\nMainPID=0\n')
        with patch('uif.stokowski_foo_isolation_service_owner.subprocess.check_output',
                   return_value=raw) as show:
            row = _read_unit('feed.service')
            self.assertNotIn('timeout', show.call_args.kwargs)
        self.assertEqual((row.active,row.sub,row.pid,row.group,row.invocation,row.part_of),
                         ('failed','failed',0,'','a'*32,(self.native_unit,)))

    def test_enrollment_cannot_include_native_in_controlled_group(self):
        self.profile['roles']['control']['unit'] = self.native_unit
        self.enrollment.write_bytes(wire(self.profile))
        with self.assertRaisesRegex(Hold, 'units'):
            self.bind()

    def test_reconcile_waits_for_verified_helper_exit_then_revalidates(self):
        from dataclasses import replace
        self.owner.stop()
        self.owner.start()
        before = list(self.calls)
        saved = self.state['accounting.service']
        self.state['accounting.service']=replace(saved,processes=saved.processes+(5000,))
        self.transient_helpers.add(5000)
        self.assertTrue(self.owner.reconcile_start()['started'])
        self.assertEqual(self.helper_waits, [5000])
        self.assertEqual(before,self.calls)

    def test_reconcile_refuses_unknown_extra_process_without_waiting(self):
        from dataclasses import replace
        self.owner.stop()
        self.owner.start()
        saved = self.state['accounting.service']
        self.state['accounting.service'] = replace(saved, processes=saved.processes+(5001,))
        with self.assertRaisesRegex(Hold, 'unknown_process'):
            self.owner.reconcile_start()
        self.assertEqual(self.helper_waits, [])

    def test_reconcile_accepts_only_exact_fresh_state_when_helper_exits_before_pidfd(self):
        from dataclasses import replace
        self.owner.stop()
        self.owner.start()
        saved = self.state['accounting.service']
        self.state['accounting.service'] = replace(saved, processes=saved.processes+(5002,))
        self.owner = bind_foo_isolation_service_owner(
            enrollment_path=self.enrollment, enrollment_sha256=digest(self.profile),
            intent=self.intent, manifest_sha256='6'*64, operation_directory=self.root, direction='forward',
            verify_installer_exclusion=lambda:True, verify_persistent_exclusion=lambda *a:True,
            verify_files=lambda:True, verify_reloaded=lambda:True, read_switch_intent=lambda:{'switch':'approved'},
            read_prior_stop=lambda:{'stop':'approved'}, controller=ServiceController(
                self.read, self.stop, self.reload, self.start,
                lambda current, previous, pid: (self.state.__setitem__(
                    current.unit, replace(current, processes=previous.processes)
                ) or TransientHelperGone(pid)), self.wait_for_exit,
            ))
        self.assertTrue(self.owner.reconcile_start()['started'])
        self.assertEqual(self.helper_waits, [])

    def test_vanished_helper_does_not_accept_malformed_terminal(self):
        from dataclasses import replace
        self.owner.stop()
        self.owner.start()
        terminal = self.root/'service-group-started-forward.json'
        saved_terminal = __import__('json').loads(terminal.read_bytes())
        saved_terminal['receipt']['action_sha256'] = '0'*64
        terminal.write_bytes(wire(saved_terminal))
        saved = self.state['accounting.service']
        self.state['accounting.service'] = replace(saved, processes=saved.processes+(5003,))
        self.owner = bind_foo_isolation_service_owner(
            enrollment_path=self.enrollment, enrollment_sha256=digest(self.profile),
            intent=self.intent, manifest_sha256='6'*64, operation_directory=self.root, direction='forward',
            verify_installer_exclusion=lambda:True, verify_persistent_exclusion=lambda *a:True,
            verify_files=lambda:True, verify_reloaded=lambda:True, read_switch_intent=lambda:{'switch':'approved'},
            read_prior_stop=lambda:{'stop':'approved'}, controller=ServiceController(
                self.read, self.stop, self.reload, self.start,
                lambda current, previous, pid: (self.state.__setitem__(
                    current.unit, replace(current, processes=previous.processes)
                ) or TransientHelperGone(pid)), self.wait_for_exit,
            ))
        with self.assertRaisesRegex(Hold, 'unknown_process'):
            self.owner.reconcile_start()
        self.assertEqual(self.helper_waits, [])

    def test_default_helper_identity_requires_exact_systemd_executor_attribution(self):
        current = ServiceState('accounting.service', 'a'*32, 'active', 'running', 10,
            '/system.slice/accounting.service', (10, 20), '', ())
        previous = ServiceState('accounting.service', 'a'*32, 'active', 'running', 10,
            '/system.slice/accounting.service', (10,), '', ())
        stat = '20 (systemd-executor) S 1 0 0 0 0\n'
        status = 'Name:\tsystemd-executor\nUid:\t0\t0\t0\t0\n'
        with patch.object(service_owner.Path, 'resolve', return_value=Path('/usr/lib/systemd/systemd-executor')), \
             patch.object(service_owner.Path, 'read_text', side_effect=[
                 'systemd-executor\n', status, stat, '0::/system.slice/accounting.service\n',
             ]), patch.object(service_owner.os, 'pidfd_open', return_value=99):
            helper = _verified_transient_helper(current, previous, 20)
        self.assertEqual(helper, TransientHelper(20, 99))

    def test_default_helper_identity_refuses_wrong_parent_or_executable(self):
        current = ServiceState('accounting.service', 'a'*32, 'active', 'running', 10,
            '/system.slice/accounting.service', (10, 20), '', ())
        previous = ServiceState('accounting.service', 'a'*32, 'active', 'running', 10,
            '/system.slice/accounting.service', (10,), '', ())
        with patch.object(service_owner.Path, 'resolve', return_value=Path('/usr/bin/python3')), \
             patch.object(service_owner.Path, 'read_text', side_effect=[
                 'python3\n', 'Uid:\t0\t0\t0\t0\n',
                 '20 (python3) S 10 0 0 0 0\n', '0::/system.slice/accounting.service\n',
             ]), patch.object(service_owner.os, 'pidfd_open') as pidfd:
            self.assertFalse(_verified_transient_helper(current, previous, 20))
        pidfd.assert_not_called()

    def test_default_controller_wires_the_systemd_helper_verifier(self):
        self.assertIs(ServiceController().verify_transient_helper, _verified_transient_helper)
