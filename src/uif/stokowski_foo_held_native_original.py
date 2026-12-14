"""Join an existing Native placement to its original start marker, read only.

The journal owner supplies enrolled private directories. This reader never
discovers a replacement by issue name, creates a workspace or asserts that
the original succeeded. A later review or other successor needs that owner's
own records. The previous Author's marker cannot stand in for them.
"""
from dataclasses import asdict, replace
from hashlib import sha256
import os
from pathlib import Path
import re

from .effect_authority import AuthorityIdentity, pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .shared_issue_coordinator import _fence
from .stokowski_cloudflare.native_composition import _handoff_directory, _retained_handoff_bytes
from .stokowski_cloudflare.ordinary_owner_dispatch import _plan_key
from .stokowski_cloudflare.ordinary_provisioning import OrdinaryPlan
from .stokowski_cloudflare.remote_authority import NativeAssignment
from .stokowski_author_admission_record import author_admission_record
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission, _placement


def _read(fd, name, members):
    raw = _retained_handoff_bytes(fd, name, 16384)
    doc = decode(raw, limit=16384)
    require(type(doc) is dict and wire(doc) == raw
            and sha256(raw).hexdigest() == members.get(name), 'held_native_original_changed')
    return doc


def _original(journal, replay, fence_sha256, read_retained_admission):
    dispatch, members = journal
    originals, markers = replay
    with _handoff_directory(dispatch) as fd:
        source = _read(fd, 'ordinary-workspace.original', members)
        placed = _read(fd, 'ordinary-workspace.prepared', members)
        dispatch_record = _read(fd, 'ordinary-dispatch.original', members)
        root = Path(source.pop('workspace_root'))
        plan = source['plan']
        name = plan['issue_identifier']
        require(root.is_absolute() and '..' not in root.parts
                and re.fullmatch('[A-Z][A-Z0-9]*-[0-9]+', name)
                and originals == root / name / '.git/uif-original-effects',
                'held_native_original_path')
        stage = placed['stage']
        require(re.fullmatch(r'\.uif-workspace-[a-z0-9_]{8}', stage)
                and not os.path.lexists(root / stage)
                and placed['observation']['path'] == str(root / stage),
                'held_native_original_stage')
        with _handoff_directory(root / name) as workspace, _handoff_directory(originals) as effects:
            info = os.fstat(workspace)
            obs = placed['observation']
            require(set(placed) == {'stage', 'observation'}
                    and set(obs) == {'path', 'device', 'inode', 'git_config_sha256', 'prepared_tree_sha256'}
                    and all(type(obs[k]) is int and obs[k] > 0 for k in ('device', 'inode'))
                    and pinned_sha(obs['git_config_sha256']) and pinned_sha(obs['prepared_tree_sha256'])
                    and (info.st_dev, info.st_ino) == (obs['device'], obs['inode']),
                    'held_native_original_placement')
            starts = [member for member in markers
                      if member.endswith(('.ordinary-start', '.author-only-admission'))]
            require(len(starts) == 1, 'held_native_original_ambiguous')
            marker = _read(effects, starts[0], markers)
            fence = _fence(marker['fence'])
            require(asdict(fence) == marker['fence'] and digest(marker['fence']) == fence_sha256,
                    'held_native_original_fence')
            fields = plan['attempt']
            assignment = NativeAssignment(**{**fields, 'scope': fence.scope, 'source': fence.source,
                                              'attempts': tuple(fields['attempts'])})
            verified = OrdinaryPlan(**{**plan, 'attempt': assignment, 'read_paths': tuple(plan['read_paths'])})
            preimage = dict(schema='uif.ordinary-workspace/1', plan=asdict(verified),
                            bundle_sha256=pinned_sha(source['bundle_sha256']))
            key = _plan_key('workspace', verified)
            require(wire(preimage) == wire(source) and dispatch.name == digest(key)
                    and dispatch_record == dict(key=key, preimage_sha256=digest(preimage))
                    and assignment.expected_coordinator_epoch == fence.coordinator_epoch,
                    'held_native_original_dispatch')
            identity = AuthorityIdentity(fence.authority_id, fence.deployment_sha256,
                                         fence.policy_sha256, fence.owner_session)
            request = assignment.claim(identity).request_id
            if starts[0].endswith('.ordinary-start'):
                require(starts[0] == request + '.ordinary-start'
                        and marker == dict(schema='uif.native-ordinary-start/1', fence=asdict(fence),
                                           attempt_id=key['attempt'], state=verified.stage, run=marker['run'])
                        and type(marker['run']) is int and marker['run'] > 0,
                        'held_native_original_start')
            else:
                scope = (verified.project, assignment.scope.key.issue_id, assignment.scope_sha256)
                admission = read_retained_admission(*scope)
                require(type(admission) is WritableNativeAuthorAdmission
                        and admission.project == verified.project and admission.issue_identifier == name
                        and admission.assignment == replace(assignment, expected_grant_sha256=
                            pinned_sha(admission.assignment.expected_grant_sha256)),
                        'held_native_original_control')
                placed_at_target = dict(obs, path=str(root / name))
                _placement(admission, root, os.geteuid(), dict(workspace=placed_at_target,
                           workspace_receipt_sha256=digest(placed_at_target)))
                require(starts[0] == request + '.author-only-admission'
                        and marker == author_admission_record(admission, fence, pinned_sha(marker['baseline_sha256']))
                        and read_retained_admission(*scope) == admission,
                        'held_native_original_admission')


def verify_native_original(journal, replay, fence_sha256, read_retained_admission):
    """Check the exact bytes also covered by the complete directory reader."""
    try:
        _original(journal, replay, pinned_sha(fence_sha256), read_retained_admission)
    except Hold:
        raise
    except (OSError, KeyError, ValueError, TypeError, IndexError, AttributeError) as exc:
        raise Hold('held_native_original_unavailable') from exc
