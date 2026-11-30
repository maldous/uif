"""Read-only native issue scope qualification with a stand-in native module."""

import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from uif.effect_authority import Scope
from uif.handoff_store import Hold
from uif.linear_scope import native_scope_sha256
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.native_scope_readback import NativeScopeReadback


class NativeScopeReadbackTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        key = LinearKey('00000000-0000-0000-0000-000000000001',
                        '00000000-0000-0000-0000-000000000002',
                        '00000000-0000-0000-0000-000000000003')
        self.issue = SimpleNamespace(id=key.issue_id, identifier='UIF-123',
                                     title='Résumé', description='Private native text\n')
        self.fetch = AsyncMock(return_value=self.issue)
        self.native = Mock(side_effect=lambda issue: native_scope_sha256(vars(issue)))
        package = ModuleType('stokowski')
        publication = ModuleType('stokowski.publication')
        publication.scope = self.native
        self.enterContext(patch.dict(sys.modules, {'stokowski': package,
                                                   'stokowski.publication': publication}))
        self.reader = NativeScopeReadback(Scope('repo', key), 'UIF-123', 'uif', self.fetch)

    async def test_reads_once_and_only_returns_redacted_scope(self):
        observed = await self.reader()
        self.fetch.assert_awaited_once_with(self.issue.id, 'uif')
        self.native.assert_called_once_with(self.issue)
        self.assertEqual(observed, {'issue_id': self.issue.id, 'identifier': 'UIF-123',
                                    'scope_sha256': native_scope_sha256(vars(self.issue))})

    async def test_missing_or_wrong_issue_does_not_hash(self):
        for issue in (None, SimpleNamespace(id=self.issue.id, identifier='UIF-124'),
                      SimpleNamespace(id='wrong-id', identifier='UIF-123')):
            with self.subTest(issue=issue):
                self.fetch.return_value = issue
                with self.assertRaisesRegex(Hold, 'native_scope_issue_mismatch'):
                    await self.reader()
        self.native.assert_not_called()

    async def test_malformed_native_digest_is_rejected(self):
        self.native.side_effect = None
        self.native.return_value = 'not-a-sha'
        with self.assertRaisesRegex(Hold, 'shared_authority_digest'):
            await self.reader()

    async def test_callers_cannot_supply_a_different_issue(self):
        with self.assertRaises(TypeError):
            await self.reader('UIF-124')
        self.fetch.assert_not_called()

    async def test_invalid_project_cannot_be_bound(self):
        with self.assertRaisesRegex(Hold, 'native_scope_binding'):
            NativeScopeReadback(self.reader.scope, 'UIF-123', '../foreign', self.fetch)
        self.fetch.assert_not_called()
