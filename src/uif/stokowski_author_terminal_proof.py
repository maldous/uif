"""Read-only Author terminal evidence from the retained Native checkout."""

from dataclasses import asdict
from hashlib import sha256
import os
from pathlib import Path
import stat

from .effect_authority import AuthorityIdentity, pinned_sha
from .handoff_store import decode, digest, require, wire
from .provider_pool import ProviderRoute
from .stokowski_cloudflare.shared_admission import NativeClaim
from .stokowski_native_author_receipt import (
    NativeAuthorReceipt,
    _filesystem_state, _open_root, _receipt_is_valid, _required_git,
    _state_projection, _tree_state, restore_native_author_receipt,
)
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission

_SCHEMA = "uif.native-author-only-terminal/1"
_LIMIT = 256 * 1024


def _core_report(workspace, receipt):
    """Read the exact Core report only when its saved result authenticates it.

    This establishes operational provenance, never a positive report verdict.
    Both files are read through the admitted directory and rechecked by the
    caller around the complete worktree observation.
    """
    root = _open_root(workspace, receipt.workspace_directory)
    parent = None
    try:
        try:
            parent = os.open('.stokowski', os.O_RDONLY | os.O_DIRECTORY |
                             os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=root)
        except FileNotFoundError:
            return None
        def read(name):
            with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                   dir_fd=parent), 'rb') as stream:
                before = os.fstat(stream.fileno())
                require(stat.S_ISREG(before.st_mode) and before.st_uid == os.geteuid()
                        and before.st_nlink == 1 and stat.S_IMODE(before.st_mode) & 0o077 == 0
                        and 0 < before.st_size <= _LIMIT, 'author_terminal_report_custody')
                raw = stream.read(_LIMIT + 1)
                def identity(st):
                    return (st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_nlink,
                            st.st_size, st.st_mtime_ns, st.st_ctime_ns)
                original = identity(before)
                require(len(raw) == before.st_size and original == identity(os.fstat(stream.fileno()))
                        == identity(os.stat(name, dir_fd=parent, follow_symlinks=False)),
                        'author_terminal_report_changed')
                return raw, original
        try:
            raw, report_identity = read('report.json')
        except FileNotFoundError:
            return None
        saved, record_identity = read('settlement.json')
        report, record = decode(raw, limit=_LIMIT), decode(saved, limit=_LIMIT)
        provider = record.get('provider_receipt')
        require(type(provider) is dict and record.get('report') == report
                and (record.get('issue_id'), record.get('identifier'), record.get('scope_sha256'),
                     record.get('state'), record.get('run'), record.get('attempt') or 0)
                == (receipt.issue_id, receipt.identifier, receipt.scope_sha256,
                    receipt.stage, receipt.run, receipt.attempt)
                and record.get('kind') == 'worker' and type(record.get('result_text')) is str
                and (provider.get('route_id'), provider.get('client'), provider.get('model'),
                     provider.get('role'), provider.get('invocation'), provider.get('session_id'))
                == (receipt.route_id, receipt.client, receipt.model, 'author',
                    receipt.invocation, receipt.session_id)
                and record.get('session_id') == receipt.session_id
                and type(provider.get('author_workspace_receipt')) is str,
                'author_terminal_report_binding')
        restored = restore_native_author_receipt(provider['author_workspace_receipt'].encode('ascii'),
            route=receipt.route, operation=receipt.invocation, session_id=receipt.session_id)
        require(restored == receipt, 'author_terminal_report_receipt')
        if receipt.route.provider == 'codex':
            from .stokowski_native_stock_author import StockNativeAuthorProof, stock_author_proof_matches
            from .stokowski_native_provider_runner import NativeStage
            try:
                proof = StockNativeAuthorProof(**provider['stock_author_proof'])
            except (KeyError, TypeError):
                require(False, 'author_terminal_report_result')
            stage = NativeStage(receipt.issue_id, receipt.identifier, receipt.stage, 'author',
                receipt.run, receipt.attempt, receipt.scope_sha256, 'auto', workspace)
            require(stock_author_proof_matches(proof, receipt.route, stage, receipt.invocation,
                    receipt.session_id) and proof.attempt == receipt.attempt
                    and proof.source_commit == receipt.base_commit
                    and proof.result_sha256 == sha256(record['result_text'].encode()).hexdigest(),
                    'author_terminal_report_result')
        return sha256(raw).hexdigest(), report_identity, record_identity
    finally:
        if parent is not None:
            os.close(parent)
        os.close(root)


def observe_author_candidate(workspace, receipt, *, expected_tree):
    """Fingerprint the admitted base and its approved product worktree edits."""
    require(isinstance(workspace, Path) and workspace.is_absolute()
            and workspace.resolve(strict=True) == workspace,
            "author_terminal_workspace_path")
    require(type(receipt) is NativeAuthorReceipt
            and _receipt_is_valid(receipt, receipt.route, receipt.operation, receipt.session_id),
            "author_terminal_workspace_receipt")

    report = _core_report(workspace, receipt)

    def snapshot():
        top = _required_git(workspace, "rev-parse", "--show-toplevel").rstrip("\n")
        head = _required_git(workspace, "rev-parse", "HEAD^{commit}").strip()
        tree = _required_git(workspace, "rev-parse", "HEAD^{tree}").strip()
        require(top == str(workspace) and head == receipt.base_commit and tree == expected_tree,
                "author_terminal_checkout_head")
        # Refuse hidden index flags and staged changes, and do not trust
        # user-configured diff commands or submodule ignore settings.
        index = _required_git(workspace, "ls-files", "-v", "-z").split("\0")[:-1]
        require(all(item.startswith("H ") for item in index), "author_terminal_index_flags")
        flags = ("--no-ext-diff", "--no-textconv", "--ignore-submodules=none",
                 "--no-renames", "--name-only", "-z")
        require(not _required_git(workspace, "diff", "--cached", *flags, head, "--"),
                "author_terminal_staged_changes")
        tracked = _required_git(workspace, "-c", "core.fileMode=true",
                                "diff", *flags, head, "--")
        # Include ignored files: this is the admitted isolated checkout,
        # not a developer directory with build outputs or scratch files.
        untracked = _required_git(workspace, "ls-files", "--others", "-z")
        # Native writes this exact operational sidecar during settlement;
        # it cannot mask a tracked change or an unapproved sibling.
        paths = tuple(filter(None, tracked.split("\0"))) + tuple(
            item for item in untracked.split("\0") if item and item not in
            ({".stokowski/settlement.json", ".stokowski/working-source.json"}
             | ({".stokowski/report.json"} if report is not None else set()))
        )
        require(len(paths) == len(set(path.casefold() for path in paths))
                and set(paths) == {state.path for state in receipt.changed},
                "author_terminal_unapproved_diffs")
        return head, tree

    head, tree = snapshot()
    postimages = {state.path: state for state in receipt.changed}
    actual = []
    for prior in receipt.preimage:
        current = _filesystem_state(workspace, receipt.workspace_directory, prior.path, receipt.max_file_bytes)
        expected = postimages.get(prior.path, prior)
        require(_tree_state(workspace, head, prior.path, receipt.max_file_bytes) == prior
                and current == expected and (current != prior) == (prior.path in postimages),
                "author_terminal_postimage_changed")
        if current != prior:
            actual.append(_state_projection(current))
    require(snapshot() == (head, tree), "author_terminal_checkout_moved")
    require(_core_report(workspace, receipt) == report, 'author_terminal_report_changed')
    value = {"schema": "uif.author-only-worktree/1", "head": head, "tree": tree,
             "directory": list(receipt.workspace_directory), "changed": actual}
    if report is not None:
        value['core_report_sha256'] = report[0]
    return digest(value)


def _read_original(workspace, directory, name):
    root = _open_root(workspace, directory)
    git_dir = retained = None
    try:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK
        git_dir = os.open(".git", flags, dir_fd=root)
        retained = os.open("uif-original-effects", flags, dir_fd=git_dir)
        info = os.fstat(retained)
        require(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700,
                "author_terminal_original_directory")
        with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                               dir_fd=retained), "rb") as stream:
            before = os.fstat(stream.fileno())
            require(stat.S_ISREG(before.st_mode) and before.st_uid == info.st_uid
                    and stat.S_IMODE(before.st_mode) == 0o600 and before.st_nlink == 1
                    and 0 < before.st_size <= _LIMIT,
                    "author_terminal_original_custody")
            raw = stream.read(_LIMIT + 1)
            def identity(st):
                return (st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_nlink,
                        st.st_size, st.st_mtime_ns, st.st_ctime_ns)
            require(len(raw) == before.st_size and identity(before) ==
                    identity(os.fstat(stream.fileno())) ==
                    identity(os.stat(name, dir_fd=retained, follow_symlinks=False)),
                    "author_terminal_original_changed")
            return raw
    finally:
        for fd in (retained, git_dir, root):
            if fd is not None:
                os.close(fd)


def read_author_terminal_proof(admission, claim, claim_request_id, original_sha256, *,
                               resolve_terminal_route, read_current_claim, no_start_baseline=None):
    """Independently re-read Native's exact retained terminal; return fingerprint.

    The enrolled caller supplies an authenticated, unexpired Native claim reader
    and the enrolled Author route resolver. The original request ID must match
    the canonical request derived from the authenticated current fence.
    No approval, workspace mutation, release, or Review is performed here.
    """
    pinned_sha(claim_request_id)
    pinned_sha(original_sha256)
    require(type(admission) is WritableNativeAuthorAdmission and type(claim) is NativeClaim,
            "author_terminal_authority")
    grant = admission.assignment
    fence = claim.lease.fence
    require(claim.project == admission.project
            and (claim.attempt_id,) == grant.attempts
            and (fence.scope, fence.source, fence.coordinator_epoch) ==
                (grant.scope, grant.source, grant.expected_coordinator_epoch)
            and read_current_claim(admission) == claim,
            "author_terminal_current_fence")
    identity = AuthorityIdentity(fence.authority_id, fence.deployment_sha256,
                                 fence.policy_sha256, fence.owner_session)
    require(grant.claim(identity).request_id == claim_request_id,
            "author_terminal_claim_request")
    name = claim_request_id + ".author-only-terminal"
    def read():
        return _read_original(admission.workspace, admission.workspace_directory, name)
    raw = read()
    value = decode(raw, limit=_LIMIT)
    require(wire(value) == raw and digest(value) == original_sha256
            and value["attempt_id"] == claim.attempt_id
            and value["fence"] == asdict(fence) and value["workspace"] == str(admission.workspace)
            and value["successor"] is None, "author_terminal_original_binding")
    if value["schema"] == "uif.native-author-only-no-start/1":
        from .stokowski_cloudflare.native_composition import workspace_recovery_digest

        require(value.keys() == {"schema", "attempt_id", "fence", "workspace",
                                 "successor", "candidate_sha256", "no_start"}
                and value["no_start"] in ("no-route", "confirmed-not-invoked")
                and no_start_baseline is not None, "author_terminal_no_start_binding")
        baseline = pinned_sha(no_start_baseline() if callable(no_start_baseline) else no_start_baseline)
        candidate = workspace_recovery_digest(admission.workspace, exclude_native_settlement=True)
        require(candidate == baseline == value["candidate_sha256"] and read() == raw
                and read_current_claim(admission) == claim, "author_terminal_no_start_changed")
        return candidate
    require(value.keys() == {"schema", "attempt_id", "fence", "provider_receipt", "workspace",
                             "successor", "candidate_sha256"}
            and value["schema"] == _SCHEMA and type(value["provider_receipt"]) is dict,
            "author_terminal_original_binding")
    provider = value["provider_receipt"]
    route = resolve_terminal_route(admission, provider)
    require(type(route) is ProviderRoute and route.roles == frozenset({"author"})
            and (route.repository, route.project_id, route.workspace_id) ==
                (grant.source.repository, grant.scope.key.project_id, grant.scope.key.workspace_id)
            and (provider.get("route_id"), provider.get("client"), provider.get("model"), provider.get("role")) ==
                (route.route_id, route.client, route.model, "author")
            and all(type(provider.get(k)) is str for k in
                    ("author_workspace_receipt", "invocation", "session_id")),
            "author_terminal_route")
    receipt = restore_native_author_receipt(provider["author_workspace_receipt"].encode("ascii"),
                                            route=route, operation=provider["invocation"],
                                            session_id=provider["session_id"])
    require((receipt.issue_id, receipt.identifier, receipt.scope_sha256, receipt.base_commit,
             receipt.workspace_directory, tuple(state.path for state in receipt.preimage)) ==
            (grant.scope.key.issue_id, admission.issue_identifier, grant.scope_sha256,
             grant.source.head, admission.workspace_directory, admission.approved_paths),
            "author_terminal_receipt_scope")
    candidate = observe_author_candidate(admission.workspace, receipt, expected_tree=grant.source.tree)
    require(candidate == value["candidate_sha256"] and read() == raw
            and read_current_claim(admission) == claim,
            "author_terminal_proof_changed")
    return candidate
