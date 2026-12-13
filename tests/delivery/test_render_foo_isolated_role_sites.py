from hashlib import sha256
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    'isolated_role_sites', ROOT / 'tools/delivery/render_foo_isolated_role_sites.py'
)
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


def pin(raw):
    return sha256(raw).hexdigest()


class RenderIsolatedRoleSitesTests(TestCase):
    def source(self, role):
        if role == 'native':
            return b'def build_author_ports(*args, **kwargs):\n    return None\n'
        if role == 'control':
            return b'def get_inputs(*args, **kwargs):\n    return None\n'
        if role in ('publisher','custody'):
            return b'def main(*args, **kwargs):\n    args = p.parse_args()\n\nif __name__ == "__main__":\n    main()\n'
        return b'def main(*args, **kwargs):\n    return None\n\nif __name__ == "__main__":\n    main()\n'

    def render(self, role, **extra):
        source = self.source(role)
        return M.render_service(source, pin(source), enrollment_path='/opt/uif/enrollment.json',
                                enrollment_sha256='a'*64, role=role, **extra)

    def test_native_binds_only_the_pinned_isolated_launch(self):
        rendered = self.render('native', profile_path='/opt/uif/profile.json', profile_sha256='b'*64)
        launch, custody = Mock(), Mock()
        selected = Mock()
        launch.native.return_value = selected
        module = ModuleType('uif.stokowski_foo_isolation_site')
        module.bind_isolated_role = Mock(return_value=(launch, custody))
        with patch.dict(sys.modules, {'uif.stokowski_foo_isolation_site': module}):
            scope = {}
            exec(rendered, scope)
            composition = SimpleNamespace()
            result = scope['build_author_ports'](composition=composition, orchestration='orchestration',
                                                 publication='publication')
        self.assertIs(result, selected.build_author_ports.return_value)
        module.bind_isolated_role.assert_called_once_with(Path('/opt/uif/enrollment.json'), 'a'*64, 'native')
        launch.native.assert_called_once_with(profile_path=Path('/opt/uif/profile.json'), profile_sha256='b'*64,
                                              read_custody=custody)
        self.assertIs(composition._foo_configured_normal_launcher, selected)
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            scope['build_author_ports'](composition=composition, orchestration='orchestration', publication='publication')

    def test_service_roles_have_fixed_entrypoint_dispatch(self):
        for role, method in (('probe', 'probe'), ('source', 'writer'),
                             ('publisher', 'writer'), ('custody', 'writer')):
            with self.subTest(role=role):
                rendered = self.render(role)
                launch = Mock()
                module = ModuleType('uif.stokowski_foo_isolation_site')
                module.bind_isolated_role = Mock(return_value=(launch, Mock()))
                with patch.dict(sys.modules, {'uif.stokowski_foo_isolation_site': module}):
                    scope = {}
                    exec(rendered, scope)
                    self.assertIs(scope['main'](),
                                  getattr(launch, method).return_value)
                module.bind_isolated_role.assert_called_once_with(Path('/opt/uif/enrollment.json'), 'a'*64, role)

    def test_refuses_changed_preimage_unknown_role_or_untrusted_paths(self):
        source = self.source('native')
        with self.assertRaises(ValueError):
            M.render(source + b'# drift', pin(source), enrollment_path='/opt/uif/e',
                     enrollment_sha256='a'*64, role='native', profile_path='/opt/uif/p', profile_sha256='b'*64)
        with self.assertRaises(ValueError):
            M.render_service(source, pin(source), enrollment_path='/opt/uif/e', enrollment_sha256='a'*64,
                     role='other', profile_path='/opt/uif/p', profile_sha256='b'*64)
        with self.assertRaises(ValueError):
            M.render(source, pin(source), enrollment_path='../bad', enrollment_sha256='a'*64,
                     role='native', profile_path='/opt/uif/p', profile_sha256='b'*64)

    def test_readable_author_site_is_a_pinned_preimage_when_available(self):
        path = Path('/opt/uif-stokowski/uif1359-local-maintenance-7d054c2/ordinary_author_runtime_site.normal-v1.py')
        if not path.is_file():
            self.skipTest('requires readable author-site preimage')
        raw = path.read_bytes()
        rendered = M.render_service(raw, pin(raw), enrollment_path='/opt/uif/enrollment.json',
                            enrollment_sha256='a'*64, role='native',
                            profile_path='/opt/uif/profile.json', profile_sha256='b'*64)
        self.assertIn(b'bind_isolated_role', rendered)

    def test_real_candidate_service_entries_are_pinned_when_readable(self):
        entries = {
            'probe': ROOT / 'tools/delivery/run_foo_probe_owner.py',
            'source': ROOT / 'tools/delivery/run_foo_normal_source_owner.py',
            'publisher': ROOT / 'tools/delivery/run_foo_normal_socket_owner.py',
            'custody': ROOT / 'tools/delivery/run_foo_normal_socket_owner.py',
            'control': ROOT / 'src/uif/stokowski_cloudflare/ordinary_foo_control_site.py',
        }
        for role, path in entries.items():
            with self.subTest(role=role):
                raw = path.read_bytes()
                rendered = M.render_service(raw, pin(raw), enrollment_path='/opt/uif/enrollment.json',
                                            enrollment_sha256='a'*64, role=role)
                self.assertIn(b'bind_isolated_role', rendered)

    def test_wrong_socket_role_refuses_before_effect(self):
        for role, other in (('publisher','custody'),('custody','publisher')):
            scope = {'p':SimpleNamespace(parse_args=lambda:SimpleNamespace(role=other))}
            exec(self.render(role), scope)
            with self.assertRaisesRegex(ValueError,'Wrong isolated socket role'):
                scope['_isolated_real_main']()
