from dataclasses import replace
from pathlib import Path
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.ordinary_foo_control_site import FooControlMaterial
from uif.stokowski_cloudflare.ordinary_role_assembly import EnrolledAssembly
from uif.stokowski_foo_normal_owner_configuration import (
    build_foo_configured_admission_publisher, build_foo_configured_native_workspace,
    build_foo_configured_normal_control, read_foo_normal_owner_configuration,
    run_foo_configured_admission_publisher,
)

MODULE = "uif.stokowski_foo_normal_owner_configuration"


class FooNormalOwnerConfigurationTest(TestCase):
    def setUp(self):
        self.record = {"schema": "uif.foo-normal-owner-configuration/1",
            "installation_sha256": "a"*64, "release_sha256": "b"*64,
            **{name: "/protected/" + name for name in ("workspace_root", "plan_heads", "plan_records",
                                                        "stage_policies", "admission_leaves", "publisher_journal")},
            "publisher_endpoint": {"uid": 0, "path": "/protected/notifications.sock"},
            "control_endpoint": {"uid": 983, "path": "/protected/control.sock"},
            "native_workspace_endpoint": {"uid": 1000, "path": "/protected/native.sock"},
            "control_unit": "foo-control.service"}
        self.path = Path("/protected/config.json")
        with patch(MODULE + ".protected_record", return_value=self.record):
            self.config = read_foo_normal_owner_configuration(self.path, digest(self.record))

    def test_isolated_configuration_keeps_authority_release_when_selector_changes(self):
        from types import SimpleNamespace
        from uif.stokowski_foo_writer_barrier import selected_owner_release
        gate = dict(directory='/protected/writers', device=3, inode=4, operation_sha256='c'*64)
        for physical in ('d'*64, 'e'*64):
            row = dict(self.record, schema='uif.foo-normal-owner-configuration/3',
                       writer_barrier=gate, physical_release_sha256=physical)
            with patch(MODULE + '.protected_record', return_value=row):
                config = read_foo_normal_owner_configuration(self.path, digest(row))
            self.assertEqual(config.release_sha256, self.config.release_sha256)
            reader = dict(schema='uif.foo-isolated-readers/2', operation_sha256='c'*64,
                          release_sha256=physical, owner_release_binding_sha256=config.release_sha256,
                          installation_sha256=config.installation_sha256)
            def selected(**changes):
                return selected_owner_release(SimpleNamespace(row=dict(reader, **changes),
                    barrier=config.writer_barrier), config)
            self.assertEqual(selected(), physical)
            for change in (dict(schema='uif.foo-isolated-readers/1'), dict(operation_sha256='8'*64),
                           dict(owner_release_binding_sha256='5'*64),dict(release_sha256='6'*64)):
                with self.assertRaisesRegex(Hold, 'release_mapping'):
                    selected(**change)
            for pin in (None, config.release_sha256):
                bad = dict(row, physical_release_sha256=pin)
                with patch(MODULE + '.protected_record', return_value=bad), self.assertRaises(Hold):
                    read_foo_normal_owner_configuration(self.path, digest(bad))

    def test_coupled_barrier_requires_pinned_version_and_dedicated_directory(self):
        gate = dict(directory='/protected/writers', device=3, inode=4, operation_sha256='c'*64)
        row = dict(self.record, schema='uif.foo-normal-owner-configuration/2', writer_barrier=gate)
        with patch(MODULE + ".protected_record", return_value=row):
            config = read_foo_normal_owner_configuration(self.path, digest(row))
            self.assertEqual(config.writer_barrier.installation_sha256, self.config.installation_sha256)
            self.assertEqual(config.writer_barrier.directory, Path(gate['directory']))
        for bad in (dict(row, schema=self.record['schema']), dict(row, writer_barrier=None),
                    dict(row, writer_barrier=dict(gate, directory=self.record['workspace_root'])),
                    dict(self.record, schema=row['schema'])):
            with patch(MODULE + ".protected_record", return_value=bad), self.assertRaises(Hold):
                read_foo_normal_owner_configuration(self.path, digest(bad))

    def test_requires_exact_pin_and_separate_roots(self):
        with patch(MODULE + ".protected_record", return_value=self.record):
            with self.assertRaisesRegex(Hold, "configuration_pin"):
                read_foo_normal_owner_configuration(self.path, "c"*64)
        changed = self.record | {"plan_heads": self.record["admission_leaves"] + "/wrong"}
        with patch(MODULE + ".protected_record", return_value=changed):
            with self.assertRaisesRegex(Hold, "overlapping_roots"):
                read_foo_normal_owner_configuration(self.path, digest(changed))

    def test_native_control_and_publisher_use_the_same_selected_configuration(self):
        c = self.config
        native = EnrolledAssembly("native", 1000, 1000, c.release_sha256, c.installation_sha256,
            (("workspace-read", c.native_workspace_endpoint),), peer_uids=(("workspace-read", 983),))
        control = EnrolledAssembly("control", 983, 983, c.release_sha256, c.installation_sha256,
            (("completion", c.control_endpoint),))
        material = object.__new__(FooControlMaterial)
        for key, val in dict(control_uid=983, native_workspace_endpoint=c.native_workspace_endpoint,
            installation_sha256=c.installation_sha256, release_binding_sha256=c.release_sha256,
            workspace_roots={"UIF": c.workspace_root}).items():
            object.__setattr__(material, key, val)
        workspace = Mock()
        kwargs = {name: Mock() for name in ("observe_issue", "resolve_delivery_policy_pin", "observe_candidate",
                                            "clock", "read_retained_plan", "pin_retained_plan", "observe_retained_source")}
        read_source = Mock()
        with patch(MODULE + ".bind_foo_writable_site_policy", return_value={"native": workspace}) as site, patch(
                MODULE + ".bind_foo_normal_control_package") as cp, patch(
                MODULE + ".mount_foo_normal_control_completion") as complete, patch(
                MODULE + ".bind_foo_publisher_notify") as notify, patch(
                MODULE + ".mount_foo_normal_control_admission") as intake, patch(
                MODULE + ".bind_foo_admission_publisher_service") as publisher:
            build_foo_configured_native_workspace(config=c, assembly=native, observe_source=read_source,
                journal_root=Path("/protected/native-journal"), workspace_roots=material.workspace_roots,
                ordinary_resolve=Mock(), evidence_ingress=Mock())
            build_foo_configured_normal_control(config=c, assembly=control, material=material,
                binding=Mock(), observe_source=read_source, **kwargs)
            build_foo_configured_admission_publisher(config=c, observe_source=read_source)
            with self.assertRaisesRegex(Hold, "selection"):
                build_foo_configured_normal_control(config=c, assembly=replace(control, release_sha256="e"*64),
                    material=material, binding=Mock(), observe_source=read_source, **kwargs)
            self.assertEqual(site.call_count, 3)
            self.assertTrue(all(call == site.call_args for call in site.call_args_list))
            self.assertTrue(workspace.call_args.kwargs["root_publisher_read"])
            self.assertEqual(cp.call_args.kwargs["normal_context"]["admission_root"], c.admission_leaves)
            self.assertEqual(publisher.call_args.kwargs["admission_root"], c.admission_leaves)
            self.assertEqual(notify.call_args.kwargs["publisher_endpoint"], c.publisher_endpoint)
            self.assertIs(intake.call_args.kwargs["binding"], complete.return_value)

    def test_control_site_mounts_normal_after_existing_role_binding(self):
        from uif.stokowski_cloudflare import ordinary_foo_control_host_binding as host
        from uif.stokowski_cloudflare import ordinary_foo_control_site as site

        owner = {'path': self.path, 'sha256': digest(self.record), **{
            key: Mock() for key in ('observe_issue', 'resolve_delivery_policy_pin', 'observe_candidate',
                                    'clock', 'read_retained_plan', 'pin_retained_plan', 'observe_retained_source', 'read_terminal')}}
        assembly = Mock(schema='uif.ordinary-role-assembly/5')
        material, sources = Mock(), Mock()
        with (patch.object(host, 'load_control_host_binding', return_value=(material, sources)),
              patch.object(site, 'build_control_binding') as legacy,
              patch(MODULE + '.read_foo_normal_owner_configuration', return_value=self.config) as config,
              patch(MODULE + '.build_foo_configured_normal_control') as mount):
            self.assertEqual(site.get_inputs(assembly=assembly, stop=Mock()), {'binding': legacy.return_value})
            mount.assert_not_called()
            actual = site.get_inputs(assembly=assembly, stop=Mock(), normal_owner=owner)
            self.assertEqual(actual, {'binding': mount.return_value})
            config.assert_called_once_with(self.path, digest(self.record))
            self.assertIs(mount.call_args.kwargs['observe_source'], sources.observe_source)
            self.assertIs(mount.call_args.kwargs['binding'], legacy.return_value)
            with self.assertRaisesRegex(Hold, 'ordinary_foo_control_normal_owner'):
                site.get_inputs(assembly=assembly, stop=Mock(), normal_owner=owner | {'observe_issue': 'callback'})
            self.assertEqual(mount.call_count, 1)




class FooNormalPublisherActivationTest(IsolatedAsyncioTestCase):
    async def test_uses_only_inherited_listener_and_verified_config(self):
        import os
        source, listener, loop = Mock(), Mock(), Mock()
        with (patch.dict(os.environ, {'LISTEN_PID': str(os.getpid()), 'LISTEN_FDS': '1'}),
              patch(MODULE + '.os.getresuid', return_value=(0, 0, 0)),
              patch(MODULE + '.read_foo_normal_owner_configuration') as read,
              patch(MODULE + '.build_foo_configured_admission_publisher') as build,
              patch(MODULE + '.socket.socket') as inherit,
              patch(MODULE + '.asyncio.get_running_loop', return_value=loop),
              patch(MODULE + '.serve_foo_admission_publisher', new_callable=AsyncMock) as serve):
            read.return_value.writer_barrier = None
            inherit.return_value.__enter__.return_value = listener
            await run_foo_configured_admission_publisher(configuration_path=Path('/protected/config.json'),
                                                         configuration_sha256='f'*64, observe_source=source)
            read.assert_called_once_with(Path('/protected/config.json'), 'f'*64)
            build.assert_called_once_with(config=read.return_value, observe_source=source)
            inherit.assert_called_once_with(fileno=3)
            self.assertEqual(serve.await_args.args[:2], (build.return_value, listener))
            self.assertEqual(loop.remove_signal_handler.call_count, 2)
            with patch.dict(os.environ, {'LISTEN_FDS': '2'}):
                with self.assertRaisesRegex(Hold, 'publisher_activation'):
                    await run_foo_configured_admission_publisher(configuration_path=Path('/protected/config.json'),
                                                                 configuration_sha256='f'*64, observe_source=source)
            self.assertEqual(inherit.call_count, 1)
