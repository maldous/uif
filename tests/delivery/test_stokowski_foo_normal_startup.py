from pathlib import Path
from hashlib import sha256
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_delivery_site import FooGitPublisher, FooIndependentReviewer
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from uif.stokowski_foo_normal_startup import bind_foo_normal_native_startup
from uif import stokowski_foo_normal_startup as startup
from uif.handoff_store import Hold


class Startup(unittest.TestCase):
    def test_read_route_success_uses_digest_only_after_handler(self):
        raw = b'protected request body'
        with patch.object(startup, 'record_diagnostic') as diagnostic:
            self.assertTrue(startup._read_route('source_release', lambda *_: True,
                                                object(), raw, {'accepted': True}))
        diagnostic.assert_called_once()
        args, kwargs = diagnostic.call_args
        self.assertEqual(args[:4], ('native', 'source_release', 'observed', 'reader_observed'))
        self.assertEqual(kwargs['operation'], sha256(raw).hexdigest())
        self.assertNotIn(raw.decode(), repr(diagnostic.call_args))

    def test_read_route_hold_and_exception_are_redacted_and_typed(self):
        raw = b'credential=protected'
        cases = ((Hold('foo_normal_source_release_scope'), 'hold', 'foo_normal_source_release_scope'),
                 (TimeoutError('credential=protected'), 'timeout', 'workspace_socket_timeout'),
                 (OSError('credential=protected'), 'unavailable', 'workspace_socket_error'))
        for error, outcome, reason in cases:
            with self.subTest(outcome=outcome), patch.object(startup, 'record_diagnostic') as diagnostic:
                with self.assertRaises(type(error)):
                    startup._read_route('source_release', lambda *_: (_ for _ in ()).throw(error),
                                        object(), raw, {'accepted': True})
            args, kwargs = diagnostic.call_args
            self.assertEqual(args[:4], ('native', 'source_release', outcome, reason))
            self.assertEqual(kwargs['operation'], sha256(raw).hexdigest())
            self.assertNotIn('credential=protected', repr(diagnostic.call_args))

    def test_nested_fallback_emits_only_the_concrete_handler_event(self):
        raw = b'accepted request'
        delegated = False

        def inner(*_):
            return True
        def next_route(peer, request, record):
            nonlocal delegated
            delegated = True
            return startup._read_route('publisher_evidence', inner, peer, request, record)
        def outer(peer, request, record, fallback):
            return fallback(peer, request, record)

        with patch.object(startup, 'record_diagnostic') as diagnostic:
            self.assertTrue(startup._read_route('source_release', outer, object(), raw, {'accepted': True},
                                                next_route, emit_when=lambda: not delegated))
        self.assertEqual([(entry.args[1], entry.args[2]) for entry in diagnostic.call_args_list],
                         [('publisher_evidence', 'observed')])

    def test_complete_startup_passes_live_deployment_and_distinct_custody_to_native(self):
        config=FooNormalOwnerConfiguration('1'*64,'2'*64,
            *(Path('/example')/x for x in ('work','heads','records','stages','leaves','publisher')),
            OwnerEndpoint(Path('/run/p.sock'),0),OwnerEndpoint(Path('/run/c.sock'),983),
            OwnerEndpoint(Path('/run/n.sock'),1000),'control.service')
        publisher=FooGitPublisher(Mock(),Mock(uid=1000,workspace_root=config.workspace_root),Mock(),Mock())
        reviewer=FooIndependentReviewer(Mock(),Mock(),Mock())
        author=Mock(return_value={'normal':'native'})
        m='uif.stokowski_foo_normal_startup.'
        args=dict(config=config,composition=Mock(),publication=Mock(),mounted_author_site=author,
            observe_author_original=Mock(),observe_delivery_candidate=Mock(),publisher=publisher,
            reviewers=(reviewer,),deployment_endpoint=OwnerEndpoint(Path('/run/d.sock'),0),
            deployment_unit='deploy.service',custody_unit='custody.service',journal_root=Path('/journal'),
            event_root=Path('/event'),evidence_root=Path('/evidence'),observe_refresh=Mock(),refresh_source=Mock(),
            select_standing_source=Mock(),can_refill=Mock(),request_refill=Mock(return_value=True))
        with patch(m+'bind_bounded_foo_deployment_verifier') as verifier, \
             patch(m+'bind_foo_publication_runtime',return_value=('settlement','refill',lambda x:x)) as runtime, \
             patch('uif.stokowski_cloudflare.ordinary_foo_native_site.get_inputs',
                   return_value={'normal_workspace':('shared',)}) as site:
            result=bind_foo_normal_native_startup(**args)
            self.assertIs(result.delivery_ports.publisher,publisher)
            self.assertEqual(result.delivery_ports.reviewers,(reviewer,))
            self.assertEqual(result.delivery_ports.publication_only,'settlement')
            self.assertIs(runtime.call_args.kwargs['verify_live_deployment'],verifier.return_value)
            self.assertEqual(result.native_site(assembly=Mock(),stop=Mock(),composition=args['composition'],
                                               observe_publication_completion=Mock()),{'normal':'native'})
            self.assertEqual(len(site.call_args.kwargs['custody_evidence']),2)
            author.assert_called_once()
        with (patch(m+'bind_bounded_foo_deployment_verifier'),
              patch(m+'bind_foo_publication_runtime',return_value=('settlement','refill',lambda x:x)),
              patch('uif.stokowski_cloudflare.ordinary_foo_native_site.get_inputs',
                    return_value={'normal_workspace':('path','pin',source := Mock())}),
              patch('uif.stokowski_foo_plan_ready_binding.bind_foo_enrolled_plan_ready_native') as replay):
            outbox, ack = Mock(), Path('/acks')
            result = bind_foo_normal_native_startup(**args, plan_ready_outbox=outbox,
                                                   plan_ready_ack_root=ack)
            for _ in range(2):
                result.native_site(assembly=Mock(),stop=Mock(),composition=args['composition'],
                                   observe_publication_completion=Mock())
            replay.assert_called_once_with(composition=args['composition'],config=config,
                observe_source=source,ports='refill',project='UIF',repository='maldous/uif',
                outbox=outbox,ack_root=ack)
        with self.assertRaisesRegex(Hold,'normal_native_startup'):
            bind_foo_normal_native_startup(**(args|{'reviewers':()}))

    def test_all_launcher_entries_share_one_author_and_native_owner(self):
        from uif.stokowski_foo_author_runtime import FooAuthorRuntimePorts
        from uif.stokowski_foo_delivery_site import FooDeliveryPorts
        from uif.stokowski_foo_normal_author_startup import FooNormalAuthorStartup
        from uif.stokowski_foo_normal_startup import FooNormalLauncherHooks, FooNormalStartup
        from uif.stokowski_mixed_routing import MixedRoutingRelease

        config = FooNormalOwnerConfiguration('1'*64, '2'*64,
            *(Path('/example')/x for x in ('work','heads','records','stages','leaves','publisher')),
            OwnerEndpoint(Path('/run/p.sock'),0), OwnerEndpoint(Path('/run/c.sock'),983),
            OwnerEndpoint(Path('/run/n.sock'),1000),'control.service')
        ports = object.__new__(FooAuthorRuntimePorts)
        author = FooNormalAuthorStartup(ports, Mock(), Mock(), Mock(), Mock())
        delivery = FooDeliveryPorts(refill=Mock(), publication_only=Mock())
        site = Mock(return_value={'normal_workspace': True})
        compose, orchestration, publication = object(), SimpleNamespace(MultiOrchestrator=object()), object()
        startup_args = dict(composition=compose, orchestration=orchestration, publication=publication)
        release = object.__new__(MixedRoutingRelease)
        held = Mock()
        build_author, build_delivery = Mock(return_value=author), Mock(return_value=FooNormalStartup(delivery,site,
                                                                               held_native=held))
        hooks = FooNormalLauncherHooks(config=config, build_author=build_author, build_delivery=build_delivery)
        with self.assertRaisesRegex(Hold, 'original'):
            hooks.build_foo_delivery_ports(**startup_args, release=release)
        self.assertIs(hooks.build_author_ports(**startup_args), ports)
        with self.assertRaisesRegex(Hold, 'delivery_unmounted'):
            hooks.verify_startup_hooks(compose)
        with self.assertRaisesRegex(Hold, 'original'):
            hooks.build_foo_delivery_ports(**(startup_args | {'composition': object()}), release=release)
        self.assertIs(hooks.build_foo_delivery_ports(**startup_args, release=release), delivery)
        held.install.assert_called_once_with(orchestration.MultiOrchestrator)
        self.assertIs(build_delivery.call_args.kwargs['author'], author)
        with self.assertRaisesRegex(Hold, 'delivery_binding'):
            hooks.verify_startup_hooks(compose)
        assembly, stop = object(), object()
        self.assertEqual(hooks.get_inputs(assembly=assembly,stop=stop,composition=compose),
                         {'normal_workspace': True})
        site.assert_called_once_with(assembly=assembly, stop=stop, composition=compose)
        with self.assertRaisesRegex(Hold, 'original'):
            hooks.get_inputs(assembly=assembly, stop=stop, composition=object())

    def test_held_native_requires_trusted_type_probe_and_restart_roles(self):
        from uif.stokowski_foo_held_transport import HeldNativePort
        config=FooNormalOwnerConfiguration('1'*64,'2'*64,
            *(Path('/example')/x for x in ('work','heads','records','stages','leaves','publisher')),
            OwnerEndpoint(Path('/run/p.sock'),0),OwnerEndpoint(Path('/run/c.sock'),983),
            OwnerEndpoint(Path('/run/n.sock'),1000),'control.service')
        publisher=FooGitPublisher(Mock(),Mock(uid=1000,workspace_root=config.workspace_root),Mock(),Mock())
        args=dict(config=config,composition=Mock(),publication=Mock(),mounted_author_site=Mock(),
            observe_author_original=Mock(),observe_delivery_candidate=Mock(),publisher=publisher,
            reviewers=(FooIndependentReviewer(Mock(),Mock(),Mock()),),
            deployment_endpoint=OwnerEndpoint(Path('/run/d.sock'),0),deployment_unit='deploy.service',
            custody_unit='custody.service',journal_root=Path('/journal'),event_root=Path('/event'),
            evidence_root=Path('/evidence'),observe_refresh=Mock(),refresh_source=Mock(),
            select_standing_source=Mock(),can_refill=Mock(),request_refill=Mock(),held_native=object.__new__(HeldNativePort))
        with self.assertRaisesRegex(Hold, 'held_native'):
            bind_foo_normal_native_startup(**args)

    def test_native_site_accepts_the_same_reviewed_workspace_without_rewriting_host(self):
        from types import SimpleNamespace
        from uif.stokowski_cloudflare.ordinary_foo_native_site import get_inputs

        root=Path('/selected')
        config=FooNormalOwnerConfiguration('1'*64,'2'*64,
            *(root/name for name in ('work','heads','records','stages','leaves','publisher')),
            OwnerEndpoint(root/'publisher.sock',0),OwnerEndpoint(root/'control.sock',983),
            OwnerEndpoint(root/'native.sock',1000),'control.service')
        reference=(root/'normal.json','3'*64)
        assembly=SimpleNamespace(role='native',schema='uif.ordinary-role-assembly/3',
            release_sha256=config.release_sha256,installation_sha256=config.installation_sha256,
            endpoints=(('workspace-read', config.native_workspace_endpoint),))
        original={}
        source=Mock()
        with (patch('uif.stokowski_cloudflare.ordinary_foo_native_host_binding._config',return_value=original),
              patch('uif.stokowski_cloudflare.ordinary_foo_native_host_binding.load_native_host_binding',
                    return_value=(Mock(),SimpleNamespace(observe_source=source))) as host,
              patch('uif.stokowski_foo_normal_owner_configuration.read_foo_normal_owner_configuration',
                    return_value=config),
              patch('uif.stokowski_cloudflare.ordinary_foo_native_site.build_native_inputs',return_value={})):
            result=get_inputs(assembly=assembly,stop=Mock(),composition=Mock(),
                              selected_normal_workspace=reference)
            self.assertEqual(result['normal_workspace'],(*reference,source))
            self.assertEqual(original,{})
            self.assertIs(host.call_args.kwargs['config'],original)
            assembly.release_sha256='9'*64
            with self.assertRaisesRegex(Hold,'selected_scope'):
                get_inputs(assembly=assembly,stop=Mock(),composition=Mock(),
                           selected_normal_workspace=reference)
            host.assert_called_once()
        source.assert_not_called()

    def test_configured_launcher_refuses_an_unpinned_profile_before_reading_owners(self):
        from uif.stokowski_foo_configured_normal_launcher import bind_configured_normal_launcher
        base='uif.stokowski_foo_configured_normal_launcher.'
        with (patch(base+'protected_record',return_value={'schema':'different'}) as record,
              patch(base+'read_foo_normal_owner_configuration') as read):
            with self.assertRaisesRegex(Hold,'launcher_profile'):
                bind_configured_normal_launcher(profile_path=Path('/etc/uif/normal.json'),
                                                profile_sha256='1'*64)
            record.assert_called_once()
            read.assert_not_called()

    def test_configured_recovery_uses_publisher_native_and_separate_protected_roots(self):
        from uif.handoff_store import digest
        from uif.stokowski_foo_configured_normal_launcher import _recovery
        config = FooNormalOwnerConfiguration('1'*64,'2'*64,
            *(Path('/example')/x for x in ('work','heads','records','stages','leaves','publisher')),
            OwnerEndpoint(Path('/run/p.sock'),0),OwnerEndpoint(Path('/run/c.sock'),983),
            OwnerEndpoint(Path('/run/n.sock'),1000),'control.service')
        self.assertEqual(_recovery({}, config), (None, {}))
        publisher = dict(native_unit="native.service")
        recovery = dict(native_unit="native.service", installer_unit="installer.service",
                        seal_root="/seal", seal_device=1, seal_inode=2,
                        plan_outbox="/outbox", plan_ack_root="/ack")
        profile = dict(publish_recovery=recovery, deployment_unit="verify.service",
                       custody_unit="custody.service", journal_root="/journal", event_root="/events",
                       evidence_root="/evidence", publisher=dict(path="/publisher.json", sha256=digest(publisher)))
        with patch("uif.stokowski_foo_configured_normal_launcher.protected_record",return_value=publisher):
            fence, options = _recovery(profile, config)
            self.assertEqual(fence.installation_sha256, config.installation_sha256)
            self.assertEqual(options["restart_units"], ("native.service","installer.service"))
            self.assertEqual(options["plan_ready_outbox"].root, Path("/outbox"))
            self.assertEqual(options["plan_ready_ack_root"], Path("/ack"))
            self.assertNotIn("install_notice", options)
            profile["deployment_socket"] = "/run/deploy.sock"
            recovery["installer_socket"] = "/run/installer.sock"
            self.assertEqual(_recovery(profile, config)[1]["install_notice"],
                (OwnerEndpoint(Path("/run/installer.sock"), 0), digest(publisher)))
            for change in (dict(installer_socket="/run/deploy.sock"), dict(native_unit="other.service"), dict(installer_unit="verify.service"),
                           dict(plan_outbox="/seal"),dict(seal_root="/example/work")):
                with self.assertRaises(Hold):
                    _recovery(dict(profile,publish_recovery=recovery | change), config)
