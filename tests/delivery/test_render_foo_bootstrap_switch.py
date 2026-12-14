"""Exercise the same service projection used during bootstrap and inverse."""
from dataclasses import replace
from pathlib import Path
from unittest import TestCase

from tools.delivery.render_foo_bootstrap_switch import _roots, _services, _ROLES, ServiceState
from uif.handoff_store import Hold


class ServiceRendering(TestCase):
    def setUp(self):
        self.scope = dict(native_unit='native.service')
        self.order = ('accounting','feed','probe','control','custody','publisher','source','installer')
        self.observations, self.units = {}, {}
        for i,role in enumerate((*_ROLES,'native'),1):
            unit = role+'.service'
            part = ('native.service',) if role in ('accounting','feed','probe') else ()
            service = ServiceState(unit,format(i,'032x'),'active','running',i,
                                   '/system.slice/'+unit,(i,),'',part)
            if role == 'feed':
                service = replace(service,active='failed',sub='failed',pid=0,group='',processes=())
            sockets = (ServiceState(role+'.socket','f'*32,'active','listening',0,'',(),'',()),) \
                      if role == 'publisher' else ()
            self.units[role] = dict(unit=unit,socket_units=[dict(unit=s.unit) for s in sockets])
            self.observations[role] = (service,*sockets)

    def render(self, slice_name='system.slice'):
        return _services(self.scope,self.units,self.observations,self.order,slice_name)

    def test_failed_part_of_feed_preserves_invocation_and_expected_group(self):
        row = self.render()
        feed = row['roles']['feed']
        self.assertEqual(feed['control_group'],'/system.slice/feed.service')
        self.assertEqual(feed['invocation'],self.observations['feed'][0].invocation)
        self.assertEqual(row['roles']['publisher']['socket_units'],['publisher.socket'])
        self.assertEqual(set(row['roles']),set(_ROLES))
        self.assertEqual(row['start_order'],list(self.order))

    def test_probe_socket_must_precede_installer_wait(self):
        # The installer ExecStartPre waits for Probe, which in turn waits for feed.
        for order in (
            ('accounting','feed','control','custody','installer','publisher','source','probe'),
            ('accounting','probe','feed','control','custody','publisher','source','installer'),
            ('accounting','feed','probe','control','custody','publisher','source','probe'),
        ):
            with self.subTest(order=order),self.assertRaisesRegex(Hold,'render_services'):
                _services(self.scope,self.units,self.observations,order,'system.slice')

    def test_ambiguous_feed_or_host_slice_rejected(self):
        with self.assertRaisesRegex(Hold,'feed'):
            self.render('unknown.slice')
        current, = self.observations['feed']
        for args in (dict(processes=(23,)),dict(pid=1),dict(part_of=()),dict(group='/unrelated'),
                     dict(job='123'),dict(invocation='')):
            self.observations['feed'] = (replace(current,**args),)
            with self.subTest(args=args),self.assertRaises(Hold):
                self.render()

    def test_mixed_pid_group_or_missing_native_refused(self):
        old, = self.observations['native']
        for args in (dict(processes=(1,2)),dict(group='/other.slice/foreign.service'),
                     dict(invocation=self.observations['feed'][0].invocation)):
            self.observations['native'] = (replace(old,**args),)
            with self.assertRaises(Hold):
                self.render()
        del self.observations['native']
        with self.assertRaises(Hold):
            self.render()

    def test_socket_must_match_manager(self):
        service,sock = self.observations['publisher']
        for other in (replace(sock,unit='foreign.socket'),replace(sock,active='failed'),
                      replace(sock,job='123'),replace(sock,processes=(2,))):
            self.observations['publisher'] = (service,other)
            with self.assertRaisesRegex(Hold,'observation'):
                self.render()

    def test_ambiguous_or_widened_roots_refused(self):
        for roots in ((),(Path('/'),),(Path('here'),),(Path('/a/../b'),),(Path('/a'),Path('/a'))):
            with self.assertRaises(Hold):
                _roots(roots)
