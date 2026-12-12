import importlib.util
from pathlib import Path
from unittest import TestCase

from uif.handoff_store import Hold
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration

_PATH = Path(__file__).resolve().parents[2] / 'tools/delivery/render_foo_admission_publisher_units.py'
_SPEC = importlib.util.spec_from_file_location('publisher_unit_render', _PATH)
M = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(M)


class PublisherUnitRenderTest(TestCase):
    def inputs(self):
        config = FooNormalOwnerConfiguration('a'*64, 'b'*64, *(Path('/protected') / slot for slot in
            ('workspace', 'heads', 'records', 'stage-policy', 'leaves', 'journal')),
            OwnerEndpoint(Path('/run/uif-normal-test/publisher.sock'), 0),
            OwnerEndpoint(Path('/run/uif-normal-test/control.sock'), 983),
            OwnerEndpoint(Path('/run/uif-normal-test/native.sock'), 1000), 'control.service')
        return dict(config=config, configuration_path=Path('/protected/owner.json'),
                    configuration_sha256='c'*64, interpreter=Path('/usr/bin/python3'),
                    entry_path=Path('/protected/publisher-entry.py'), site_path=Path('/protected/site.py'),
                    site_sha256='d'*64)

    def test_pair_selects_shared_record_and_protected_source(self):
        inputs = self.inputs()
        assets = M.render(**inputs)
        socket = assets['uif-normal-admission-publisher.socket']
        service = assets['uif-normal-admission-publisher.service']
        compile(assets['publisher-entry.py'], 'publisher-entry.py', 'exec')
        self.assertIn(b'SocketUser=983\nSocketGroup=0\nSocketMode=0600\n', socket)
        self.assertIn(b'Accept=no', socket)
        self.assertIn(b'ListenStream=' + str(inputs['config'].publisher_endpoint.path).encode(), socket)
        self.assertIn(b'--configuration /protected/owner.json --configuration-sha256 ' + b'c'*64, service)
        self.assertIn(b'--site /protected/site.py --site-sha256 ' + b'd'*64, service)
        self.assertNotIn(b'\n[Install]', socket + service)

    def test_rejects_ambiguous_unit_paths(self):
        for path in (Path('/protected/../other.py'), Path('/protected/bad name.py'), Path('/protected/%n')):
            with self.subTest(path=path), self.assertRaises(Hold):
                M.render(**(self.inputs() | {'site_path': path}))
