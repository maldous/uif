from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from uif.stokowski_cloudflare import ordinary_foo_review_controller_host as controller


class HistoricalReviewEntryTest(unittest.TestCase):
    def test_archive_selector_is_not_exposed_as_a_controller_argument(self):
        source = Path(__file__).resolve().parents[2] / 'tools/delivery/foo_historical_review_entry.py'
        spec = spec_from_file_location('historical_review_entry_for_test', source)
        entry = module_from_spec(spec)
        spec.loader.exec_module(entry)
        archived = Path('/opt/uif-stokowski/uif1313-normal-verified/foo_historical_review_entry.py')

        def run():
            self.assertEqual(sys.argv, [str(archived)])

        with patch.object(Path, 'resolve', return_value=archived), \
             patch.object(sys, 'argv', [str(archived), 'controller']), \
             patch.object(sys, 'path', sys.path.copy()), \
             patch.object(controller, 'run_historical_recovery_controller', side_effect=run) as call:
            entry.main(['controller'])
            call.assert_called_once_with()
