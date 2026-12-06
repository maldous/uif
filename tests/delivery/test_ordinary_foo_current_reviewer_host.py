from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, call, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare import ordinary_foo_current_reviewer_host as host
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint


class CurrentReviewerHostTest(TestCase):
    def setUp(self):
        self.provenance = {'schema':'fixture-only', 'role_policy_sha256':'a'*64}
        reviewer = {'authority_id':'fixture', 'deployment_sha256':'1'*64,
                    'policy_sha256':'2'*64, 'session_id':'reviewer'}
        custody = {'reviewer':reviewer, 'reviewer_uid':883, 'native_uid':1000, 'directory':'/var/lib/uif-fixture'}
        profile = {'reviewer_uid':883, 'runner_provenance_sha256':digest(self.provenance), 'model':'fixture-model'}
        self.profile = digest(profile)
        self.bootstrap = {'schema':'uif.review-profile-bootstrap/1', **custody,
                          'profile_sha256':self.profile, 'profile':profile}
        self.enrolled = {'schema':'uif.ordinary-foo-reviewer-host/1', 'profile_sha256':self.profile,
                         'custody':custody, 'runner_provenance':self.provenance,
                         'stock_codex':{'user_id':'fixture-login', 'model':'fixture-model',
                                        'plan_type':'plus', 'included_only':True}}
        self.quota_account = digest('fixture-quota-account')
        self.config = {'schema':'uif.current-reviewer-host/1', 'release_sha256':'b'*64,
                       'profile_sha256':self.profile, 'quota_account_sha256':self.quota_account,
                       'enrolled_source_sha256':digest(self.enrolled), 'profile_source_sha256':digest(self.bootstrap),
                       'guard_endpoint':{'path':'/run/fixture-current-guard/review-guard.sock', 'uid':879},
                       'timeout_seconds':30, 'enable_retirement':False}

    def _site(self, config=None, *, enrolled=None, bootstrap=None):
        material = self.config if config is None else config
        return host._site(material, digest(material), self.enrolled if enrolled is None else enrolled,
                          self.bootstrap if bootstrap is None else bootstrap)

    def test_uses_enrolled_provenance_and_independently_pinned_quota_account(self):
        reviewer = self._site()
        self.assertNotEqual(self.quota_account, digest(self.enrolled['stock_codex']['user_id']))
        self.assertEqual(reviewer['reviewer_account_sha256'], self.quota_account)
        self.assertEqual(reviewer['profile_sha256'], self.profile)
        self.assertEqual(reviewer['host_runner'].provenance('read-only'), self.provenance)
        self.assertEqual(reviewer['guard_endpoint'], OwnerEndpoint(Path(self.config['guard_endpoint']['path']), 879))
        self.assertEqual((reviewer['custody'].reviewer_uid, reviewer['custody'].native_uid), (883, 1000))
        self.assertFalse(reviewer['enable_retirement'])
        with self.assertRaisesRegex(Hold, 'runner_mode'):
            reviewer['host_runner'].provenance('write')

    def test_omitted_account_and_changed_pins_or_provenance_hold(self):
        without_quota = {k:v for k,v in self.config.items() if k != 'quota_account_sha256'}
        with self.assertRaisesRegex(Hold, 'current_reviewer_site'):
            self._site(without_quota)
        with self.assertRaises(Hold):
            self._site({**self.config, 'quota_account_sha256':''})
        with self.assertRaisesRegex(Hold, 'current_reviewer_site'):
            host._site(self.config, 'f'*64, self.enrolled, self.bootstrap)
        changed = {**self.enrolled, 'runner_provenance': {'schema':'changed'}}
        with self.assertRaisesRegex(Hold, 'current_reviewer_source'):
            self._site(enrolled=changed)
        with self.assertRaisesRegex(Hold, 'current_reviewer_runner_provenance'):
            self._site({**self.config, 'enrolled_source_sha256':digest(changed)}, enrolled=changed)
        changed = deepcopy(self.enrolled)
        changed['stock_codex']['included_only'] = False
        with self.assertRaisesRegex(Hold, 'current_reviewer_account'):
            self._site({**self.config, 'enrolled_source_sha256':digest(changed)}, enrolled=changed)

    def test_rejects_historical_and_non_guard_endpoints(self):
        for locator in (
            {'path':'/run/uif-1348-7cf1f8ae/controller/review-guard.sock', 'uid':879},
            {'path':'/run/uif-1353-review-recovery/controller/review-guard.sock', 'uid':879},
            {'path':'/run/uif1374-hosted-readonly/review/worker.sock', 'uid':879},
            {'path':'/run/uif-native-guarded-review/reviewer.sock', 'uid':879},
            {'path':'/run/fixture-current-guard/review-guard.sock', 'uid':1000},
            {'path':'/tmp/fixture-current-guard/review-guard.sock', 'uid':879},
        ):
            with self.subTest(locator=locator), self.assertRaisesRegex(Hold, 'current_reviewer_guard_endpoint'):
                self._site({**self.config, 'guard_endpoint':locator})

    def test_fixed_entry_checks_role_and_accepts_an_enrolled_guard_that_is_temporarily_down(self):
        python = SimpleNamespace(argv=['fixture-entry'], flags=SimpleNamespace(isolated=True, no_site=True),
                                 dont_write_bytecode=True)
        self.enterContext(patch.object(host, 'sys', python))
        self.enterContext(patch.dict(host.os.environ, {host._CONFIG_PIN_ENV:digest(self.config)}))
        uid = self.enterContext(patch.object(host.os, 'getresuid', return_value=(883,)*3))
        self.enterContext(patch.object(host.os, 'getresgid', return_value=(883,)*3))
        records = {host._CONFIG:self.config, host._ENROLLED_SOURCE:self.enrolled, host._PROFILE_SOURCE:self.bootstrap}
        pinned = self.enterContext(patch.object(host, 'protected_record', side_effect=records.__getitem__))
        serve = self.enterContext(patch.object(host, 'run_foo_current_guarded_review', new_callable=AsyncMock))
        host.run_current_reviewer()
        self.assertEqual(pinned.call_args_list, [call(path) for path in records])
        serve.assert_awaited_once_with(**self._site())
        pinned.reset_mock()
        uid.return_value = (1000,)*3
        with self.assertRaisesRegex(Hold, 'current_reviewer_role'):
            host.run_current_reviewer()
        pinned.assert_not_called()
