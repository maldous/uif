"""Reconstruct the enrolled writable owners' declarations from their originals.

The initial writable grant, admission, publication receipt, prepared workspace
and Author marker already name one operation. Never mint another receipt, grant,
or locator. Missing or partially published originals are a hold.
"""
from dataclasses import asdict, dataclass, replace
import os
from pathlib import Path
import re
import stat
from uuid import UUID

from .effect_authority import AuthorityIdentity, pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .quota_handoff import token
from .shared_issue_coordinator import _fence
from .stokowski_author_admission_record import author_admission_record
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.ordinary_owner_dispatch import _plan_key
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_control_normal_delivery import read_normal_delivery_stage_entry
from .stokowski_foo_admission_publication_transport import _parse
from .stokowski_foo_author_owner_site import bind_retained_author_source_reader
from .stokowski_foo_bootstrap_inventory import _member, _root
from .stokowski_foo_successor_journal_inventory import AuthenticatedSuccessorJournalRoot
from .stokowski_foo_successor_reservations import SuccessorReservation
from .stokowski_foo_writable_policy import _approved_foo_plan_from_envelope
from .stokowski_writable_native_admission import _placement


@dataclass(frozen=True)
class ExactAuthorityClaim:
    project: str
    issue_id: str
    operation_id: str
    fence_sha256: str
    claim_sha256: str
    grant_sha256: str

    def __post_init__(self):
        for value in (self.project, self.issue_id, self.operation_id):
            token(value)
        for pin in (self.fence_sha256, self.claim_sha256, self.grant_sha256):
            pinned_sha(pin)
        require(self.project == 'UIF', 'foo_successor_declaration_project')


def _private(folder, leaf, uid):
    """Read exactly one known immutable member from its enrolled owner."""
    with _root(folder) as (parent, directory):
        require(directory.st_uid == uid and stat.S_IMODE(directory.st_mode) == 0o700,
                'foo_successor_declaration_directory')
        with _member(parent, leaf, False) as (fd, info):
            require(info.st_uid == uid and stat.S_IMODE(info.st_mode) in (0o400, 0o600)
                    and 0 < info.st_size <= 256*1024, 'foo_successor_declaration_custody')
            raw = os.pread(fd, info.st_size+1, 0)
            value = decode(raw, limit=256*1024)
            require(len(raw) == info.st_size and raw == wire(value) and type(value) is dict,
                    'foo_successor_declaration_original')
            return value


def _closed_files(claim, journal, marker, native_uid, assignment):
    """Only the terminal operation's authenticated marker files survive release."""
    from hashlib import sha256
    fence = marker['fence']
    admission = claim.request_id + '.author-only-admission'
    require(_private(journal, admission, native_uid) == marker, 'foo_successor_closed_admission')
    names = [admission]
    completion = dict(fence=fence, accepted=True, receipt_sha256=claim.receipt_sha256)
    release_id = digest(dict(release=completion))
    require(len(claim.advances) == 2 and claim.candidate_binding_sha256 is not None,
            'foo_successor_closed_publication')
    for identifier, pin in claim.advances:
        leaf = identifier + '.normal-delivery-attempt'
        require(digest(_private(journal, leaf, native_uid)) == pin, 'foo_successor_closed_advance')
        names.append(leaf)
    for identifier, pin in claim.destinations:
        leaf = identifier + '.linear'
        require(digest(_private(journal, leaf, native_uid)) == pin, 'foo_successor_closed_destination')
        names.append(leaf)
    entries = set(os.listdir(journal))
    candidates = [leaf for leaf in entries if re.fullmatch(r'[0-9a-f]{64}\.normal-candidate', leaf)]
    require(len(candidates) == 1, 'foo_successor_closed_candidate')
    candidate, = candidates
    saved = _private(journal, candidate, native_uid)
    intent = _private(journal, candidate+'.intent', native_uid)
    provider = saved['provider']
    key = sha256(provider['author_workspace_receipt'].encode('ascii')).hexdigest()
    require(saved['schema'] == 'uif.native-normal-candidate/1' and saved['intent'] == intent
            and intent['schema'] == 'uif.native-normal-candidate-intent/1'
            and intent['key'] == key == claim.author_terminal_sha256 and candidate == key+'.normal-candidate'
            and intent['fence'] == fence and intent['provider_sha256'] == digest(provider)
            and intent['assignment_sha256'] == digest(asdict(assignment))
            and digest(saved['binding']) == claim.candidate_binding_sha256,
            'foo_successor_closed_candidate')
    names.extend((candidate, candidate+'.intent'))
    checkpoint = candidate+'.checkpoint'
    if checkpoint in entries:
        require(_private(journal, checkpoint, native_uid) == dict(
            schema='uif.normal-checkpoint-progress/1', intent=intent, binding=saved['binding']),
            'foo_successor_closed_checkpoint')
        names.append(checkpoint)
    retired = release_id+'.normal-delivery-retired'
    if retired in entries:
        require(digest(_private(journal, retired, native_uid)) == claim.release_sha256,
                'foo_successor_closed_retired')
        names.append(retired)
    require(entries == set(names), 'foo_successor_closed_extra')
    return tuple(sorted(names))


def _writable_roots(claim, roots, workspace_root, control, installation):
    issue = claim.issue_id
    require(str(UUID(issue)) == issue, 'foo_successor_declaration_issue')
    name = issue + '.json'
    leaf = protected_record(roots['admissions']/name)
    require(leaf['schema'] == 'uif.foo-writable-native-admission/2'
            and leaf['installation_sha256'] == installation, 'foo_successor_declaration_leaf')
    doc = leaf['admission']
    hint = OrdinaryAdmissionCandidate('UIF', issue, doc['assignment']['scope_sha256'])
    admission = _parse(doc, hint, retained=True)
    pin = pinned_sha(leaf['policy_sha256'])
    policy_name = 'policy-' + pin + '.json'
    policy_path = roots['plans']/policy_name
    head = dict(schema='uif.foo-control-writable-plan-head/1', installation_sha256=installation,
                issue_id=issue, scope_sha256=hint.scope_sha256, policy_path=str(policy_path), policy_sha256=pin)
    require(protected_record(roots['heads']/name) == head, 'foo_successor_declaration_head')
    envelope = protected_record(policy_path)
    selected = _approved_foo_plan_from_envelope(envelope=envelope, hint=hint, policy_pin=pin,
        installation=installation, workspace_root=workspace_root, retained=True,
        observe_source=bind_retained_author_source_reader(roots['native-source']))
    require(selected is not None and len(envelope['entries']) == 1, 'foo_successor_declaration_plan')
    approved, decision = selected
    plan = approved.checkout.plan
    grant = approved.grant.body()
    require(decision == leaf['decision_sha256'] and approved.grant.attempt_id == claim.operation_id
            and digest(grant['grant']) == claim.grant_sha256
            and admission.assignment == replace(plan.attempt, expected_grant_sha256=claim.grant_sha256)
            and admission.issue_identifier == plan.issue_identifier
            and re.fullmatch('UIF-[1-9][0-9]*', plan.issue_identifier)
            and admission.approved_paths == approved.approved_paths, 'foo_successor_declaration_grant')
    stage_head = 'head-' + name
    stage = protected_record(roots['stage']/stage_head)
    stage_pin = pinned_sha(stage['policy_sha256'])
    stage_name = 'policy-' + stage_pin + '.json'
    require(stage == dict(schema='uif.foo-normal-stage-policy-head/1', installation_sha256=installation,
                issue_id=issue, scope_sha256=hint.scope_sha256, policy_sha256=stage_pin),
            'foo_successor_declaration_stage')
    entry = read_normal_delivery_stage_entry(policy_path=roots['stage']/stage_name,
        pin=stage_pin, installation=installation, hint=hint)
    require(entry is not None and entry['author_grant_sha256'] == claim.grant_sha256
            and len(protected_record(roots['stage']/stage_name)['entries']) == 1,
            'foo_successor_declaration_stage')

    grant_dir = 'author-grant-' + digest(dict(installation=installation, body=grant))
    original = _private(roots['control-decisions']/grant_dir, 'ordinary-grant.original', control['control_uid'])
    require(wire(original) == wire(dict(body=grant, control=control['control_identity'],
            installation_sha256=installation)), 'foo_successor_declaration_control')

    request = dict(schema='uif.foo-admission-publisher-inbox/1',
                   release_sha256=control['release_binding_sha256'], hint=asdict(hint))
    op = digest(request)
    require(protected_record(roots['publisher']/(op+'.request')) == request
            and protected_record(roots['publisher']/(op+'.published')) ==
                dict(operation=op, admission=digest(doc)), 'foo_successor_declaration_publisher')

    key = _plan_key('workspace', plan)
    dispatch = digest(key)
    native_uid = control['native_uid']
    def native(filename):
        return _private(roots['native']/dispatch, filename, native_uid)
    preimage = approved.checkout.preimage()
    require(wire(native('ordinary-workspace.original')) ==
                wire(dict(preimage, workspace_root=str(workspace_root)))
            and wire(native('ordinary-dispatch.original')) ==
                wire(dict(key=key, preimage_sha256=digest(preimage))), 'foo_successor_declaration_native')
    placement = native('ordinary-workspace.prepared')
    stage_dir = placement['stage']
    require(re.fullmatch(r'\.uif-workspace-[a-z0-9_]{8}', stage_dir)
            and placement['observation']['path'] == str(workspace_root/stage_dir)
            and not os.path.lexists(workspace_root/stage_dir), 'foo_successor_declaration_placement')
    at_target = dict(placement['observation'], path=str(admission.workspace))
    _placement(admission, workspace_root, native_uid, dict(workspace=at_target,
               workspace_receipt_sha256=digest(at_target)))
    marker_path = Path(plan.issue_identifier)/'.git/uif-original-effects'
    journal = workspace_root/marker_path
    markers = [s for s in os.listdir(journal) if s.endswith('.author-only-admission')]
    require(len(markers) == 1, 'foo_successor_declaration_marker')
    marker = _private(journal, markers[0], native_uid)
    fence = _fence(marker['fence'])
    identity = AuthorityIdentity(fence.authority_id, fence.deployment_sha256,
                                 fence.policy_sha256, fence.owner_session)
    require(digest(asdict(fence)) == claim.fence_sha256
            and fence.scope == admission.assignment.scope and fence.source == admission.assignment.source
            and markers[0] == admission.assignment.claim(identity).request_id + '.author-only-admission'
            and marker == author_admission_record(admission, fence, pinned_sha(marker['baseline_sha256'])),
            'foo_successor_declaration_marker')

    paths = (('heads', name), ('plans', policy_name), ('stage', stage_head), ('stage', stage_name),
             ('admissions', name), ('publisher', op+'.request'), ('publisher', op+'.published'),
             ('control-decisions', grant_dir), ('native', dispatch), ('workspace-markers', str(marker_path)))
    from .stokowski_foo_held_authority_readback import ClosedAuthorityClaim
    if type(claim) is ClosedAuthorityClaim:
        members = _closed_files(claim, journal, marker, native_uid, admission.assignment)
        paths = (*paths[:7], ('control-decisions',grant_dir+'/ordinary-grant.original'),
                 *(('native', dispatch+'/'+leaf) for leaf in ('ordinary-dispatch.original',
                    'ordinary-workspace.original','ordinary-workspace.prepared')),
                 *(('workspace-markers', str(marker_path/leaf)) for leaf in members))
    return tuple(AuthenticatedSuccessorJournalRoot('UIF', claim.operation_id, claim.fence_sha256, loc, path)
                 for loc, path in paths)


@dataclass(frozen=True)
class SuccessorDeclarations:
    read: object
    pending: object = None
    baseline: object = None
    closed: object = None

    def roots(self):
        return tuple(root for _, roots in self.read() for root in roots)

    def reservations(self, journals):
        rows = self.read()
        pins = {f: (j,r) for f,j,r in journals}
        require(len(pins) == len(journals) and all(c.fence_sha256 in pins for c,_ in rows),
                'foo_successor_declaration_journal')
        return tuple(SuccessorReservation(c.project, c.issue_id, c.operation_id, c.fence_sha256,
                     c.claim_sha256, *pins[c.fence_sha256]) for c,_ in rows)


def bind_foo_successor_declarations(*, read_exact_claims, read_inventory_roots,
                                    control_material_path, control_material_sha256,
                                    installation_sha256, verify_owner_exclusion, source_enrollment=None,
                                    read_baseline=None, read_closed_claims=None):
    """Use the immutable published originals directly. No caller chooses an issue or subtree."""
    installation = pinned_sha(installation_sha256)
    require(all(callable(reader) for reader in (read_exact_claims, read_inventory_roots,
                                               verify_owner_exclusion)), 'foo_successor_declaration_ports')

    from .stokowski_foo_held_authority_readback import ClosedAuthorityClaim
    require((read_baseline is None and read_closed_claims is None) or
            (callable(read_baseline) and callable(read_closed_claims) and source_enrollment is not None),
            'foo_successor_declaration_enrollment')

    def material(closed):
        require(verify_owner_exclusion() is True, 'foo_successor_declaration_exclusion')
        control = protected_record(control_material_path)
        roots, workspace = read_inventory_roots()
        require(digest(control) == pinned_sha(control_material_sha256)
                and control['installation_sha256'] == installation
                and control['decision_root'] == str(roots['control-decisions'])
                and control['workspace_roots']['UIF'] == str(workspace)
                and control['control_uid'] != control['native_uid']
                and min(control['control_uid'], control['native_uid']) > 0,
                'foo_successor_declaration_binding')
        claims = read_closed_claims() if closed else read_exact_claims()
        kind = ClosedAuthorityClaim if closed else ExactAuthorityClaim
        require(type(claims) is tuple and all(type(c) is kind for c in claims)
                and len({c.fence_sha256 for c in claims}) == len(claims) ==
                    len({c.issue_id for c in claims}) == len({c.operation_id for c in claims}),
                'foo_successor_declaration_claims')
        return tuple((c, _writable_roots(c, roots, workspace, control, installation)) for c in claims)

    def verified(closed):
        try:
            rows = material(closed)
            require(material(closed) == rows and verify_owner_exclusion() is True,
                    'foo_successor_declaration_changed')
            return rows
        except Hold:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
            raise Hold('foo_successor_declaration_unavailable') from exc

    def read():
        return verified(False)

    def read_closed():
        return verified(True)

    if source_enrollment is None:
        return SuccessorDeclarations(read)
    from .stokowski_foo_successor_pending import bind_pending_files
    roots, workspace = read_inventory_roots()
    control = protected_record(control_material_path)
    require(verify_owner_exclusion() is True and digest(control) == control_material_sha256
            and control['installation_sha256'] == installation, 'foo_successor_declaration_binding')
    original = None if read_baseline is None else read_baseline().original_admission_issue_ids
    pending = bind_pending_files(roots=roots, workspace=workspace, control=control,
                                 original_issue_ids=original, **source_enrollment)

    def admitted():
        rows = read_exact_claims() + (() if read_closed_claims is None else read_closed_claims())
        require(len(rows) == len({r.issue_id for r in rows}), 'foo_successor_declaration_duplicate')
        return rows

    def read_pending():
        require(verify_owner_exclusion() is True and read_inventory_roots() == (roots,workspace)
                and protected_record(control_material_path) == control, 'foo_successor_declaration_changed')
        claims = admitted()
        result = pending(claims)
        require(claims == admitted() and verify_owner_exclusion() is True,
                'foo_successor_declaration_changed')
        return result

    return SuccessorDeclarations(read, read_pending, read_baseline,
                                 None if read_closed_claims is None else read_closed)
