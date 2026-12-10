"""Fixed owner entrypoints for one documented ordinary provisioning original.

Construct these using the installed owners' trusted resolvers and protected
directories. Neither is an API receiving raw Linear requests, paths or secrets.
"""
from dataclasses import asdict, dataclass
import fcntl
import os
import stat
from pathlib import Path
import re

from ..effect_authority import pinned_sha
from ..handoff_store import decode, digest, require, wire
from ..quota_handoff import token
from .native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
    observe_clean_assignment_workspace,
)
from .native_workspace_preparation import prepare_detached_workspace, place_prepared_workspace
from .ordinary_grant_caller import FirstOrdinaryGrant
from .ordinary_provisioning import OrdinaryPlan, OrdinaryProvisioner

_LIMIT = 16_384
_NATIVE_INTENT = 'ordinary-workspace.original'
_PREPARED = 'ordinary-workspace.prepared'
_PUBLISH_INTENT = 'ordinary-provisioning.original'
_WORKSPACE_SCHEMA = 'uif.ordinary-workspace/1'


def _maybe_read(fd, name):
    try:
        return _retained_handoff_bytes(fd, name, _LIMIT)
    except FileNotFoundError:
        return None


def _retain(fd, name, value):
    raw = wire(value)
    require(len(raw) <= _LIMIT, 'ordinary_owner_original_size')
    try:
        _publish_private_original(fd, name, raw, prefix='.ordinary-owner-')
    except FileExistsError:
        pass
    require(_maybe_read(fd, name) == raw, 'ordinary_owner_original_changed')


def _lock(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        require(False, 'ordinary_owner_original_busy')


def _private_absolute(path):
    return isinstance(path, Path) and path.is_absolute() and '..' not in path.parts


@dataclass(frozen=True)
class ReviewedOrdinaryWorkspace:
    """Independent native owner resolver output, not caller/request parameters."""
    plan: OrdinaryPlan
    bundle: Path
    bundle_sha256: str
    approved_workspace_sha256: str

    def __post_init__(self):
        require(type(self.plan) is OrdinaryPlan and _private_absolute(self.bundle),
                'ordinary_workspace_verified_inputs')
        pinned_sha(self.bundle_sha256)
        pinned_sha(self.approved_workspace_sha256)

    def preimage(self):
        return {'schema': _WORKSPACE_SCHEMA, 'plan': asdict(self.plan),
                'bundle_sha256': self.bundle_sha256}


class FixedOrdinaryWorkspaceCaller:
    """One native-owner directory and explicit project roots, no call arguments."""

    def __init__(self, *, original_directory, workspace_roots, resolve_verified_workspace):
        require(_private_absolute(original_directory) and callable(resolve_verified_workspace)
                and type(workspace_roots) is dict and workspace_roots
                and len(set(workspace_roots.values())) == len(workspace_roots)
                and all(_private_absolute(path) for path in workspace_roots.values()),
                'ordinary_workspace_owner_binding')
        self._directory = original_directory
        self._roots = {token(project): path for project, path in workspace_roots.items()}
        self._resolve = resolve_verified_workspace

    def observe_retained(self, *, metadata_only=False):
        """Read an exact already placed workspace under native custody; never place it."""
        inputs = self._resolve()
        require(type(inputs) is ReviewedOrdinaryWorkspace and inputs.plan.project in self._roots
                and digest(inputs.preimage()) == inputs.approved_workspace_sha256,
                'ordinary_workspace_verified_inputs')
        plan = inputs.plan
        root = self._roots[plan.project]
        target = root / plan.issue_identifier
        original = {**inputs.preimage(), 'workspace_root': str(root)}
        with _handoff_directory(self._directory) as fd:
            prior = _maybe_read(fd, _NATIVE_INTENT)
            prepared = _maybe_read(fd, _PREPARED)
            if prior is None and prepared is None:
                return None
            require(prior == wire(original) and prepared is not None,
                    'ordinary_workspace_original_unresolved')
            value = decode(prepared, limit=_LIMIT)
            require(type(value) is dict and value.keys() == {'stage', 'observation'}
                    and type(value['stage']) is str
                    and re.fullmatch(r'\.uif-workspace-[a-z0-9_]{8}', value['stage'])
                    and type(value['observation']) is dict,
                    'ordinary_workspace_stage_record')
            stage, observation = root / value['stage'], value['observation']
            require(not stage.exists() and not stage.is_symlink()
                    and target.is_dir() and not target.is_symlink(),
                    'ordinary_workspace_placement_ambiguous')
            require(type(metadata_only) is bool, 'ordinary_workspace_observation_mode')
            if metadata_only:
                # Original placement metadata is not a fresh clean-source claim.
                info = target.lstat()
                require(set(observation) == {'path','device','inode','git_config_sha256','prepared_tree_sha256'}
                        and target.resolve(strict=True) == target and stat.S_ISDIR(info.st_mode)
                        and info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700
                        and (info.st_dev,info.st_ino) == (observation['device'],observation['inode']),
                        'ordinary_workspace_retained_identity_changed')
                current = {**observation, 'path':str(target)}
                return {'workspace':current,'workspace_receipt_sha256':digest(current)}
            current = observe_clean_assignment_workspace(target, plan.attempt.source,
                                                         observation['git_config_sha256'])
            require(current == {**observation, 'path':str(target)}, 'ordinary_workspace_placement_changed')
            return {'workspace':current, 'workspace_receipt_sha256':digest(current)}

    def __call__(self):
        inputs = self._resolve()
        require(type(inputs) is ReviewedOrdinaryWorkspace and inputs.plan.project in self._roots
                and digest(inputs.preimage()) == inputs.approved_workspace_sha256,
                'ordinary_workspace_verified_inputs')
        plan, source = inputs.plan, inputs.plan.attempt.source
        root = self._roots[plan.project]
        target = root / plan.issue_identifier
        original = {**inputs.preimage(), 'workspace_root': str(root)}
        with _handoff_directory(self._directory) as fd:
            _lock(fd)
            prior = _maybe_read(fd, _NATIVE_INTENT)
            prepared = _maybe_read(fd, _PREPARED)
            if prior is None:
                require(prepared is None and not target.exists() and not target.is_symlink(),
                        'ordinary_workspace_target_occupied')
                _retain(fd, _NATIVE_INTENT, original)
                stage, observation = prepare_detached_workspace(root, inputs.bundle, inputs.bundle_sha256, source)
                _retain(fd, _PREPARED, {'stage':stage.name, 'observation':observation})
            else:
                require(prior == wire(original), 'ordinary_owner_original_changed')
                # Preparation has no durable stage identity until that receipt
                # exists. Never create another stage as an assumed recovery.
                require(prepared is not None, 'ordinary_workspace_stage_outcome_unknown')
                value = decode(prepared, limit=_LIMIT)
                require(value.keys() == {'stage', 'observation'}
                        and type(value['stage']) is str
                        and re.fullmatch(r'\.uif-workspace-[a-z0-9_]{8}', value['stage'])
                        and type(value['observation']) is dict, 'ordinary_workspace_stage_record')
                stage, observation = root / value['stage'], value['observation']
            if target.exists() or target.is_symlink():
                require(not stage.exists() and not stage.is_symlink(), 'ordinary_workspace_placement_ambiguous')
                result = observe_clean_assignment_workspace(target, source, observation['git_config_sha256'])
                require(result == {**observation, 'path':str(target)}, 'ordinary_workspace_placement_changed')
            else:
                result = place_prepared_workspace(root, stage, plan.issue_identifier, source, observation)
            return {'workspace':result, 'workspace_receipt_sha256':digest(result)}


@dataclass(frozen=True)
class ReviewedOrdinaryProvisioning:
    """Existing Control/Foo publisher resolver output with independent pins."""
    plan: OrdinaryPlan
    grant: FirstOrdinaryGrant
    workspace: bytes
    approved_sha256: str

    def verified(self):
        # This check only protects exact preimages. The installed owner resolver
        # authenticates independent approval and the native workspace receipt.
        require(type(self.plan) is OrdinaryPlan and type(self.grant) is FirstOrdinaryGrant
                and type(self.workspace) is bytes and len(self.workspace) <= _LIMIT,
                'ordinary_provisioning_verified_inputs')
        observation = decode(self.workspace, limit=_LIMIT)
        require(wire(observation) == self.workspace, 'ordinary_provisioning_workspace_original')
        original = {'plan':asdict(self.plan), 'grant':self.grant.body(), 'workspace':observation}
        require(digest(original) == pinned_sha(self.approved_sha256),
                'ordinary_provisioning_verified_inputs')
        return original, observation


class FixedOrdinaryProvisioningCaller:
    """Mount under an existing, verified Control/Foo writer with no call args."""

    def __init__(self, provisioner, *, original_directory, resolve_verified_provisioning):
        require(type(provisioner) is OrdinaryProvisioner and _private_absolute(original_directory)
                and callable(resolve_verified_provisioning), 'ordinary_provisioning_owner_entry')
        self._writer = provisioner
        self._directory = original_directory
        self._resolve = resolve_verified_provisioning

    def __call__(self):
        inputs = self._resolve()
        require(type(inputs) is ReviewedOrdinaryProvisioning, 'ordinary_provisioning_verified_inputs')
        original, observation = inputs.verified()
        with _handoff_directory(self._directory) as fd:
            _lock(fd)
            _retain(fd, _PUBLISH_INTENT, original)
            return self._writer(inputs.plan, inputs.grant, observation)
