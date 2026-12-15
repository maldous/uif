from dataclasses import asdict
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Thread, current_thread, main_thread
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from uif import stokowski_foo_isolation_site as site
from uif import stokowski_foo_isolation_observer as transport
from uif import stokowski_foo_isolation_roles as roles
from uif.handoff_store import digest, Hold, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_held_checkpoint import _CUSTODY
from uif.stokowski_foo_held_cutover import HeldOverlayIntent, HeldReservation
from uif.stokowski_foo_writer_barrier import SuccessorSendReadback
from test_stokowski_foo_writer_barrier import owner_directory


class SiteTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        def batch(units, size):
            self.assertEqual((units,size), (('install.service','native.service'),2))
            return lambda: (self.installer, self.native)
        self.enterContext(patch('uif.stokowski_foo_accounting_owner._bind_identity_batch',side_effect=batch))
        self.projects = ('A','B','C','D','E','UIF')
        self.issue = '00000000-0000-4000-8000-000000000042'
        self.reservations = (HeldReservation(*[v*64 for v in 'abcd']),)
        self.intent = HeldOverlayIntent('1'*64,'2'*64,'3'*64,'a'*32,'4'*64,
            digest(dict(projects=self.projects, reservations=[asdict(x) for x in self.reservations])), '6'*64)
        b = self.b = object.__new__(site.HeldReadBinding)
        b.path = Path('/binding')
        b.units = ('native.service','probe.service','install.service')
        b.uids = (1000,0,0)
        b.endpoints = (Path('/run/role/native.sock'),Path('/run/role/probe.sock'))
        b.row = dict(isolated_direction='forward',operation_sha256='4'*64,
                     installation_sha256='1'*64,release_sha256='3'*64,selection_sha256='5'*64)
        b.pin = digest(b.row)
        b.barrier = owner_directory(self, self.root/'seal', self.intent)
        b.barrier.seal(self.intent, '8'*64, lambda: True)
        self.sites = {name: site.role_enrollment(role=name, role_unit=name+'.service',
            role_uid=1000 if name == 'native' else 0, installer_unit='install.service',
            observer_socket='/run/installer/'+name+'.sock', operation_sha256='4'*64,
            installation_sha256='1'*64, direction='forward', projects=self.projects,
            custody_issue_id=self.issue, handoff_path='/handoff') for name in site.ROLES}
        self.entry = self.handoff()
        self.store = {Path('/handoff'):self.entry,b.path:b.row,
                      **{Path('/'+name):doc for name,doc in self.sites.items()}}
        for mod in (site,roles):
            self.enterContext(patch.object(mod, 'protected_record',
                side_effect=lambda p:self.store[Path(p)]))
        self.native = ControlProcessIdentity(10,'d'*32)
        self.installer = ControlProcessIdentity(20,'e'*32)
        self.subject = SuccessorSendReadback('4'*64,'5'*64,'3'*64,self.native,
                                             self.projects[:-1],self.reservations)
        self.pins = {k:'1'*64 for k in _CUSTODY}

    def handoff(self):
        return site.role_handoff(sites=self.sites,binding=self.b,intent=self.intent,manifest_sha256='8'*64)

    def test_mixed_roster_and_scope_refuse(self):
        for key, bad in [('role_unit','probe.service'),('role_uid',0),('observer_socket','/run/installer/probe.sock'),
                         ('operation_sha256','9'*64),('direction','rollback'),('handoff_path','/other')]:
            with self.subTest(key=key),patch.dict(self.sites['native'],{key:bad}),self.assertRaises(Hold):
                self.handoff()
        with self.assertRaises(Hold):
            site.bind_isolated_role(Path('/native'),digest(self.sites['native']),'source')

    def test_client_sealed_scope_rechecked_after_enrollment(self):
        # Keep the real seal and exercise the exact handoff and wrapper APIs.
        def init(b, **kwargs):
            b.__dict__.update(self.b.__dict__)
            b.verify = kwargs['verify_exclusion']
        with patch.object(site.HeldReadBinding,'__init__',init), \
             patch.object(site,'bind_control_systemd_identity',return_value=lambda:self.native), \
             patch.object(site.os,'getresuid',return_value=(1000,)*3), \
             patch.object(site.os,'getpid',return_value=10), \
             patch.object(site,'bind_isolation_observer',return_value=(
                 None,lambda:self.subject,lambda issue:self.pins,lambda:True)):
            launch,read = site.bind_isolated_role(Path('/native'),digest(self.sites['native']),'native')
            self.assertTrue(launch.verify_writer_scope())
            self.assertEqual(read(self.issue),self.pins)
            self.store[Path('/handoff')] = self.entry | dict(manifest_sha256='0'*64)
            with self.assertRaises(Hold):
                launch.verify_writer_scope()

    def test_observer_real_unix_framing_and_fixed_issue(self):
        path = self.root/'native.sock'
        listener = self.enterContext(socket.socket(socket.AF_UNIX))
        listener.bind(str(path))
        listener.listen(4)
        listener.settimeout(3)
        args = site._options(self.sites['native'],self.b) | dict(endpoint=transport.OwnerEndpoint(path,0))
        def identity(unit):
            return lambda:self.installer if unit=='install.service' else self.native
        def main():
            return current_thread() is main_thread()
        def peer(conn,uid,pid):
            self.assertEqual((uid,pid),(0,20) if main() else (1000,10))
        for fn, stub in [('bind_control_systemd_identity',identity),('_peer_equals',peer)]:
            self.enterContext(patch.object(transport,fn,side_effect=stub))
        self.enterContext(patch.object(os,'getresuid',side_effect=lambda:(1000,)*3 if main() else (0,)*3))
        self.enterContext(patch.object(os,'getpid',side_effect=lambda:10 if main() else 20))
        serve,*_ = transport.bind_isolation_observer(**args,read_successor=lambda:self.subject,
            read_custody=lambda i:self.pins if i==self.issue else None,verify_writer_scope=lambda:True,
            read_resume=lambda:('a'*64,self.reservations))
        resume = transport.bind_isolation_observer(**args,resume_reader=True)
        with self.assertRaises(Hold):
            transport.bind_isolation_observer(**site._options(self.sites['probe'],self.b),resume_reader=True)
        _,successor,custody,scope = transport.bind_isolation_observer(**args)
        with self.assertRaises(Hold):
            custody('different')
        errors = []
        def run():
            try:
                for _ in range(4):
                    with listener.accept()[0] as conn:
                        conn.sendall(serve(conn,transport._read_peer_bound(conn, limit=65536, unchanged=lambda: True)))
            except BaseException as exc:
                errors.append(exc)
        worker = Thread(target=run)
        worker.start()
        try:
            self.assertEqual(resume(),("a"*64,self.reservations))
            self.assertTrue(scope())
            self.assertEqual(successor(),self.subject)
            self.assertEqual(custody(self.issue),self.pins)
        finally:
            worker.join(5)
            self.assertFalse(worker.is_alive())
            self.assertEqual(errors,[])

    def test_server_refuses_bad_nonce_and_changed_invocation(self):
        args = site._options(self.sites['native'],self.b)
        def identity(unit):
            return lambda:self.installer if unit=='install.service' else self.native
        conn = SimpleNamespace(family=socket.AF_UNIX,type=socket.SOCK_STREAM,
                               getsockname=lambda:str(args['endpoint'].path))
        def change():
            self.native = ControlProcessIdentity(self.native.pid,'f'*32)
            return True
        with patch.object(transport,'bind_control_systemd_identity',side_effect=identity), \
             patch.object(os,'getresuid',return_value=(0,)*3),patch.object(os,'getpid',return_value=20), \
             patch.object(transport,'_peer_equals'):
            serve,*_ = transport.bind_isolation_observer(**args,read_successor=lambda:self.subject,
                read_custody=lambda i:self.pins,verify_writer_scope=change)
            req = dict(schema=transport._SCHEMA,operation_sha256='4'*64,binding_sha256=self.b.pin,
                       role='native',kind='scope',nonce='0'*64)
            for patch_row in (dict(nonce='x'),dict(unexpected=1),dict(role='control'),dict()):
                with self.assertRaises(Hold):
                    serve(conn,wire(req|patch_row))

    def test_listener_closes_on_exit_and_separates_cold_start(self):
        from contextlib import contextmanager
        @contextmanager
        def listener(endpoint, gid):
            with socket.socket(socket.AF_UNIX) as server:
                server.bind(str(endpoint.path))
                server.listen(2)
                yield server
        def endpoint(name):
            return transport.OwnerEndpoint(self.root / (name + '.sock'), 0)
        handlers = {name:(endpoint(name),lambda conn, raw: b'read-'+raw) for name in site.ROLES}
        cold = (endpoint('startup'),lambda conn: conn.sendall(b'cold'))
        with patch('uif.stokowski_foo_process_listener.owner_listener',listener):
            with site.serve_installer_observations(handlers=handlers,peer_gid=1000,startup=cold) as alive:
                self.assertTrue(alive())
                for target in (*site.ROLES,'startup'):
                    with socket.socket(socket.AF_UNIX) as c:
                        c.settimeout(2)
                        c.connect(str(endpoint(target).path))
                        if target != 'startup':
                            c.sendall(b'probe')
                        c.shutdown(socket.SHUT_WR)
                        self.assertEqual(c.recv(20),b'cold' if target=='startup' else b'read-probe')
            self.assertFalse(alive())

    def test_inverse_requires_sealed_configuration(self):
        from uif.stokowski_foo_normal_owner_configuration import enroll_configured_writer
        self.b.row.update(isolated_direction='rollback', release_sha256='6'*64)
        self.b.pin = digest(self.b.row)
        launch = roles.IsolatedRoleLaunch(self.b,self.intent,'8'*64,self.projects,lambda:None,lambda:True)
        def writer(successor):
            config = SimpleNamespace(writer_barrier=None, installation_sha256='1'*64,release_sha256='6'*64)
            enroll_configured_writer(config,successor)
        with self.assertRaisesRegex(Hold,'inverse_writer'):
            launch.writer(writer)

    def test_control_path_bound_to_operation_without_exposing_installer_inbox(self):
        values = {k:v for k,v in self.sites['control'].items() if k != 'schema'}
        path = '/var/lib/test/control-read-' + self.intent.operation_sha256[:16] + '/control.sock'
        values.update(observer_socket=path)
        self.assertEqual(site.role_enrollment(**values)['observer_socket'],path)
        for bad in (dict(role='probe'),dict(operation_sha256='f'*64),
                    dict(observer_socket=path.replace('/control.sock','/'+('a'*108)+'.sock'))):
            with self.assertRaises(Hold):
                site.role_enrollment(**(values | bad))
        with self.assertRaises(Hold),site._control_listener(
                transport.OwnerEndpoint(self.root/'test.sock',0),(1,2,3)):
            self.fail('must not serve an unprotected endpoint')

    def test_server_brackets_each_authorized_read_and_refuses_scope_drift(self):
        args = site._options(self.sites['native'],self.b)
        conn = SimpleNamespace(family=socket.AF_UNIX,type=socket.SOCK_STREAM,
                               getsockname=lambda:str(args['endpoint'].path))
        def identity(unit):
            return lambda:self.installer if unit == 'install.service' else self.native
        events = []
        active = {'kind': None}
        def verify():
            events.append('scope')
            if active['kind'] == 'scope':
                self.native = ControlProcessIdentity(self.native.pid, 'f' * 32)
            return True
        def custody(issue):
            events.append('custody')
            if active['kind'] == 'custody':
                self.native = ControlProcessIdentity(self.native.pid, 'f' * 32)
            return self.pins
        with patch.object(transport,'bind_control_systemd_identity',side_effect=identity), \
             patch.object(os,'getresuid',return_value=(0,)*3),patch.object(os,'getpid',return_value=20), \
             patch.object(transport,'_peer_equals'):
            serve,*_ = transport.bind_isolation_observer(**args,read_successor=lambda:self.subject,
                read_custody=custody,verify_writer_scope=verify)
            for kind in ('scope','custody'):
                events.clear()
                active['kind'] = kind
                self.native = ControlProcessIdentity(10, 'd' * 32)
                req = dict(schema=transport._SCHEMA,operation_sha256='4'*64,binding_sha256=self.b.pin,
                    role='native',kind=kind,nonce='0'*64)
                with self.assertRaisesRegex(Hold,'observer_changed'):
                    serve(conn,wire(req))
                self.assertEqual(events,['scope'] if kind=='scope' else ['custody'])
