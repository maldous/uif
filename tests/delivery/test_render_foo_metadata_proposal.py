"""Synthetic owner exports against the production metadata and refill contracts."""
from copy import deepcopy
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import test_stokowski_foo_plan_adoption as adoption
import test_stokowski_foo_publication_completion as publication
from uif.effect_authority import AuthorityIdentity, Completion, ReleaseReceipt, ReleaseRequest, transition_request_sha256
from uif.handoff_store import Hold, digest, decode, wire
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinaryIssue, CurrentOrdinarySource
from uif.stokowski_cloudflare.ordinary_control_inputs import _plan
from uif.stokowski_foo_expired_plan import _rotation
from uif.stokowski_foo_publication_completion import publication_completion
from uif.stokowski_foo_refill import ReleasedPublication, RefillSourceReceipt
from uif.stokowski_normal_delivery_transport import continuation_document

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/delivery'))
from adopt_foo_metadata_approval import _decision_records
from render_foo_metadata_proposal import render_metadata_proposal
from render_foo_prelaunch_plan import ReviewedIssueScope


def checkout_row(checkout):
    return asdict(checkout) | {'bundle': str(checkout.bundle)}


class MetadataProposal(IsolatedAsyncioTestCase):
    put_approval = adoption.Adoption.put_approval
    read = adoption.Adoption.read
    publish = adoption.Adoption.publish

    def setUp(self):
        adoption.Adoption.setUp(self)

        async def inline(fn, *args, **kwargs):
            return fn(*args, **kwargs)

        self.enterContext(patch('asyncio.to_thread', inline))
        fixture = self.fixture
        self.kw = dict(ordinary=deepcopy(fixture.envelope['entries'][0]['ordinary']),
            approved_paths=['src/owned.py'], checkout=fixture.source(), now=1000,
            issue=CurrentOrdinaryIssue('UIF', fixture.assignment.scope, 'UIF-42',
                fixture.hint.scope_sha256, True, 'claim_absent', 4, fixture.installation),
            release_sha256=self.config.release_sha256, request_id='delivery-original',
            stage_attempts=[['investigate', 'native-attempt'],
                ['independent-review', 'review-attempt'], ['publish', 'publish-attempt']],
            allow_uploads=False, plan_records=str(self.config.plan_records),
            incumbent_heads=dict(plan=None, stage=None),
            predecessor=dict(schema='uif.ordinary-standing-source/1', project='UIF',
                             source=asdict(fixture.assignment.source)))

    def render(self, **changes):
        return render_metadata_proposal(**(self.kw | changes))

    async def test_exact_deterministic_pair_consumed_by_enrolled_adopter(self):
        before = deepcopy(self.kw)
        out = self.render()
        self.assertEqual(out, self.render())
        self.assertEqual(before, self.kw)
        self.assertFalse(out['effects'])
        self.assertEqual('candidate', out['disposition'])
        self.assertEqual(decode(wire(self.fixture.envelope)), out['policies']['plan']['owner_fields']['policy'])
        first = out['first_standing_source']['owner_fields']
        self.assertEqual(digest(self.fixture.envelope), first['selection']['writable'])
        self.assertNotIn('schema', first)
        self.assertEqual(2000, out['valid_until'])
        for kind, root in (('plan', self.plan_root), ('stage', self.stage_root)):
            candidate = out['policies'][kind]
            self.files[root / candidate['name']] = wire(
                dict(schema=candidate['required_owner_schema'], **candidate['owner_fields']))
        self.assertIsNone(await self.adopt(None, self.fixture.hint))
        head_dirs = {'plan': self.config.plan_heads, 'stage': self.config.stage_policies}
        records = {'plan': self.config.plan_records, 'stage': self.config.stage_policies}
        retained = {}
        for kind in head_dirs:
            head = self.files[head_dirs[kind] / out['protected_outputs'][kind+'_head']]
            policy = self.files[records[kind] / out['protected_outputs'][kind+'_record']]
            retained[kind] = {'head': head.decode(), 'policy': policy.decode()}
        retained['plan']['checkout'] = checkout_row(self.kw['checkout'])
        existing = self.render(incumbent_heads=retained)
        self.assertEqual('existing-pair', existing['disposition'])
        self.assertEqual(dict(plan='identical', stage='identical'), existing['incumbent_status'])
        replay = dict(self.files)
        self.assertIsNone(await self.adopt(None, self.fixture.hint))
        self.assertEqual(replay, self.files)
        alternate = self.render(incumbent_heads=retained | {'plan': None})
        self.assertEqual(dict(plan='absent', stage='identical'), alternate['incumbent_status'])
        self.assertEqual('candidate', alternate['disposition'])

    def test_expired_equal_boundary_and_changed_live_inputs_hold(self):
        for change in (dict(now=2000), dict(issue=replace(self.kw['issue'], eligible=False)),
                dict(issue=replace(self.kw['issue'], claim_disposition='claimed')),
                dict(checkout=replace(self.kw['checkout'], current_develop='f'*40))):
            with self.subTest(change=change), self.assertRaises(Hold):
                self.render(**change)

    def test_reviewed_scope_can_render_while_admission_is_closed(self):
        issue = asdict(self.kw['issue'])
        del issue['eligible'], issue['claim_disposition']
        issue['scope'] = self.kw['issue'].scope
        candidate = self.render(issue=ReviewedIssueScope(**issue))
        self.assertEqual(candidate['policies'], self.render()['policies'])
        self.assertFalse(candidate['effects'])
        self.assertEqual('candidate', candidate['disposition'])

    def incumbent(self, kind, policy=None, **head_changes):
        if policy is None:
            policy = self.render()['policies'][kind]['owner_fields']['policy']
        issue = self.kw['issue']
        pin = digest(policy)
        head = dict(schema=self.render()['protected_outputs'][kind+'_head_schema'],
                    installation_sha256=issue.installation_sha256, issue_id=issue.scope.key.issue_id,
                    scope_sha256=issue.scope_sha256, policy_sha256=pin)
        if kind == 'plan':
            head['policy_path'] = str(self.config.plan_records / ('policy-'+pin+'.json'))
        result = dict(head=wire(head | head_changes).decode(), policy=wire(policy).decode())
        if kind == 'plan':
            result['checkout'] = checkout_row(self.kw['checkout'])
        return result

    def test_full_incumbents_hold_malformed_rows_and_nonidentical_bytes(self):
        for change in ({'schema': 'wrong'}, {'installation_sha256': 'b'*64},
                {'policy_path': '/wrong/policy.json'}, {'policy_sha256': '1'*64},
                {'issue_id': 'not-the-observed-issue'}, {'extra': True}):
            with self.subTest(change=change), self.assertRaises(Hold):
                self.render(incumbent_heads=dict(plan=self.incumbent('plan', **change), stage=None))
        malformed = self.incumbent('stage')
        malformed['policy'] = '{'
        with self.assertRaises(Hold):
            self.render(incumbent_heads=dict(plan=None, stage=malformed))
        stage = self.incumbent('stage')
        stage['head'] += '\n'
        result = self.render(incumbent_heads=dict(plan=None, stage=stage))
        self.assertEqual(['stage'], result['conflicting_heads'])
        self.assertIsNone(result['first_standing_source'])

    def test_byte_identical_stage_and_conflicting_stage_only_or_pair(self):
        candidate = self.render()
        old_stage = deepcopy(candidate['policies']['stage']['owner_fields']['policy'])
        old_stage['entries'][0]['request_id'] = 'different-original'
        stage = self.incumbent('stage', old_stage)
        for plan, expected in ((None, ['stage']), (self.incumbent('plan'), ['stage'])):
            with self.subTest(plan=plan):
                out = self.render(incumbent_heads=dict(plan=plan, stage=stage))
                self.assertEqual('existing-refresh-owner-required', out['disposition'])
                self.assertEqual(expected, out['conflicting_heads'])
        old_stage['entries'][0]['author_grant_sha256'] = 'b'*64
        stage = self.incumbent('stage', old_stage)
        out = self.render(incumbent_heads=dict(plan=self.incumbent('plan'), stage=stage))
        self.assertEqual(['plan', 'stage'], out['conflicting_heads'])

    def expired_heads(self, prior_scope=None):
        original = deepcopy(self.kw['ordinary'])
        original['grant']['valid_until'] = 999
        old_policy = deepcopy(self.fixture.envelope)
        old_plan = replace(self.fixture.approved, grant=_plan(original).grant)
        if prior_scope is not None:
            original['plan']['attempt']['scope_sha256'] = prior_scope
            checkout = old_plan.checkout
            attempt = replace(checkout.plan.attempt, scope_sha256=prior_scope)
            checkout = replace(checkout, plan=replace(checkout.plan, attempt=attempt))
            pin = digest(checkout.preimage())
            old_plan = replace(old_plan, checkout=replace(checkout, approved_workspace_sha256=pin))
            original['approved_workspace_sha256'] = pin
        old_policy['entries'][0].update(ordinary=original, decision_sha256=digest(old_plan.proof()))
        old_stage = deepcopy(self.stage)
        old_stage['entries'][0]['author_grant_sha256'] = digest(old_plan.grant.body()['grant'])
        scope = prior_scope or self.kw['issue'].scope_sha256
        old_stage['entries'][0]['scope_sha256'] = scope
        return dict(plan=self.incumbent('plan', old_policy, scope_sha256=scope),
                    stage=self.incumbent('stage', old_stage, scope_sha256=scope))

    def test_expired_incumbent_preserved_for_refresh_owner(self):
        heads = self.expired_heads()
        before = deepcopy(heads)
        out = self.render(incumbent_heads=heads)
        self.assertEqual('existing-refresh-owner-required', out['disposition'])
        self.assertEqual(['plan', 'stage'], out['conflicting_heads'])
        self.assertTrue(out['incumbent_plan_expired'])
        self.assertIsNone(out['first_standing_source'])
        self.assertNotIn('expired_rotation', out)
        self.assertEqual(before, heads)

    def rotation_review(self, heads):
        return dict(prior_plan_head_sha256=sha256(heads['plan']['head'].encode()).hexdigest(),
                    prior_stage_head_sha256=sha256(heads['stage']['head'].encode()).hexdigest(),
                    prior_valid_until=999, valid_until=1500)

    def test_exact_expired_changed_scope_pair_yields_detached_owner_inputs(self):
        heads = self.expired_heads('7'*64)
        review = self.rotation_review(heads)
        before = deepcopy((heads, review))
        default = self.render(incumbent_heads=heads)
        self.assertEqual('existing-refresh-owner-required', default['disposition'])
        self.assertIsNone(default['first_standing_source'])
        out = self.render(incumbent_heads=heads, expired_rotation=review, now=999)
        self.assertEqual('expired-rotation-owner-required', out['disposition'])
        self.assertFalse(out['effects'])
        self.assertEqual(['plan', 'stage'], out['conflicting_heads'])
        self.assertEqual(before, (heads, review))
        self.assertEqual(default['policies'], out['policies'])
        metadata_pin = 'a'*64
        records = dict(out['policies'], first_standing_source=out['first_standing_source'])
        decision = dict(schema='uif.foo-source-metadata-approval/1', metadata_sha256=metadata_pin,
            **{key: dict(schema=row['required_owner_schema'], **row['owner_fields'])
               for key, row in records.items()})
        name, hint, source, expiry, plan, stage, first = _decision_records(
            decision, config=self.config, metadata_pin=metadata_pin)
        rotation = out['expired_rotation']
        self.assertNotIn('schema', rotation['owner_fields'])
        approved_rotation = dict(schema=rotation['required_owner_schema'], **rotation['owner_fields'])
        record, prior_heads, pair = _rotation(self.config, hint, approved_rotation)
        self.assertEqual(approved_rotation, record)
        self.assertEqual('rotation-' + plan['subject_sha256'] + '.json', rotation['name'])
        self.assertEqual('approved-' + plan['subject_sha256'] + '.json', name)
        self.assertEqual((review['prior_plan_head_sha256'], review['prior_stage_head_sha256']), prior_heads)
        self.assertEqual((plan['approved_policy_sha256'], stage['approved_policy_sha256']), pair)
        self.assertEqual(digest(self.kw['predecessor']), first['predecessor_sha256'])
        self.assertEqual(self.kw['checkout'].source, source)
        self.assertEqual(2000, expiry)
        later = self.render(incumbent_heads=heads, expired_rotation=review | {'valid_until': 2001})
        self.assertEqual(2001, later['expired_rotation']['owner_fields']['valid_until'])
        self.assertEqual(expiry, later['valid_until'])

    def test_expired_rotation_rejects_unverified_preimages_and_windows(self):
        heads = self.expired_heads('7'*64)
        review = self.rotation_review(heads)
        for changes in (dict(expired_rotation=review | {'prior_plan_head_sha256': 'f'*64}),
                dict(expired_rotation=review | {'prior_stage_head_sha256': 'f'*64}),
                dict(expired_rotation=review | {'prior_valid_until': 998}),
                dict(expired_rotation=review | {'valid_until': 999}),
                dict(expired_rotation=review | {'valid_until': 1500.0}),
                dict(now=998), dict(now=1500),
                dict(incumbent_heads=self.expired_heads()),
                dict(incumbent_heads=heads | {'stage': None}),
                dict(predecessor=None, refill_evidence={})):
            with self.subTest(changes=tuple(changes)), self.assertRaises(Hold):
                self.render(**(dict(incumbent_heads=heads, expired_rotation=review) | changes))
        noncanonical = deepcopy(heads)
        noncanonical['stage']['head'] += '\n'
        with self.assertRaisesRegex(Hold, 'proposal_rotation_head'):
            self.render(incumbent_heads=noncanonical, expired_rotation=self.rotation_review(noncanonical))

    def refill(self, *, unrelated_merge=False):
        previous = publication.PublicationCompletion()
        previous.addCleanup = self.addCleanup
        previous.setUp()
        root = Path(self.enterContext(TemporaryDirectory()))
        repo, bundle = root / 'repo', root / 'export.bundle'

        def git(*args):
            return subprocess.check_output(['/usr/bin/git', '-C', str(repo), *args],
                                           text=True, stderr=subprocess.DEVNULL).strip()

        repo.mkdir()
        git('init', '--template=', '-b', 'develop', '--object-format=sha1')
        git('config', 'user.name', 'Synthetic')
        git('config', 'user.email', 'synthetic@example.test')
        git('-c', 'commit.gpgsign=false', 'commit', '--allow-empty', '-m', 'published original')
        merge = git('rev-parse', 'HEAD')
        git('-c', 'commit.gpgsign=false', 'commit', '--allow-empty', '-m', 'current develop')
        head, tree = git('rev-parse', 'HEAD'), git('rev-parse', 'HEAD^{tree}')
        git('bundle', 'create', str(bundle), 'refs/heads/develop')
        source = replace(self.kw['checkout'].source, base=head, head=head, tree=tree)
        checkout = CurrentOrdinarySource(source, head, bundle, sha256(bundle.read_bytes()).hexdigest())
        issue = self.kw['issue']
        key = replace(issue.scope.key, issue_id='00000000-0000-4000-8000-000000000043')
        issue = replace(issue, scope=replace(issue.scope, key=key), issue_identifier='UIF-43',
                        scope_sha256='4'*64)
        original = self.fixture.approved.checkout
        assignment = replace(original.plan.attempt, source=source, scope=issue.scope,
                             scope_sha256=issue.scope_sha256)
        workspace = replace(original, plan=replace(original.plan, attempt=assignment,
                            issue_identifier=issue.issue_identifier), bundle=bundle,
                            bundle_sha256=checkout.bundle_sha256)
        retained_grant = replace(self.fixture.approved.grant, source=source, scope=issue.scope)
        ordinary = dict(plan=asdict(workspace.plan), grant=asdict(retained_grant),
            workspace_root=str(self.fixture.root), approved_workspace_sha256=digest(workspace.preimage()),
            installation_sha256=self.fixture.installation)

        proof = previous.proof
        if unrelated_merge:
            merge = 'f'*40
        previous.canonical['pr']['mergeCommit']['oid'] = merge
        previous.deployment['source_commit'] = merge
        previous.probe.update(source_commit=merge, deployment_sha256=digest(previous.deployment))
        capture = publication_completion(proof, publication_operation=previous.operation,
            canonical=previous.canonical, deployment=previous.deployment, probe=previous.probe)
        fence = proof.claim.lease.fence
        authority = AuthorityIdentity(fence.authority_id, fence.deployment_sha256, fence.policy_sha256,
                                      fence.owner_session)
        completion = Completion(fence, True, digest(capture))
        request = ReleaseRequest(authority, completion, digest({'release': asdict(completion)}))
        release = ReleaseReceipt(request.kind, request.request_id, transition_request_sha256(request), completion)
        witness = ReleasedPublication('UIF', source.repository, digest(capture), digest(asdict(release)), merge)
        receipt = RefillSourceReceipt(witness.operation, source, witness.release_sha256)
        predecessor = self.kw['predecessor']
        approval = dict(schema='uif.foo-approved-source-refresh/1',
            installation_sha256=issue.installation_sha256, operation=receipt.operation,
            release_sha256=receipt.release_sha256, predecessor_sha256=digest(predecessor), source=asdict(source))
        pointer = dict(schema='uif.ordinary-standing-source/2', project='UIF', **asdict(receipt))
        binding = proof.candidate.binding
        formation = dict(issue_id=binding.issue_id, scope_sha256=binding.scope_sha256,
                         repository=binding.repo, run=binding.run, candidate=binding.candidate)
        evidence = dict(journal=dict(schema='uif.foo-publication-journal/1', capture=capture,
            continuation=continuation_document(proof), attestation={'completion': asdict(completion)}),
            publication_original=dict(schema='uif.foo-protected-publish-probe-input/1',
                publisher_enrollment_sha256='e'*64, operation=previous.operation,
                continuation_sha256=capture['continuation_sha256'], continuation=continuation_document(proof)),
            publisher_enrollment_sha256='e'*64, canonical=previous.canonical,
            deployment_record=dict(schema='uif.foo-publication-deployment-record/1', formation=formation,
                deployment=previous.deployment, probe_sha256=digest(previous.probe)),
            probe_record=previous.probe, release_request=asdict(request), release_receipt=asdict(release),
            checkout_export=checkout_row(checkout) | {'project_root': str(repo)},
            predecessor=predecessor, refresh_approval=approval,
            refresh_intent=pointer | {'schema': 'uif.foo-source-refresh-intent/1'},
            publish_intent={'previous_sha256': digest(predecessor), 'record': pointer},
            published=deepcopy(pointer), selected=deepcopy(pointer))
        return dict(issue=issue, checkout=checkout, ordinary=ordinary, predecessor=None,
                    refill_evidence=evidence), witness

    def test_refill_validates_retained_publication_release_export_and_refresh_original(self):
        changes, witness = self.refill()
        out = self.render(**changes)
        self.assertIsNone(out['first_standing_source'])
        self.assertEqual(dict(completion_sha256=witness.completion_sha256,
            source_operation=witness.operation, release_receipt_sha256=witness.release_sha256), out['refill'])
        for missing in changes['refill_evidence']:
            evidence = deepcopy(changes['refill_evidence'])
            del evidence[missing]
            with self.subTest(missing=missing), self.assertRaises(Hold):
                self.render(**(changes | {'refill_evidence': evidence}))

    def test_refill_rejects_mismatched_originals_and_export_without_merge(self):
        changes, _ = self.refill()
        for record, field, value in (
                ('journal', 'attestation', {}),
                ('publication_original', 'operation', 'f'*32),
                ('canonical', 'pr', {}),
                ('deployment_record', 'probe_sha256', 'f'*64),
                ('probe_record', 'receipt_sha256', 'f'*64),
                ('release_request', 'request_id', 'changed-original'),
                ('release_receipt', 'request_sha256', 'f'*64),
                ('checkout_export', 'bundle_sha256', 'f'*64),
                ('refresh_approval', 'operation', 'f'*64),
                ('refresh_intent', 'operation', 'f'*64),
                ('publish_intent', 'previous_sha256', 'f'*64),
                ('published', 'release_sha256', 'f'*64),
                ('selected', 'release_sha256', 'f'*64)):
            evidence = deepcopy(changes['refill_evidence'])
            evidence[record][field] = value
            with self.subTest(record=record), self.assertRaises(Hold):
                self.render(**(changes | {'refill_evidence': evidence}))

        checkout = changes['checkout']
        checkout.bundle.write_bytes(checkout.bundle.read_bytes() + b'drift')
        with self.assertRaisesRegex(Hold, 'authority_detached_bundle_digest'):
            self.render(**changes)

        unrelated, _ = self.refill(unrelated_merge=True)
        with self.assertRaisesRegex(Hold, 'proposal_checkout_export_original'):
            self.render(**unrelated)

    def test_changed_retained_workspace_pin_and_duplicate_stage_rejected(self):
        bad = deepcopy(self.kw['ordinary'])
        bad['approved_workspace_sha256'] = '9'*64
        with self.assertRaises(Hold):
            self.render(ordinary=bad)
        stages = deepcopy(self.kw['stage_attempts'])
        stages[1][1] = stages[0][1]
        with self.assertRaises(Hold):
            self.render(stage_attempts=stages)
