import unittest

import catalog
from test_catalog import CatalogTest as _Fixture
from search import search


class SearchTest(unittest.TestCase):
    setUp = _Fixture.setUp
    put = _Fixture.put

    def test_only_current_selected_sources(self):
        self.put('README.md', '# Overview\nSelected example')
        self.put('docs/archive/inactive.md', '# Selected example')
        self.put(catalog.MAP, catalog.render(*catalog.collect(self.root)))
        catalog.git(self.root, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    'commit', '-qm', 'fixture')
        result = search(self.root, 'selected example')
        self.assertEqual(result['read_first']['path'], 'AGENTS.md')
        self.assertEqual([m['path'] for m in result['matches']], ['README.md'])
        self.assertEqual(result['matches'][0]['line'], 2)
        self.assertFalse(search(self.root, 'no such entry')['matches'])
        with self.assertRaises(ValueError):
            search(self.root, ' ')
        (self.root / 'README.md').write_text('# Changed')
        import subprocess
        with self.assertRaises(subprocess.CalledProcessError):
            search(self.root, 'Changed')


del _Fixture
