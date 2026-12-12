from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from render_foo_normal_control_site import render
from uif.handoff_store import Hold
from uif.stokowski_cloudflare import ordinary_foo_control_site


class RenderNormalControlSiteTest(TestCase):
    def test_fixed_inputs_are_forwarded_without_running_at_import(self):
        path = Path('/protected/config')
        originals = Path('/protected/source-originals')
        with patch.object(ordinary_foo_control_site, 'get_inputs') as loader:
            namespace = {}
            exec(compile(render(configuration_path=path, configuration_sha256='a' * 64,
                                retained_source_records=originals), 'control-site.py', 'exec'), namespace)
            loader.assert_not_called()
            assembly, stop = Mock(), Mock()
            self.assertIs(namespace['get_inputs'](assembly=assembly, stop=stop), loader.return_value)
            args = loader.call_args.kwargs
            self.assertIs(args['assembly'], assembly)
            self.assertIs(args['stop'], stop)
            self.assertEqual(args['normal_owner']['path'], path)
            self.assertEqual(args['normal_owner']['sha256'], 'a' * 64)
            self.assertEqual(args['normal_owner']['retained_source_records'], originals)
            self.assertTrue(callable(args['normal_owner']['clock']))

    def test_rejects_relative_retained_custody(self):
        with self.assertRaisesRegex(Hold, 'foo_control_site_path'):
            render(configuration_path=Path('/protected/config'), configuration_sha256='a' * 64,
                   retained_source_records=Path('relative'))
