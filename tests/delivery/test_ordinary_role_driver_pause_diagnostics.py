import json
import unittest
from unittest.mock import patch

from uif.handoff_store import Hold
from uif.stokowski_cloudflare import ordinary_role_driver as driver


class PauseDiagnosticTest(unittest.TestCase):
    def test_pause_receiver_refusals_are_static_listener_reasons(self):
        reasons = (
            'observer_reentrant_workspace_read',
            'foo_isolation_pause_changed',
            'foo_isolation_pause_owner',
            'foo_isolation_resume_changed',
            'foo_isolation_resume_disconnected',
            'foo_isolation_resume_loop',
            'foo_isolation_resume_request',
            'foo_isolation_resume_size',
        )
        records = []
        with patch.object(driver._LOG, 'info',
                          side_effect=lambda _format, raw: records.append(json.loads(raw))):
            for reason in reasons:
                self.assertEqual(driver._listener_refusal_reason(Hold(reason)), reason)
                driver._listener_context(lane='workspace-read', outcome='hold',
                                         reason=reason, started=0)
        self.assertEqual([record['reason'] for record in records], list(reasons))
        self.assertTrue(all(record['kind'] == 'workspace-read' for record in records))

    def test_unknown_hold_stays_at_the_shared_redacted_reason(self):
        self.assertEqual(driver._listener_refusal_reason(Hold('credential=secret')),
                         'ordinary_listener_hold')
