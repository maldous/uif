"""No provider calls: normal continuation must keep its exact original owner."""
import json
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

from uif.handoff_store import Hold
from uif.provider_pool import ProviderRoute
from uif.stokowski_dynamic_roster import ProviderEnrollment
from uif.stokowski_foo_author_roster_site import FooAuthorSenderPorts
from uif.stokowski_foo_normal_author_owners import (
    FooNormalAuthorOwner, compose_normal_author_owners, openrouter_normal_author_owner,
)
from uif.stokowski_foo_openrouter_author_site import FooOpenRouterAuthorSender
from uif.stokowski_trial_openrouter_readback import KEY_SHA256
from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission
from uif.stokowski_trial_original import ORDINARY_FIELD


class NormalAuthorOwners(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.admission = WritableNativeAuthorAdmission('UIF', 'UIF-9',
            NS(scope=NS(key=NS(issue_id='issue', workspace_id='workspace', project_id='project')),
               scope_sha256='s', source=NS(repository='maldous/uif')),
            Path('/fixture/UIF-9'), (1, 2), ('file',), 'e'*64)
        def enrolled(provider, client, account):
            return ProviderEnrollment(provider, client, 'b'*64, account*64, KEY_SHA256,
                                      'workspace', 'project', 'maldous/uif', frozenset({'author'}))
        self.stock_enrollment = enrolled('codex', 'codex', 'c')
        self.extra_enrollment = enrolled('openrouter', 'opencode', 'd')
        def route(enrollment, model):
            return ProviderRoute(model.replace('/', '-').replace(':', '-'), enrollment.provider,
                enrollment.client, model, enrollment.client_build_sha256, enrollment.account_sha256,
                enrollment.credential_epoch_sha256, 'a'*64, enrollment.workspace_id,
                enrollment.project_id, enrollment.repository, enrollment.roles)
        self.stock_route = route(self.stock_enrollment, 'stock')
        self.route = route(self.extra_enrollment, 'vendor/model:free')
        def resolve(expected):
            return lambda admission, receipt: expected if receipt.get('route_id') == expected.route_id else None
        self.stock = NS(sender_ports=FooAuthorSenderPorts(self.stock_enrollment, Mock(), resolve(self.stock_route)),
            read_author=AsyncMock(return_value='stock-review'),
            read_author_original=AsyncMock(return_value='stock-original'),
            prepare_candidate=AsyncMock(return_value='stock-candidate'))
        self.sender = FooOpenRouterAuthorSender(self.extra_enrollment, Mock(), AsyncMock(), resolve(self.route))
        self.extra = openrouter_normal_author_owner(self.sender,
            read_author=AsyncMock(return_value='extra-review'),
            read_author_original=AsyncMock(return_value='extra-original'),
            prepare_candidate=AsyncMock(return_value='extra-candidate'), verify_provider=Mock(return_value=True))
        self.original = self.make_original(self.route)
        self.read_admission = Mock(return_value=self.admission)
        self.publication = object()
        self.patch = patch('uif.stokowski_foo_normal_author_owners.read_settlement',
                           side_effect=lambda *_: {ORDINARY_FIELD: deepcopy(self.original)})
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.senders, self.review, self.history, self.prepare, self.verify = compose_normal_author_owners(
            stock=self.stock, additional=(self.extra,), publication=self.publication,
            read_retained_admission=self.read_admission)
        self.stage = NS(issue_id='issue', scope_sha256='s', workspace=self.admission.workspace)
        self.request = NS(binding=NS(issue_id='issue', scope_sha256='s'),
                          workspace=self.admission.workspace, assert_current=AsyncMock())

    def make_original(self, route):
        intent = dict(role='author', route_id=route.route_id, client=route.client, model=route.model,
                      selected_route={**asdict(route), 'roles': sorted(route.roles)})
        return dict(disposition='complete', issue_id='issue', identifier='UIF-9', scope='s',
                    workspace=str(self.admission.workspace), intent=intent, receipt=dict(intent))

    async def test_enrolled_openrouter_dispatches_all_evidence_without_discovery(self):
        review = NS(author_settlement_json=json.dumps({ORDINARY_FIELD: self.original}))
        self.assertEqual(await self.review(self.stage, review), 'extra-review')
        self.assertEqual(await self.history(self.request), 'extra-original')
        self.assertEqual(await self.prepare(None, None, None, self.admission), 'extra-candidate')
        self.assertEqual(self.senders, (self.stock.sender_ports, self.extra.sender_ports))
        self.stock.read_author.assert_not_called()
        self.stock.read_author_original.assert_not_called()
        self.stock.prepare_candidate.assert_not_called()
        self.sender.read_qualified.assert_not_called()
        self.sender.resolve_original.assert_not_called()
        self.request.assert_current.assert_awaited()

    async def test_stock_historical_route_still_uses_stock(self):
        self.original = self.make_original(self.stock_route)
        self.assertEqual(await self.history(self.request), 'stock-original')
        self.assertEqual(await self.prepare(None, None, None, self.admission), 'stock-candidate')
        self.extra.read_author_original.assert_not_called()
        self.extra.prepare_candidate.assert_not_called()

    async def test_refusal_or_failure_never_falls_back_or_sends(self):
        self.extra.read_author_original.return_value = None
        self.assertIsNone(await self.history(self.request))
        self.extra.read_author_original.side_effect = Hold('owner-original-unavailable')
        with self.assertRaisesRegex(Hold, 'owner-original-unavailable'):
            await self.history(self.request)
        self.stock.read_author_original.assert_not_called()
        self.sender.resolve_original.assert_not_called()

    async def test_unknown_failed_and_unresolved_originals_cannot_publish(self):
        for disposition in ('failed', 'unknown', 'unresolved'):
            self.original['disposition'] = disposition
            with self.subTest(disposition=disposition), self.assertRaises(Hold):
                await self.history(self.request)
        self.extra.read_author_original.assert_not_called()
        self.stock.read_author_original.assert_not_called()

    async def test_changed_original_after_reader_and_candidate_is_held(self):
        async def changed(*_):
            self.original['receipt']['evidence'] = 'changed'
            return 'untrusted'
        self.extra.read_author_original.side_effect = changed
        with self.assertRaisesRegex(Hold, 'original_changed'):
            await self.history(self.request)
        self.original = self.make_original(self.route)
        self.extra.prepare_candidate.side_effect = changed
        with self.assertRaisesRegex(Hold, 'original_changed'):
            await self.prepare(None, None, None, self.admission)

    async def test_foreign_or_aliased_original_is_not_tried_against_stock(self):
        self.original['intent']['selected_route']['account_sha256'] = 'f'*64
        self.original['receipt'] = dict(self.original['intent'])
        with self.assertRaisesRegex(Hold, 'original_route'):
            await self.history(self.request)
        self.stock.read_author_original.assert_not_called()
        self.extra.read_author_original.assert_not_called()

    async def test_review_snapshot_cannot_select_another_owner(self):
        review = NS(author_settlement_json=json.dumps({ORDINARY_FIELD: self.make_original(self.stock_route)}))
        with self.assertRaisesRegex(Hold, 'review_original'):
            await self.review(self.stage, review)
        self.extra.read_author.assert_not_called()
        self.stock.read_author.assert_not_called()

    def test_candidate_requires_common_workspace_and_provider_specific_proof(self):
        with patch('uif.stokowski_foo_normal_author_owners.verify_existing_foo_author_provider', return_value=False):
            self.assertFalse(self.verify(self.route, self.stage, {}))
        self.extra.verify_provider.assert_not_called()
        with patch('uif.stokowski_foo_normal_author_owners.verify_existing_foo_author_provider', return_value=True):
            self.extra.verify_provider.return_value = False
            self.assertFalse(self.verify(self.route, self.stage, {}))
            self.extra.verify_provider.return_value = True
            self.assertTrue(self.verify(self.route, self.stage, {}))

    def test_missing_reader_review_role_foreign_scope_and_duplicate_rejected(self):
        bad = (replace(self.extra, prepare_candidate=None),
               replace(self.extra, sender_ports=replace(self.extra.sender_ports,
                   enrollment=replace(self.extra_enrollment, roles=frozenset({'review'})))),
               replace(self.extra, sender_ports=replace(self.extra.sender_ports,
                   enrollment=replace(self.extra_enrollment, repository='maldous/offmenu'))))
        for owner in bad:
            with self.subTest(owner=owner), self.assertRaises((Hold, ValueError)):
                compose_normal_author_owners(stock=self.stock, additional=(owner,), publication=self.publication,
                                             read_retained_admission=self.read_admission)
        with self.assertRaises(ValueError):
            compose_normal_author_owners(stock=self.stock, additional=(self.extra, self.extra),
                                         publication=self.publication, read_retained_admission=self.read_admission)

    def test_stock_defaults_preserve_exact_callbacks(self):
        senders, review, history, prepare, _ = compose_normal_author_owners(stock=self.stock,
            additional=(), publication=self.publication, read_retained_admission=self.read_admission)
        self.assertEqual(senders, (self.stock.sender_ports,))
        self.assertIs(review, self.stock.read_author)
        self.assertIs(history, self.stock.read_author_original)
        self.assertIs(prepare, self.stock.prepare_candidate)
