"""Observe already approved, fresh Native Author admission.

This pre-claim adapter neither provisions a workspace nor promotes ordinary
no-write admission. Its inputs originate exclusively from the enrolled Control
decision, Native checkout custodian, and the existing shared authority. The
Core dispatch transaction must still acquire the exact pinned grant and
recheck the workspace before any write-capable client is invoked.
"""

from dataclasses import asdict, dataclass
import os
from pathlib import Path
import re
import stat
from uuid import UUID

from .effect_authority import AuthorityIdentity, pinned_sha
from .handoff_store import digest, require
from .native_model_adapter import Unavailable
from .stokowski_cloudflare.remote_authority import NativeAssignment
from .stokowski_native_author_receipt import _approved_paths

_UIF_PROJECT = "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0"
_UIF_REPO = "1447590493"


@dataclass(frozen=True)
class WritableNativeAuthorAdmission:
    """Independent Control decision; valid only after the live observer accepts it."""

    project: str
    issue_identifier: str
    assignment: NativeAssignment
    workspace: Path
    workspace_directory: tuple[int, int]
    approved_paths: tuple[str, ...]
    placement_sha256: str


def _placement(admission, workspace_root, native_uid, receipt):
    workspace = admission.workspace
    parent = workspace_root.lstat()
    info = workspace.lstat()
    require(
        type(receipt) is dict and receipt.keys() == {"workspace", "workspace_receipt_sha256"}
        and type(receipt["workspace"]) is dict
        and receipt["workspace"].keys()
        == {"path", "device", "inode", "git_config_sha256", "prepared_tree_sha256"}
        and digest(receipt["workspace"]) == receipt["workspace_receipt_sha256"] == admission.placement_sha256,
        "writable_author_placement_receipt",
    )
    observed = receipt["workspace"]
    require(
        workspace_root.resolve(strict=True) == workspace_root and stat.S_ISDIR(parent.st_mode)
        and parent.st_uid == native_uid and stat.S_IMODE(parent.st_mode) == 0o700
        and workspace == workspace_root / admission.issue_identifier
        and workspace.resolve(strict=True) == workspace and stat.S_ISDIR(info.st_mode)
        and info.st_uid == native_uid and stat.S_IMODE(info.st_mode) == 0o700
        and all(type(observed[key]) is int and observed[key] > 0 for key in ("device", "inode"))
        and (observed["path"], observed["device"], observed["inode"])
        == (str(workspace), info.st_dev, info.st_ino)
        and admission.workspace_directory == (info.st_dev, info.st_ino),
        "writable_author_workspace_identity",
    )
    pinned_sha(observed["git_config_sha256"])
    pinned_sha(observed["prepared_tree_sha256"])


def bind_native_author_admission(*, workspace_root, native_uid, native_identity, installation_sha256,
                                 read_control_decision, observe_grant, observe_workspace):
    """Bind Native's protected pre-claim readers; no new queue or mutation.

    The Control reader must resolve an independently approved workspace-write
    path decision, not an ordinary tracker status, static file alone, or
    current authority's allow_provider bit. Observe grant with the enrolled
    Native RemoteAuthority.observe_native_assignment port. Observe workspace
    with the exact same approved Native original's retained receipt.
    """
    installation = pinned_sha(installation_sha256)
    if (
        not isinstance(workspace_root, Path) or not workspace_root.is_absolute()
        or ".." in workspace_root.parts or type(native_uid) is not int or native_uid <= 0
        or type(native_identity) is not AuthorityIdentity
        or not all(callable(reader) for reader in (
            read_control_decision, observe_grant, observe_workspace,
        ))
    ):
        raise ValueError("Expected enrolled Writable Native Author input sources")

    def admission_for(project, issue_id, scope_sha):
        try:
            if (os.geteuid() != native_uid or project != "UIF" or type(issue_id) is not str
                    or str(UUID(issue_id)) != issue_id):
                return None
            pinned_sha(scope_sha)
            admission = read_control_decision(project, issue_id, scope_sha)
            require(type(admission) is WritableNativeAuthorAdmission
                    and admission.project == project
                    and type(admission.issue_identifier) is str
                    and re.fullmatch(r"UIF-[0-9]+", admission.issue_identifier)
                    and isinstance(admission.workspace, Path)
                    and admission.workspace == workspace_root / admission.issue_identifier
                    and type(admission.workspace_directory) is tuple
                    and len(admission.workspace_directory) == 2
                    and all(type(value) is int and value > 0 for value in admission.workspace_directory)
                    and type(admission.approved_paths) is tuple
                    and _approved_paths(admission.approved_paths) == admission.approved_paths,
                    "writable_author_control_decision")
            pinned_sha(admission.placement_sha256)
            assignment = admission.assignment
            require(
                type(assignment) is NativeAssignment
                and assignment.scope.key.issue_id == issue_id
                and assignment.scope.key.project_id == _UIF_PROJECT
                and assignment.scope.repository_id == _UIF_REPO
                and assignment.source.repository == "maldous/uif"
                and assignment.source.branch == "develop"
                and assignment.scope_sha256 == scope_sha
                and len(assignment.attempts) == 1 and assignment.previous is None
                and assignment.previous_completion_sha256 is None
                and assignment.first_intent_sha256 is None
                and assignment.expected_grant_sha256 is not None,
                "writable_author_assignment",
            )
            attempt = assignment.attempts[0]
            expected = {
                "authority": asdict(native_identity), "installation_sha256": installation,
                "coordinator_epoch": assignment.expected_coordinator_epoch, "state": "unclaimed",
            }
            grant = observe_grant(assignment, attempt)
            require(type(grant) is dict and grant == expected
                    and type(grant["coordinator_epoch"]) is int, "writable_author_grant_unverified")
            original = observe_workspace(admission)
            _placement(admission, workspace_root, native_uid, original)
            require(read_control_decision(project, issue_id, scope_sha) == admission,
                    "writable_author_decision_changed")
            return admission
        except (OSError, TypeError, ValueError, RuntimeError, KeyError, Unavailable):
            return None

    return admission_for
