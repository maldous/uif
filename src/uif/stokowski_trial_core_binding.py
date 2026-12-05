"""Read the protected author reservation at the installed Core boundary."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess

from .native_model_adapter import Unavailable
from .provider_pool import ProviderRoute
from .stokowski_ordinary_openrouter import ExactOpenRouterOffer, exact_free_model
from .stokowski_trial_original import ORDINARY_FIELD
from .stokowski_trial_openrouter_readback import KEY_SHA256
from .stokowski_trial_author_owner import TrialAuthorSource, _source_files


_ORDINARY_UIF_ROOT = Path("/var/lib/uif-stokowski/native-core-workspaces/uif")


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


@dataclass(frozen=True)
class CoreAuthorScope:
    """Dormant authorization; Core chooses the exact base only on dispatch."""

    workspace: Path
    issue_id: str
    identifier: str
    scope_sha256: str
    route_id: str
    approved_paths: tuple[str, ...]
    publisher_uid: int


@dataclass(frozen=True)
class OrdinaryCoreAuthorScope(CoreAuthorScope):
    """Release-owned paths and exact route for an admitted ordinary issue."""

    route: ProviderRoute

    def __post_init__(self):
        if (
            self.workspace != _ORDINARY_UIF_ROOT / self.identifier
            or not re.fullmatch(r"UIF-[0-9]+", self.identifier)
            or self.identifier == "UIF-1374" or self.publisher_uid != 1000
            or type(self.route) is not ProviderRoute or self.route.route_id != self.route_id
            or (self.route.repository, self.route.provider, self.route.client)
            != ("maldous/uif", "openrouter", "opencode")
            or not exact_free_model(self.route.model)
            or self.route.credential_epoch_sha256 != KEY_SHA256
            or self.route.roles != frozenset({"author"})
        ):
            raise ValueError("Invalid ordinary Core author scope")


def _read_prepared_source(publication, workspace):
    directory = publication._open_scoped_directory(workspace, (".stokowski",))
    try:
        value = json.loads(publication._read_regular_bytes(
            "working-source.json", max_bytes=1024 * 1024, dir_fd=directory,
        ))
    finally:
        os.close(directory)
    if type(value) is not dict:
        raise Unavailable("Native prepared source record is unavailable")
    return value


def resolve_core_author_workspace(binding, publication, original):
    """Derive preimages from Core's exact Git base, never from dirty work."""
    if type(binding) is CoreAuthorWorkspace:
        return binding
    if type(binding) not in {CoreAuthorScope, OrdinaryCoreAuthorScope}:
        raise ValueError("Invalid dormant native author scope")
    workspace = binding.workspace
    if (
        workspace.resolve(strict=True) != workspace
        or (original.issue_id, original.scope_sha256) != (binding.issue_id, binding.scope_sha256)
        or type(binding.approved_paths) is not tuple or not binding.approved_paths
        or tuple(sorted(set(binding.approved_paths))) != binding.approved_paths
    ):
        raise Unavailable("Dormant author scope differs from the native original")
    metadata = workspace.stat()
    if metadata.st_uid != binding.publisher_uid or binding.publisher_uid <= 0:
        raise Unavailable("Dormant author checkout ownership differs")
    prepared = _read_prepared_source(publication, workspace)
    selection = prepared.get("selection")
    if type(selection) is not dict:
        raise Unavailable("Native source selection is unavailable")
    commit = selection.get("commit")
    if (
        (prepared.get("issue_id"), prepared.get("scope_sha256"), prepared.get("run"), prepared.get("phase"))
        != (original.issue_id, original.scope_sha256, original.run, "prepared")
        or (selection.get("repo"), selection.get("ref")) != ("maldous/uif", "refs/heads/develop")
        or not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit)
    ):
        raise Unavailable("Native prepared source differs from the enrolled trial")
    _source_files(TrialAuthorSource(commit, tuple((path, None) for path in binding.approved_paths)))

    identity = {"user": binding.publisher_uid, "group": metadata.st_gid, "extra_groups": ()}
    if os.getuid() == binding.publisher_uid and os.getgid() == metadata.st_gid:
        identity = {}

    def git(*args):
        return subprocess.run(
            ["/usr/bin/git", "--no-optional-locks", *args], cwd=workspace,
            env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1",
                 "GIT_CONFIG_GLOBAL": "/dev/null"}, capture_output=True, check=True, timeout=5,
            **identity,
        ).stdout

    if git("rev-parse", "HEAD^{commit}").decode().strip() != commit:
        raise Unavailable("Native prepared source checkout moved")
    if type(binding) is OrdinaryCoreAuthorScope:
        resolved = prepared.get("resolved") or selection
        if git("branch", "--show-current").decode().strip() != resolved.get("branch"):
            raise Unavailable("Native prepared source branch moved")
    preimages = []
    for path in binding.approved_paths:
        entries = git("--literal-pathspecs", "ls-tree", "-z", commit, "--", path)
        if not entries:
            preimages.append((path, None))
            continue
        metadata, name = entries.rstrip(b"\0").split(b"\t", 1)
        mode, kind, blob = metadata.split(b" ")
        if name.decode() != path or kind != b"blob" or mode not in {b"100644", b"100755"}:
            raise Unavailable("Native prepared path is not an ordinary Git file")
        object_id = blob.decode("ascii")
        if int(git("cat-file", "-s", object_id)) > 1024 * 1024:
            raise Unavailable("Native prepared source preimage exceeds its bound")
        preimages.append((path, sha256(git("cat-file", "blob", object_id)).hexdigest()))
    return CoreAuthorWorkspace(workspace, binding.issue_id, binding.identifier, binding.scope_sha256,
                               binding.route_id, commit, tuple(preimages))


def _verify_core_preimages(workspace, files):
    """Fail closed on partial adoption before another launch can be reserved."""
    scopes = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    for name, expected in files.items():
        path = PurePosixPath(name)
        directory = os.open(workspace, scopes)
        try:
            for part in path.parts[:-1]:
                child = os.open(part, scopes, dir_fd=directory)
                os.close(directory)
                directory = child
            try:
                fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                             dir_fd=directory)
            except FileNotFoundError:
                actual = None
            else:
                with os.fdopen(fd, "rb") as stream:
                    info = os.fstat(stream.fileno())
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                        raise Unavailable("Native author preimage is not an ordinary file")
                    contents = stream.read(1024 * 1024 + 1)
                if len(contents) > 1024 * 1024:
                    raise Unavailable("Native author preimage exceeds the approved bound")
                actual = sha256(contents).hexdigest()
            if actual != expected:
                raise Unavailable("Native author checkout changed; reconcile the original")
        except OSError as exc:
            raise Unavailable("Native author preimage is unavailable") from exc
        finally:
            os.close(directory)


def read_core_author_reservation(binding, publication, original):
    """Verify the current owning reservation and prepared edition, without effects.

    Call only after verifying the connecting PID belongs to the enrolled native
    service. The receiver still needs its atomic ownership/adoption operation.
    """
    ordinary_route = binding.route if type(binding) is OrdinaryCoreAuthorScope else None
    binding = resolve_core_author_workspace(binding, publication, original)
    selected = TrialAuthorSource(binding.source_commit, binding.preimages)
    preimages = _source_files(selected)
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
    if ordinary_route is None:
        retained_matches = type(retained) is dict and (
            retained.get("issue_id"), retained.get("identifier"), retained.get("scope"),
            retained.get("workspace"), retained.get("run"), retained.get("attempt"),
            retained.get("intent"), retained.get("disposition")
        ) == (binding.issue_id, binding.identifier, binding.scope_sha256, str(binding.workspace),
              original.run, original.attempt, intent, "unresolved")
    else:
        route = asdict(ordinary_route)
        route["roles"] = sorted(ordinary_route.roles)
        ordinary = settlement.get(ORDINARY_FIELD)
        try:
            offer = ExactOpenRouterOffer(**intent["openrouter_offer"])
        except (KeyError, ValueError, TypeError):
            raise Unavailable("Ordinary author intent has no exact provider endpoint") from None
        retained_matches = (
            (offer.model, offer.role) == (ordinary_route.model, "author")
            and retained is None and settlement.get("provider_receipt") is None
            and type(intent) is dict and intent.get("selected_route") == route
            and type(ordinary) is dict
            and (ordinary.get("issue_id"), ordinary.get("identifier"), ordinary.get("scope"),
                 ordinary.get("workspace"), ordinary.get("run"), ordinary.get("attempt"),
                 ordinary.get("intent"), ordinary.get("disposition"))
            == (binding.issue_id, binding.identifier, binding.scope_sha256, str(binding.workspace),
                original.run, original.attempt, intent, "unresolved")
        )
    if (
        (settlement.get("issue_id"), settlement.get("identifier"), settlement.get("scope_sha256"),
         settlement.get("run"), settlement.get("attempt") or 0, settlement.get("state"),
         settlement.get("kind"), settlement.get("phase"))
        != (binding.issue_id, binding.identifier, binding.scope_sha256, original.run,
            original.attempt, "investigate", "worker", "report-unknown")
        or type(intent) is not dict or not retained_matches
        or (intent.get("invocation"), intent.get("role"), intent.get("route_id"),
            intent.get("client"), intent.get("model"))
        != (original.invocation, "author", binding.route_id, "opencode",
            ordinary_route.model if ordinary_route is not None else "baidu/ernie-5.5-flash-preview:free")
        or (prepared.get("issue_id"), prepared.get("scope_sha256"), prepared.get("run"),
            prepared.get("phase")) != (binding.issue_id, binding.scope_sha256, original.run, "prepared")
        or not isinstance(prepared.get("source_comment_id"), str) or not prepared["source_comment_id"]
        or type(source) is not dict
        or (source.get("repo"), source.get("commit")) != ("maldous/uif", binding.source_commit)
        or not isinstance(branch, str) or not re.fullmatch(r"[A-Za-z0-9_./-]+", branch)
        or ".." in PurePosixPath(branch).parts
    ):
        raise Unavailable("Native author reservation or prepared source does not match the original")
    _verify_core_preimages(binding.workspace, preimages)
    return selected


def bind_core_trial_receiver(endpoint, binding, publication, owner, *, current_pid=installed_core_main_pid,
                             read_account=None, verify_before_adopt=None):
    """Use the current Core original on both sides of the protected author."""
    from dataclasses import replace

    from .stokowski_trial_author_owner import TrialAuthorOwner, bind_trial_author_owner
    from .stokowski_trial_author_transport import OrdinaryAuthorEndpoint, serve_trial_author

    if (
        type(binding) not in {CoreAuthorWorkspace, CoreAuthorScope, OrdinaryCoreAuthorScope} or type(owner) is not TrialAuthorOwner
        or (type(binding) in {CoreAuthorScope, OrdinaryCoreAuthorScope} and binding.publisher_uid != owner.publisher_uid)
        or (type(binding) is OrdinaryCoreAuthorScope) != (type(endpoint) is OrdinaryAuthorEndpoint)
        or (endpoint.issue_id, endpoint.scope_sha256, endpoint.client_uid)
        != (binding.issue_id, binding.scope_sha256, owner.publisher_uid)
        or not callable(current_pid)
        or (type(binding) is OrdinaryCoreAuthorScope and not callable(verify_before_adopt))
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
        exact = resolve_core_author_workspace(binding, publication, original)
        if verify_before_adopt is not None:
            verify_before_adopt(original)
        adopt_core_trial_postimages(exact, source, files, owner.publisher_uid)
        # The enrolled owner now records the completed adoption on this original.
        owner.adopt(original, source, invocation, files, process)

    resolve = bind_trial_author_owner(replace(owner, reserve=reserve, adopt=adopt))

    def receive(connection):
        serve_trial_author(connection, endpoint, resolve, current_owner_pid=current_pid,
                           read_account=read_account)

    return receive


def adopt_core_trial_postimages(binding, source, postimages, publisher_uid):
    """Publish checked files into the Core-owned workspace.

    Each rename is atomic. The caller retains the existing unsettled original
    across the batch, so interruption cannot be mistaken for a new attempt
    or a completed candidate.
    """
    from hashlib import sha256
    import stat
    import subprocess
    import uuid

    from .native_model_adapter import UnconfirmedTurn

    workspace = binding.workspace
    owner = workspace.stat()
    if (owner.st_uid != publisher_uid or type(postimages) is not tuple or not postimages
            or source.commit != binding.source_commit or source.preimages != binding.preimages):
        raise UnconfirmedTurn("Protected author adoption workspace changed")

    def head():
        identity = {"user": publisher_uid, "group": owner.st_gid, "extra_groups": ()} if os.geteuid() == 0 else {}
        if not identity and os.geteuid() != publisher_uid:
            raise UnconfirmedTurn("Protected author adoption has no owner identity")
        result = subprocess.run(
            ["/usr/bin/git", "--no-optional-locks", "rev-parse", "HEAD^{commit}"],
            cwd=workspace, env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent",
                                "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"},
            capture_output=True, check=True, text=True, timeout=5, **identity,
        )
        if result.stdout.strip() != source.commit:
            raise UnconfirmedTurn("Protected author checkout base changed")

    files = _source_files(source)
    if len({entry.path for entry in postimages}) != len(postimages):
        raise UnconfirmedTurn("Repeated protected author postimage")
    head()
    staged = []
    try:
        for entry in postimages:
            if entry.path not in files or files[entry.path] != entry.before_sha256:
                raise UnconfirmedTurn("Protected author postimage is outside the selected source")
            rel = PurePosixPath(entry.path)
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            directory = os.open(workspace, flags)
            try:
                info = os.fstat(directory)
                if (info.st_dev, info.st_ino) != (owner.st_dev, owner.st_ino):
                    raise UnconfirmedTurn("Protected author checkout identity changed")
                for piece in rel.parts[:-1]:
                    next_fd = os.open(piece, flags, dir_fd=directory)
                    os.close(directory)
                    directory = next_fd
                info = os.fstat(directory)
                if info.st_uid != publisher_uid or info.st_mode & 0o022:
                    raise UnconfirmedTurn("Protected author parent directory custody changed")
                try:
                    fd = os.open(rel.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
                except FileNotFoundError:
                    before, mode = None, 0o644
                else:
                    with os.fdopen(fd, "rb") as stream:
                        file = os.fstat(stream.fileno())
                        if (not stat.S_ISREG(file.st_mode) or file.st_nlink != 1
                                or file.st_uid != publisher_uid or file.st_mode & 0o7022):
                            raise UnconfirmedTurn("Protected author preimage is not an ordinary owned file")
                        content = stream.read(1024 * 1024 + 1)
                    if len(content) > 1024 * 1024:
                        raise UnconfirmedTurn("Protected author preimage exceeds its bound")
                    before, mode = sha256(content).hexdigest(), stat.S_IMODE(file.st_mode)
                if before != entry.before_sha256:
                    raise UnconfirmedTurn("Protected author preimage changed before adoption")
                temporary = ".stokowski-adopt-" + uuid.uuid4().hex
                fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=directory)
                staged.append((directory, temporary, rel.name))
                directory = None
                with os.fdopen(fd, "wb") as stream:
                    stream.write(entry.content)
                    os.fchown(stream.fileno(), publisher_uid, info.st_gid)
                    os.fchmod(stream.fileno(), mode)
                    stream.flush()
                    os.fsync(stream.fileno())
            finally:
                if directory is not None:
                    os.close(directory)
        for directory, temporary, name in staged:
            os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
    finally:
        for directory, temporary, _name in staged:
            try:
                os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError:
                pass
            finally:
                os.close(directory)
