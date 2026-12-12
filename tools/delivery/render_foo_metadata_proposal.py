"""Validate detached owner exports and render JSON proposals without live effects.

Run with PYTHONPATH=src python tools/delivery/render_foo_metadata_proposal.py
< input.json > candidate.json. The input uses render_metadata_proposal's
keyword names. Checkout and live issue observations use their ordinary dataclass wire shapes.
A reviewed scope uses the ReviewedIssueScope fields and schema
uif.foo-reviewed-issue-scope/1, without claiming live eligibility.
Incumbents use the observed UTF-8 head and policy bytes. For each non-null
incumbent supply the head and content-addressed policy as strings, plus the
retained checkout observation for a plan. plan_records identifies the enrolled
plan-record directory for checking the plan head's policy_path.

For a first standing source with an expired pair at an older issue scope,
expired_rotation supplies the independently reviewed prior_plan_head_sha256,
prior_stage_head_sha256, prior_valid_until and proposed valid_until. A matching
export yields detached rotation and first-source proposals for owner review.
The enrolled owner imports an approved changed-scope pair into the ordinary
inboxes and retains the first-source decision in its approval root. Guarded
retirement uses its own rotation and clearance.

Refill takes the publication completion journal, protected publisher original,
enrollment pin, canonical PR readback, deployment and probe records, authority
release request and receipt, retained checkout source record and bundle, and
the source owner's predecessor, refresh approval, intents and publication
receipt and current pointer. Bundle inspection uses a disposable offline bare
repository.

The enrolled owners still authenticate custody and freshness, independently
approve the exact policies, and perform any protected adoption.
"""
import math
import sys
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from subprocess import SubprocessError
from tempfile import TemporaryDirectory

from render_foo_prelaunch_plan import ReviewedIssueScope, render_foo_prelaunch_plan
from uif.effect_authority import (
    AuthorityIdentity, Completion, ReleaseRequest, SourcePin, pinned_sha, wire_seconds,
)
from uif.handoff_store import Hold, decode, digest, require, wire
from uif.quota_handoff import token
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.native_workspace_preparation import _copy_pinned_bundle, _git
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinaryIssue, CurrentOrdinarySource
from uif.stokowski_cloudflare.ordinary_control_inputs import _absolute, _plan, _scope
from uif.stokowski_cloudflare.ordinary_standing_source import (
    PUBLICATION_SCHEMA, SourceAuthority, parse_standing_source,
)
from uif.stokowski_cloudflare.remote_authority import RemoteAuthority
from uif.stokowski_control_normal_delivery import NormalDeliveryGrant, STATES
from uif.stokowski_foo_checkout_export import MAX_BUNDLE_BYTES
from uif.stokowski_foo_plan_ready import Selection
from uif.stokowski_foo_publication_completion import publication_completion, validate_publication_completion
from uif.stokowski_foo_refill import ReleasedPublication, RefillSourceReceipt
from uif.stokowski_foo_writable_policy import _approved_foo_plan_from_envelope
from uif.stokowski_normal_delivery_transport import parse_continuation
from uif.stokowski_normal_terminal_completion import continuation_fingerprint

_HEAD_SCHEMAS = {
    'plan': 'uif.foo-control-writable-plan-head/1',
    'stage': 'uif.foo-normal-stage-policy-head/1',
}
_STAGE_FIELDS = {'issue_id', 'scope_sha256', 'author_grant_sha256', 'request_id',
                 'stage_attempts', 'allow_comments', 'allow_uploads'}


def _fields(value, fields, reason):
    require(type(value) is dict and value.keys() == fields, reason)
    return value


def _checkout(row):
    _fields(row, {'source', 'current_develop', 'bundle', 'bundle_sha256'}, 'proposal_checkout')
    try:
        return CurrentOrdinarySource(SourcePin(**row['source']), row['current_develop'],
                                     _absolute(row['bundle']), pinned_sha(row['bundle_sha256']))
    except TypeError:
        raise Hold('proposal_checkout') from None


def _stages(attempts, comments, uploads):
    require(type(attempts) is list
            and all(type(row) is list and len(row) == 2 for row in attempts)
            and tuple(row[0] for row in attempts) == STATES
            and comments is True and type(uploads) is bool, 'proposal_stage_attempts')
    return tuple((stage, token(attempt)) for stage, attempt in attempts)


def _head(kind, *, installation, issue, scope, pin, plan_records):
    head = dict(schema=_HEAD_SCHEMAS[kind], installation_sha256=installation,
                issue_id=issue, scope_sha256=scope, policy_sha256=pin)
    if kind == 'plan':
        head['policy_path'] = str(plan_records / ('policy-' + pin + '.json'))
    return head


def _retained_incumbent(kind, row, *, hint, entry, plan_records, expected_head, expected_policy):
    if row is None:
        return 'absent', None
    fields = {'head', 'policy'} | ({'checkout'} if kind == 'plan' else set())
    _fields(row, fields, 'proposal_incumbent_record')
    require(type(row['head']) is str and type(row['policy']) is str, 'proposal_incumbent_bytes')
    head_raw, policy_raw = row['head'].encode(), row['policy'].encode()
    head, policy = decode(head_raw), decode(policy_raw)
    scope = pinned_sha(head.get('scope_sha256'))
    pin = pinned_sha(head.get('policy_sha256'))
    require(head == _head(kind, installation=entry.installation_sha256, issue=hint.issue_id,
                          scope=scope, pin=pin, plan_records=plan_records)
            and pin == digest(policy), 'proposal_incumbent_head_policy')
    retained_hint = OrdinaryAdmissionCandidate(hint.project, hint.issue_id, scope)
    if kind == 'plan':
        observed = _checkout(row['checkout'])
        result = _approved_foo_plan_from_envelope(envelope=policy, hint=retained_hint, policy_pin=pin,
            installation=entry.installation_sha256, workspace_root=entry.workspace_root,
            observe_source=lambda _: observed, retained=True)
        require(result is not None and len(policy['entries']) == 1, 'proposal_incumbent_plan')
        value = result[0]
    else:
        _fields(policy, {'schema', 'installation_sha256', 'entries'}, 'proposal_incumbent_stage')
        require((policy['schema'], policy['installation_sha256']) ==
                ('uif.normal-delivery-policy/1', entry.installation_sha256)
                and type(policy['entries']) is list and len(policy['entries']) == 1,
                'proposal_incumbent_stage')
        value = _fields(policy['entries'][0], _STAGE_FIELDS, 'proposal_incumbent_stage')
        require((value['issue_id'], value['scope_sha256']) == (hint.issue_id, scope),
                'proposal_incumbent_stage')
        pinned_sha(value['author_grant_sha256'])
        token(value['request_id'])
        stages = _stages(value['stage_attempts'], value['allow_comments'], value['allow_uploads'])
        require(len({attempt for _, attempt in stages}) == len(STATES), 'proposal_incumbent_stage')
    exact = head_raw == wire(expected_head) and policy_raw == wire(expected_policy)
    return ('identical' if exact else 'conflict'), value


def _expired_rotation_proposal(review, *, heads, old_plan, selection, issue, release, now, valid_until):
    _fields(review, {'prior_plan_head_sha256', 'prior_stage_head_sha256', 'prior_valid_until',
                     'valid_until'}, 'proposal_rotation_review')
    prior_expiry = wire_seconds(review['prior_valid_until'])
    deadline = wire_seconds(review['valid_until'])
    prior = old_plan.checkout.plan
    require(prior.attempt.scope_sha256 != selection.scope
            and prior.issue_identifier == issue.issue_identifier
            and prior.attempt.source.base == prior.attempt.source.head,
            'proposal_rotation_prior_scope')
    require(prior_expiry == old_plan.grant.valid_until
            and prior_expiry <= now < min(deadline, valid_until), 'proposal_rotation_window')
    for kind in ('plan', 'stage'):
        raw = heads[kind]['head'].encode()
        require(raw == wire(decode(raw))
                and sha256(raw).hexdigest() == pinned_sha(review[f'prior_{kind}_head_sha256']),
                'proposal_rotation_head')
    subject = digest(dict(project=selection.project, issue_id=selection.issue,
                          scope_sha256=selection.scope))
    return dict(name='rotation-' + subject + '.json',
        required_owner_schema='uif.foo-approved-expired-plan-rotation/1', owner_fields=dict(
            installation_sha256=selection.installation, release_sha256=release, subject_sha256=subject,
            plan_policy_sha256=selection.writable, stage_policy_sha256=selection.stages, **review))


def _verify_export(checkout, verified_merge):
    """Inspect the same verified bytes in a new object store without a worktree."""
    try:
        with TemporaryDirectory(prefix='uif-metadata-export-') as directory:
            root = Path(directory)
            copy = root / 'export.bundle'
            _copy_pinned_bundle(checkout.bundle, copy, checkout.bundle_sha256)
            require(copy.stat().st_size <= MAX_BUNDLE_BYTES, 'proposal_checkout_export_size')
            _git(root, 'init', '--bare', '--template=', '--object-format=sha1')
            ref = 'refs/heads/develop'
            source = checkout.source
            require(_git(root, 'bundle', 'list-heads', str(copy)).split() ==
                    [source.head.encode(), ref.encode()], 'proposal_checkout_export_head')
            _git(root, 'bundle', 'verify', str(copy))
            _git(root, 'bundle', 'unbundle', str(copy))
            require(_git(root, 'rev-parse', source.head + '^{tree}').strip() ==
                    source.tree.encode(), 'proposal_checkout_export_tree')
            _git(root, 'merge-base', '--is-ancestor', verified_merge, source.head)
    except (OSError, SubprocessError):
        raise Hold('proposal_checkout_export_original') from None


def _validate_refill(evidence, *, issue, checkout):
    _fields(evidence, {'journal', 'publication_original', 'publisher_enrollment_sha256', 'canonical',
        'deployment_record', 'probe_record', 'release_request', 'release_receipt',
        'checkout_export', 'predecessor', 'refresh_approval', 'refresh_intent', 'publish_intent',
        'published', 'selected'}, 'proposal_refill_evidence')
    journal = _fields(evidence['journal'], {'schema', 'capture', 'continuation', 'attestation'},
                      'proposal_publication_journal')
    require(journal['schema'] == 'uif.foo-publication-journal/1', 'proposal_publication_journal')
    try:
        proof = parse_continuation(journal['continuation'])
    except (KeyError, TypeError):
        raise Hold('proposal_publication_journal_continuation') from None
    capture = validate_publication_completion(journal['capture'], proof)
    publication = _fields(evidence['publication_original'], {'schema', 'publisher_enrollment_sha256',
        'operation', 'continuation_sha256', 'continuation'}, 'proposal_publication_original')
    try:
        published_proof = parse_continuation(publication['continuation'])
    except (KeyError, TypeError):
        raise Hold('proposal_publication_original_continuation') from None
    require((publication['schema'], publication['publisher_enrollment_sha256'],
             publication['operation'], publication['continuation_sha256']) ==
            ('uif.foo-protected-publish-probe-input/1', pinned_sha(evidence['publisher_enrollment_sha256']),
             capture['publication_operation'], continuation_fingerprint(published_proof))
            and published_proof.claim.attempt_id == capture['publish_attempt'],
            'proposal_publication_original')

    binding = proof.candidate.binding
    formation = dict(issue_id=binding.issue_id, scope_sha256=binding.scope_sha256,
                     repository=binding.repo, run=binding.run, candidate=binding.candidate)
    probe = evidence['probe_record']
    deployment = _fields(evidence['deployment_record'], {'schema', 'formation', 'deployment', 'probe_sha256'},
                         'proposal_publication_deployment')
    require((deployment['schema'], deployment['formation'], deployment['probe_sha256']) ==
            ('uif.foo-publication-deployment-record/1', formation, digest(probe)),
            'proposal_publication_deployment')
    require(capture == publication_completion(published_proof, publication_operation=publication['operation'],
                canonical=evidence['canonical'], deployment=deployment['deployment'], probe=probe)
            and (capture['project'], proof.assignment.source.repository, proof.installation_sha256) ==
                (issue.project, checkout.source.repository, issue.installation_sha256)
            and proof.claim.lease.fence.scope.key.claim_identity != issue.scope.key.claim_identity,
            'proposal_publication_original')
    completion = Completion(proof.claim.lease.fence, True, digest(capture))
    require(journal['attestation'] == {'completion': asdict(completion)}, 'proposal_publication_attestation')

    original = _fields(evidence['release_request'], {'authority', 'completion', 'request_id'},
                       'proposal_release_request')
    try:
        authority = AuthorityIdentity(**original['authority'])
    except TypeError:
        raise Hold('proposal_release_authority') from None
    fence = completion.fence
    require((authority.authority_id, authority.deployment_sha256, authority.policy_sha256,
             authority.session_id) == (fence.authority_id, fence.deployment_sha256,
             fence.policy_sha256, fence.owner_session), 'proposal_release_authority')
    request = ReleaseRequest(authority, completion, digest({'release': asdict(completion)}))
    require(original == asdict(request), 'proposal_release_request')
    released = RemoteAuthority._validated_release(request, evidence['release_receipt'])
    witness = ReleasedPublication(capture['project'], checkout.source.repository, digest(capture),
                                  digest(asdict(released)), capture['deployment']['source_commit'])
    export_row = _fields(evidence['checkout_export'], {'source', 'current_develop', 'bundle',
                         'bundle_sha256', 'project_root'}, 'proposal_refill_checkout')
    _absolute(export_row['project_root'])
    export = _checkout({key: value for key, value in export_row.items() if key != 'project_root'})
    require(export == checkout, 'proposal_refill_checkout')

    project, operation, release = issue.project, witness.operation, witness.release_sha256
    source_authority = SourceAuthority(checkout.source.repository)
    predecessor = evidence['predecessor']
    parse_standing_source(predecessor, project, source_authority)
    require(predecessor.get('operation') != operation, 'proposal_refill_predecessor')
    receipt = RefillSourceReceipt(operation, checkout.source, release)
    approved = dict(schema='uif.foo-approved-source-refresh/1',
                    installation_sha256=issue.installation_sha256, operation=operation,
                    release_sha256=release, predecessor_sha256=digest(predecessor),
                    source=asdict(checkout.source))
    require(evidence['refresh_approval'] == approved, 'proposal_refill_approval')
    require(evidence['refresh_intent'] == dict(schema='uif.foo-source-refresh-intent/1',
                                              project=project, **asdict(receipt)),
            'proposal_refill_intent')
    selected = dict(schema=PUBLICATION_SCHEMA, project=project, **asdict(receipt))
    require(evidence['publish_intent'] == dict(record=selected, previous_sha256=digest(predecessor))
            and evidence['published'] == selected and evidence['selected'] == selected,
            'proposal_refill_publication_receipt')
    _verify_export(export, witness.verified_merge)
    return witness, receipt


def render_metadata_proposal(*, ordinary, approved_paths, issue, checkout, now,
        release_sha256, request_id, stage_attempts, allow_uploads, plan_records,
        incumbent_heads, predecessor=None, refill_evidence=None, expired_rotation=None):
    require(type(now) in (int, float) and math.isfinite(now), 'proposal_clock')
    _fields(incumbent_heads, {'plan', 'stage'}, 'proposal_incumbent_observation_required')
    require((predecessor is None) != (refill_evidence is None), 'proposal_first_or_refill')
    release = pinned_sha(release_sha256)
    plan_records = _absolute(plan_records)
    plan = render_foo_prelaunch_plan(ordinary=ordinary, approved_paths=approved_paths,
                                    issue=issue, checkout=checkout, now=now)
    entry = _plan(ordinary)
    grant = NormalDeliveryGrant(entry.grant, request_id, _stages(stage_attempts, True, allow_uploads),
                                True, allow_uploads)
    hint = OrdinaryAdmissionCandidate(issue.project, issue.scope.key.issue_id, issue.scope_sha256)
    stage = dict(schema='uif.normal-delivery-policy/1', installation_sha256=entry.installation_sha256,
        entries=[dict(issue_id=hint.issue_id, scope_sha256=hint.scope_sha256,
            author_grant_sha256=digest(entry.grant.body()['grant']), request_id=grant.request_id,
            stage_attempts=stage_attempts, allow_comments=True, allow_uploads=allow_uploads)])
    subject = digest(dict(project=hint.project, issue_id=hint.issue_id, scope_sha256=hint.scope_sha256))
    policies, statuses, incumbents = {}, {}, {}
    for kind, policy in (('plan', plan), ('stage', stage)):
        pin = digest(policy)
        head = _head(kind, installation=entry.installation_sha256, issue=hint.issue_id,
                     scope=hint.scope_sha256, pin=pin, plan_records=plan_records)
        statuses[kind], incumbents[kind] = _retained_incumbent(kind, incumbent_heads[kind], hint=hint,
            entry=entry, plan_records=plan_records, expected_head=head, expected_policy=policy)
        policies[kind] = dict(name='approved-'+subject+'.json',
            required_owner_schema='uif.foo-approved-plan-inbox/1',
            owner_fields=dict(installation_sha256=entry.installation_sha256,
                release_sha256=release, subject_sha256=subject, approved_policy_sha256=pin, policy=policy))
    old_plan, old_stage = incumbents['plan'], incumbents['stage']
    paired = old_plan is not None and old_stage is not None
    same_pair = paired and (old_stage['scope_sha256'], old_stage['author_grant_sha256']) == (
        old_plan.checkout.plan.attempt.scope_sha256, digest(old_plan.grant.body()['grant']))
    if same_pair:
        NormalDeliveryGrant(old_plan.grant, old_stage['request_id'],
            _stages(old_stage['stage_attempts'], old_stage['allow_comments'], old_stage['allow_uploads']),
            old_stage['allow_comments'], old_stage['allow_uploads'])
    elif paired:
        statuses = {kind: 'conflict' for kind in statuses}
    conflicts = [kind for kind, status in statuses.items() if status == 'conflict']
    selection = Selection(entry.installation_sha256, hint.project, hint.issue_id, hint.scope_sha256,
                         digest(asdict(checkout.source)), digest(plan), digest(stage))
    rotation = {}
    if expired_rotation is not None:
        require(predecessor is not None and same_pair and conflicts == ['plan', 'stage'],
                'proposal_rotation_expired_pair')
        rotation['expired_rotation'] = _expired_rotation_proposal(expired_rotation,
            heads=incumbent_heads, old_plan=old_plan, selection=selection, issue=issue, release=release,
            now=now, valid_until=entry.grant.valid_until)
    first, refill = None, None
    if predecessor is not None:
        parse_standing_source(predecessor, issue.project, SourceAuthority(checkout.source.repository))
        require(predecessor['schema'] == 'uif.ordinary-standing-source/1', 'proposal_first_only')
        if not conflicts or rotation:
            first = dict(name='first-standing-source.json',
                required_owner_schema='uif.foo-approved-first-standing-source/1', owner_fields=dict(
                    installation_sha256=entry.installation_sha256, release_sha256=release,
                    selection=asdict(selection), predecessor_sha256=digest(predecessor),
                    source=asdict(checkout.source)))
    else:
        witness, receipt = _validate_refill(refill_evidence, issue=issue, checkout=checkout)
        refill = dict(completion_sha256=witness.completion_sha256, source_operation=receipt.operation,
                      release_receipt_sha256=receipt.release_sha256)
    disposition = 'candidate'
    if rotation:
        disposition = 'expired-rotation-owner-required'
    elif conflicts:
        disposition = 'existing-refresh-owner-required'
    elif all(status == 'identical' for status in statuses.values()):
        disposition = 'existing-pair'
    return decode(wire(dict(schema='uif.foo-metadata-proposal/1', effects=False,
        policies=policies, first_standing_source=first, refill=refill, disposition=disposition, **rotation,
        incumbent_status=statuses, conflicting_heads=conflicts,
        incumbent_plan_expired=old_plan is not None and now >= old_plan.grant.valid_until,
        valid_until=entry.grant.valid_until,
        expiry_semantics='now < valid_until; expiry never authorizes replacing heads',
        protected_outputs=dict(plan_head=hint.issue_id+'.json', plan_head_schema=_HEAD_SCHEMAS['plan'],
            stage_head_schema=_HEAD_SCHEMAS['stage'], plan_record='policy-'+digest(plan)+'.json',
            stage_head='head-'+hint.issue_id+'.json', stage_record='policy-'+digest(stage)+'.json'),
        protected_originals=dict(first_source='first-standing-source.original',
            standing_source='UIF.json', standing_source_schema='uif.ordinary-standing-source/1',
            refresh_approval='approved-<original-operation-sha256>.json',
            refresh_schema='uif.foo-approved-source-refresh/1'),
        continuation=('The enrolled owners retain the approved pair in the ordinary inboxes and the first-source '
            'decision in its approval root. Guarded retirement requires separate authorization. ' if rotation else '') +
            'Preserve incumbent heads, pauses, claims and effect fences. '
            'Use the enrolled source owner for paired adoption and the plan-ready outbox. '
            'The Native owner rechecks admission and prior continuation or reclaim originals.')))


def main():
    args = decode(sys.stdin.buffer.read(1024 * 1024 + 1), limit=1024 * 1024)
    issue = args['issue']
    issue['scope'] = _scope(issue['scope'])
    if issue.get('schema') == 'uif.foo-reviewed-issue-scope/1':
        del issue['schema']
        args['issue'] = ReviewedIssueScope(**issue)
    else:
        args['issue'] = CurrentOrdinaryIssue(**issue)
    args['checkout'] = _checkout(args['checkout'])
    sys.stdout.buffer.write(wire(render_metadata_proposal(**args)))


if __name__ == '__main__':
    main()
