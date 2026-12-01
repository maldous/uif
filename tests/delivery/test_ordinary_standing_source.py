from dataclasses import asdict
from pathlib import Path
import unittest
from unittest.mock import patch

from uif.effect_authority import SourcePin
from uif.handoff_store import Hold
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from uif.stokowski_cloudflare.ordinary_standing_source import (
    SourceAuthority, bind_standing_source_selector,
)


class OrdinaryStandingSourceTest(unittest.TestCase):
    def setUp(self):
        self.first = SourcePin('maldous/uif', 'develop', 'a' * 40, 'a' * 40, 'b' * 40)
        self.second = SourcePin('maldous/uif', 'develop', 'c' * 40, 'c' * 40, 'd' * 40)
        self.authorities = {'uif': SourceAuthority('maldous/uif')}

    @staticmethod
    def _record(project, source):
        return {'schema': 'uif.ordinary-standing-source/1', 'project': project,
                'source': asdict(source)}

    @staticmethod
    def _observed(source):
        return CurrentOrdinarySource(source, source.base, Path('/sealed/' + source.base), 'e' * 64)

    def test_reads_current_record_for_each_selection_without_source_input(self):
        with patch('uif.stokowski_cloudflare.ordinary_standing_source._root',
                   return_value=Path('/protected/sources')), \
             patch('uif.stokowski_cloudflare.ordinary_standing_source.protected_record',
                   side_effect=[self._record('uif', self.first), self._record('uif', self.second)]):
            selector = bind_standing_source_selector(source_root=Path('/ignored'),
                authorities=self.authorities, observe_source=self._observed)
            self.assertEqual(selector('uif').source, self.first)
            self.assertEqual(selector('uif').source, self.second)

    def test_rejects_record_repository_drift_before_native_observation(self):
        wrong = SourcePin('maldous/offmenu', 'develop', 'a' * 40, 'a' * 40, 'b' * 40)
        calls = []
        with patch('uif.stokowski_cloudflare.ordinary_standing_source._root',
                   return_value=Path('/protected/sources')), \
             patch('uif.stokowski_cloudflare.ordinary_standing_source.protected_record',
                   return_value=self._record('uif', wrong)):
            selector = bind_standing_source_selector(source_root=Path('/ignored'),
                authorities=self.authorities, observe_source=lambda value: calls.append(value))
            with self.assertRaisesRegex(Hold, 'ordinary_standing_source_record'):
                selector('uif')
        self.assertEqual(calls, [])

    def test_rejects_native_result_for_a_different_current_source(self):
        with patch('uif.stokowski_cloudflare.ordinary_standing_source._root',
                   return_value=Path('/protected/sources')), \
             patch('uif.stokowski_cloudflare.ordinary_standing_source.protected_record',
                   return_value=self._record('uif', self.first)):
            selector = bind_standing_source_selector(source_root=Path('/ignored'),
                authorities=self.authorities, observe_source=lambda _source: self._observed(self.second))
            with self.assertRaisesRegex(Hold, 'ordinary_standing_source_native_mismatch'):
                selector('uif')

    def test_never_accepts_a_caller_supplied_repository_or_project(self):
        with patch('uif.stokowski_cloudflare.ordinary_standing_source._root',
                   return_value=Path('/protected/sources')):
            selector = bind_standing_source_selector(source_root=Path('/ignored'),
                authorities=self.authorities, observe_source=self._observed)
            with self.assertRaisesRegex(Hold, 'ordinary_standing_source_project'):
                selector('offmenu')
