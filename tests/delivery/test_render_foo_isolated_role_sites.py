from hashlib import sha256
import importlib.util
from pathlib import Path
import sys
import subprocess
import shutil
from tempfile import TemporaryDirectory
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
            return (b'import sys\nfrom pathlib import Path\n'
                    b'__file__ = "/opt/uif/tools/delivery/entry.py"\n'
                    b'sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))\n'
                    b'def main(*args, **kwargs):\n    args = p.parse_args()\n\nif __name__ == "__main__":\n    main()\n')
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
                with patch.dict(sys.modules, {'uif.stokowski_foo_isolation_site': module}), \
                        patch.object(sys, 'path', sys.path.copy()):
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
            module = ModuleType('uif.stokowski_foo_isolation_site')
            module.bind_isolated_role = Mock()
            with patch.object(sys, 'path', sys.path.copy()), \
                    patch.dict(sys.modules, {'uif.stokowski_foo_isolation_site': module}):
                exec(self.render(role), scope)
            with self.assertRaisesRegex(ValueError,'Wrong isolated socket role'):
                scope['_isolated_real_main']()

    def test_socket_import_root_refuses_unexpected_preimages(self):
        original = b'sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))'
        for role in ('custody', 'publisher'):
            raw = self.source(role)
            for changed in (raw.replace(original, b''),
                            raw.replace(original, original.replace(b'.parent /', b'.parents[2] /')),
                            raw.replace(original, original + b'\n' + original),
                            raw.replace(original, b'if True:\n    ' + original)):
                with self.subTest(role=role, changed=changed), self.assertRaisesRegex(
                        ValueError, 'socket import root'):
                    M.render_service(changed, pin(changed), enrollment_path='/opt/uif/e',
                                     enrollment_sha256='a'*64, role=role)

    def test_control_binding_is_imported_only_when_get_inputs_is_called(self):
        scope = {}
        exec(self.render('control'), scope)
        self.assertNotIn('_BindIsolated', scope)
        launch = Mock()
        module = ModuleType('uif.stokowski_foo_isolation_site')
        module.bind_isolated_role = Mock(return_value=(launch, Mock()))
        with patch.dict(sys.modules, {'uif.stokowski_foo_isolation_site': module}):
            self.assertIs(scope['get_inputs'](assembly='assembly', stop='stop'),
                          launch.writer.return_value)
        module.bind_isolated_role.assert_called_once_with(
            Path('/opt/uif/enrollment.json'), 'a'*64, 'control')
        launch.writer.assert_called_once_with(scope['_RealGetInputs'], assembly='assembly', stop='stop')

    def test_roles_import_rendered_control_in_clean_directional_source_copies(self):
        entries = {
            'probe': 'run_foo_probe_owner.py', 'installer': 'run_foo_install_owner.py',
            'source': 'run_foo_normal_source_owner.py',
            'custody': 'run_foo_normal_socket_owner.py',
            'publisher': 'run_foo_normal_socket_owner.py',
        }
        originals = {role:(ROOT / 'tools/delivery' / leaf).read_bytes()
                     for role,leaf in entries.items()}
        control_relative = 'uif/stokowski_cloudflare/ordinary_foo_control_site.py'
        control = (ROOT / 'src' / control_relative).read_bytes()
        with TemporaryDirectory() as temporary:
            for direction in ('forward', 'inverse'):
                root = Path(temporary) / direction
                delivery = root / 'tools/delivery'
                delivery.mkdir(parents=True)
                shutil.copytree(ROOT / 'src', root / 'src',
                                ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
                (root / 'src' / control_relative).write_bytes(M.render_service(
                    control, pin(control), enrollment_path='/opt/uif/enrollment.json',
                    enrollment_sha256='a'*64, role='control'))
                for role,raw in originals.items():
                    entry = delivery / (role + '.py')
                    entry.write_bytes(raw if role == 'installer' else M.render_service(raw, pin(raw),
                        enrollment_path='/opt/uif/enrollment.json',
                        enrollment_sha256='a'*64, role=role))
                    result = subprocess.run([sys.executable, '-I', '-B', '-S', '-c',
                        'import sys, runpy; assert "uif" not in sys.modules; '
                        'scope = runpy.run_path(sys.argv[1]); '
                        'import uif.stokowski_foo_isolation_site as site; '
                        'from pathlib import Path; '
                        'assert Path(site.__file__) == Path(sys.argv[2])/"src/uif/stokowski_foo_isolation_site.py"; '
                        'import uif.stokowski_cloudflare.ordinary_foo_control_site as control; '
                        'assert Path(control.__file__) == Path(sys.argv[2])/"src/uif/stokowski_cloudflare/ordinary_foo_control_site.py"; '
                        'assert "_BindIsolated" not in vars(control); '
                        'assert callable(control.get_inputs); '
                        'assert callable(scope["main"])', str(entry), str(root)],
                        cwd=temporary, capture_output=True, text=True, timeout=30)
                    self.assertEqual(result.returncode, 0, f'{direction}/{role}: {result.stderr}')
        for role,leaf in entries.items():
            self.assertEqual((ROOT / 'tools/delivery' / leaf).read_bytes(), originals[role])
