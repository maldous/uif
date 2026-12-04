"""Read the protected author reservation at the installed Core boundary."""

from dataclasses import dataclass
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess

from .native_model_adapter import Unavailable
from .stokowski_trial_author_owner import TrialAuthorSource, _source_files


def installed_core_main_pid():
    """Read the fixed native system service identity through the host manager."""
    try:
        result = subprocess.run(
            ("/usr/bin/systemctl", "show", "stokowski-foo.service", "-p", "MainPID", "--value"),
            env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}, text=True,
            capture_output=True, check=True, timeout=3,
        )
        pid = int(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return pid if pid > 0 else None


@dataclass(frozen=True)
class CoreAuthorWorkspace:
    """The existing trial workspace and release-approved source paths."""

    workspace: Path
    issue_id: str
    identifier: str
    scope_sha256: str
    route_id: str
    source_commit: str
    preimages: tuple[tuple[str, str | None], ...]


def read_core_author_reservation(binding, publication, original):
    """Verify the current owning reservation and prepared edition, without effects.

    Call only after verifying the connecting PID belongs to the enrolled native
    service. The receiver still needs its atomic ownership/adoption operation.
    """
    selected = TrialAuthorSource(binding.source_commit, binding.preimages)
    _source_files(selected)
    if (
        not isinstance(binding.workspace, Path) or not binding.workspace.is_absolute()
        or binding.workspace.resolve() != binding.workspace
        or (original.issue_id, original.scope_sha256) != (binding.issue_id, binding.scope_sha256)
    ):
        raise Unavailable("Native trial workspace differs from the protected binding")

    directory = publication._open_scoped_directory(binding.workspace, (".stokowski",))
    try:
        def read(name):
            value = json.loads(publication._read_regular_bytes(name, max_bytes=1024 * 1024, dir_fd=directory))
            if type(value) is not dict:
                raise ValueError("Native trial workspace record is not an object")
            return value

        settlement = read("settlement.json")
        prepared = read("working-source.json")
    finally:
        os.close(directory)

    intent = settlement.get("provider_intent")
    retained = settlement.get("uif1359_trial_original")
    source = prepared.get("selection")
    resolved = prepared.get("resolved")
    branch = source.get("branch") if isinstance(source, dict) else None
    if branch is None and isinstance(resolved, dict):
        branch = resolved.get("branch")
    if (
        (settlement.get("issue_id"), settlement.get("identifier"), settlement.get("scope_sha256"),
         settlement.get("run"), settlement.get("attempt") or 0, settlement.get("state"),
         settlement.get("kind"), settlement.get("phase"))
        != (binding.issue_id, binding.identifier, binding.scope_sha256, original.run,
            original.attempt, "investigate", "worker", "report-unknown")
        or type(intent) is not dict or type(retained) is not dict
        or (intent.get("invocation"), intent.get("role"), intent.get("route_id"),
            intent.get("client"), intent.get("model"))
        != (original.invocation, "author", binding.route_id, "opencode",
            "baidu/ernie-5.5-flash-preview:free")
        or (retained.get("issue_id"), retained.get("identifier"), retained.get("scope"),
            retained.get("workspace"), retained.get("run"), retained.get("attempt"),
            retained.get("intent"), retained.get("disposition"))
        != (binding.issue_id, binding.identifier, binding.scope_sha256, str(binding.workspace),
            original.run, original.attempt, intent, "unresolved")
        or (prepared.get("issue_id"), prepared.get("scope_sha256"), prepared.get("run"),
            prepared.get("phase")) != (binding.issue_id, binding.scope_sha256, original.run, "prepared")
        or not isinstance(prepared.get("source_comment_id"), str) or not prepared["source_comment_id"]
        or type(source) is not dict
        or (source.get("repo"), source.get("commit")) != ("maldous/uif", binding.source_commit)
        or not isinstance(branch, str) or not re.fullmatch(r"[A-Za-z0-9_./-]+", branch)
        or ".." in PurePosixPath(branch).parts
    ):
        raise Unavailable("Native author reservation or prepared source does not match the original")
    return selected


def bind_core_trial_receiver(endpoint, binding, publication, owner, *, current_pid=installed_core_main_pid):
    """Use the current Core original on both sides of the protected author."""
    from dataclasses import replace

    from .stokowski_trial_author_owner import TrialAuthorOwner, bind_trial_author_owner
    from .stokowski_trial_author_transport import serve_trial_author

    if (
        type(binding) is not CoreAuthorWorkspace or type(owner) is not TrialAuthorOwner
        or (endpoint.issue_id, endpoint.scope_sha256, endpoint.client_uid)
        != (binding.issue_id, binding.scope_sha256, owner.publisher_uid)
        or not callable(current_pid)
    ):
        raise ValueError("Protected author receiver does not match the enrolled Core workspace")

    def reserve(original):
        selected = read_core_author_reservation(binding, publication, original)
        owner_source = owner.reserve(original)
        if owner_source is not None and owner_source != selected:
            raise Unavailable("Protected author reservation changed from the native source")
        return owner_source

    def adopt(original, source, invocation, files, process):
        if read_core_author_reservation(binding, publication, original) != source:
            raise Unavailable("Protected author adoption no longer matches native custody")
        owner.adopt(original, source, invocation, files, process)

    resolve = bind_trial_author_owner(replace(owner, reserve=reserve, adopt=adopt))

    def receive(connection):
        serve_trial_author(connection, endpoint, resolve, current_owner_pid=current_pid)

    return receive
