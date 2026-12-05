"""Protected DynamicUser worker for the pinned free OpenCode author."""

from base64 import b64encode
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import re

from .native_model_adapter import OpenCodeCommand, OpenCodeProcess, OpenCodeTransport, opencode_agent
from .stokowski_opencode_systemd_credential import (
    SystemdOpenCodeBinding, SystemdOpenCodeCredentialUnavailable, bind_systemd_opencode_executor,
    _credential, _configuration,
)
from .stokowski_trial_author_owner import TrialAuthorSource, _source_files
from .stokowski_trial_author_transport import OrdinaryAuthorEndpoint, TrialAuthorEndpoint, _original
from .stokowski_ordinary_openrouter import ExactOpenRouterOffer, exact_free_model
from .stokowski_ordinary_openrouter_worker import ordinary_account

_MAX_FILE = 1024 * 1024
_MODEL = "baidu/ernie-5.5-flash-preview:free"
_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"


@dataclass(frozen=True)
class TrialOpenCodeWorker:
    """Static non-secret configuration supplied by the protected release."""

    endpoint: TrialAuthorEndpoint
    credential: SystemdOpenCodeBinding
    transport: OpenCodeTransport
    snapshot: Path
    source_commit: str | None


def _bounded_file(path):
    if path.is_symlink():
        raise ValueError("Trial source file is a symlink")
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError("Trial source path is not a regular file")
    with path.open("rb") as stream:
        content = stream.read(_MAX_FILE + 1)
    if len(content) > _MAX_FILE:
        raise ValueError("Trial source file exceeds bound")
    return content


def _snapshot(config, files, workspace):
    root = config.snapshot
    if (
        not root.is_absolute() or root.resolve(strict=True) != root
        or any(p.stat().st_uid != 0 or p.stat().st_mode & 0o022 for p in (root, *root.parents))
    ):
        raise ValueError("Trial snapshot is not protected")
    for name, digest in files.items():
        src = root / name
        if src.resolve() != src:
            raise ValueError("Trial snapshot path changed")
        data = _bounded_file(src)
        if (sha256(data).hexdigest() if data is not None else None) != digest:
            raise ValueError("Trial snapshot differs from the owner preimage")
        if data is not None:
            dest = workspace / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)


async def run_trial_opencode_worker(config, packet):
    """Execute the fixed route and return bounded postimages to the owner."""
    if type(config) is not TrialOpenCodeWorker:
        raise ValueError("Invalid protected OpenCode worker binding")
    ordinary = type(config.endpoint) is OrdinaryAuthorEndpoint
    required = {"original", "source", "prompt"} | ({"offer"} if ordinary else set())
    if set(packet) != required:
        raise ValueError("Invalid protected OpenCode worker request")
    original = _original(config.endpoint, packet["original"])
    source = TrialAuthorSource(packet["source"]["commit"], tuple(map(tuple, packet["source"]["preimages"])))
    files = _source_files(source)
    transport = config.transport
    if ordinary and (type(transport) is not OpenCodeTransport or not exact_free_model(transport.model)):
        raise ValueError("Ordinary author requires an exact enrolled free model")
    model = transport.model if ordinary else _MODEL
    cred = config.credential
    prompt = packet["prompt"]
    uid, gid = os.getuid(), os.getgid()
    unit = f"uif1374-author-{original.invocation}"
    runtime = Path("/run") / unit
    invocation = os.environ.get("INVOCATION_ID", "")
    if (
        (config.source_commit is not None and source.commit != config.source_commit) or not files
        or uid == 0 or uid == config.endpoint.client_uid
        or os.environ.get("RUNTIME_DIRECTORY") != str(runtime)
        or not re.fullmatch(r"[0-9a-f]{32}", invocation)
        or not isinstance(prompt, str) or not prompt.strip()
        or type(transport) is not OpenCodeTransport
        or (transport.provider, transport.model, transport.endpoint) != ("openrouter", model, _ENDPOINT)
        or transport.auxiliary_models
        or not 0 < transport.max_output_tokens <= 16384
        or (transport.executable, transport.binary_sha256, transport.configuration_sha256)
        != (str(cred.opencode_executable), cred.opencode_executable_sha256, cred.configuration_sha256)
    ):
        raise ValueError("Protected OpenCode worker binding differs from the original")

    workspace, home = runtime / "workspace", runtime / "home"
    workspace.mkdir(mode=0o700)
    for name in (".git", ".stokowski"):
        (workspace / name).mkdir(mode=0o700)
    for name in (".config", ".local/share", ".local/state", ".cache"):
        (home / name).mkdir(mode=0o700, parents=True, exist_ok=True)
    _snapshot(config, files, workspace)
    envelope = {"unit": unit, "original": asdict(original), "unit_invocation": invocation,
                "author_uid": uid, "source_commit": source.commit}
    try:
        binding = replace(cred, unit=unit + ".service", uid=uid, gid=gid, workspace=workspace, isolated_home=home)
        if ordinary:
            offer = ExactOpenRouterOffer(**packet["offer"])
            if (offer.model, offer.role) != (transport.model, "author"):
                raise SystemdOpenCodeCredentialUnavailable("Ordinary author endpoint changed")
            account = ordinary_account(offer, key=_credential(binding).encode("ascii"))
            cfg = json.loads(_configuration(binding))
            definition = cfg["provider"][transport.provider_id]
            expected = {"only": [offer.provider_slug], "allow_fallbacks": False, "require_parameters": True,
                        "max_price": {"prompt": 0, "completion": 0, "request": 0}}
            if (
                not account or account["remaining"] <= 0
                or set(cfg["provider"]) != {transport.provider_id}
                or cfg.get("model") != f"{transport.provider_id}/{offer.model}"
                or set(definition["models"]) != {offer.model}
                or definition["models"][offer.model]["options"]["provider"] != expected
            ):
                raise SystemdOpenCodeCredentialUnavailable("Ordinary author endpoint not qualified")
        execute = bind_systemd_opencode_executor(binding)
    except (SystemdOpenCodeCredentialUnavailable, ValueError, KeyError, TypeError):
        refusal = OpenCodeProcess(False, None, "", "protected OpenCode binding refused before start")
        return {**envelope, "process": asdict(refusal), "postimages": []}
    permission = "workspace-write"
    command = OpenCodeCommand(
        (transport.executable, "--standalone", "run", "--format", "json",
         "--model", f"{transport.provider_id}/{transport.model}", "--agent", opencode_agent(permission),
         "--title", "UIF native turn", "--archived", "--", prompt),
        transport.provider, transport.model, transport.endpoint, transport.timeout_seconds,
        transport.configuration_sha256, transport.account, transport.max_output_tokens,
        transport.binary_sha256, transport.provider_id, workspace, permission,
    )
    process = await execute(command)
    postimages = []
    if process.started and process.returncode == 0:
        for path in workspace.rglob("*"):
            relative = path.relative_to(workspace).as_posix()
            if path.is_symlink() or (not path.is_dir() and relative not in files):
                raise ValueError("Protected OpenCode worker produced an unapproved path")
        for name, digest in files.items():
            data = _bounded_file(workspace / name)
            observed = sha256(data).hexdigest() if data is not None else None
            if digest != observed:
                if data is None:
                    raise ValueError("Protected OpenCode worker deleted an approved path")
                postimages.append({"path": name, "before_sha256": digest,
                                   "content_base64": b64encode(data).decode("ascii")})
    return {**envelope, "process": asdict(process), "postimages": postimages}


def render_trial_opencode_worker(
    configuration: Path, configuration_sha256: str, package: Path, package_sha256: str,
) -> bytes:
    """Render a worker pinned to a protected configuration and package archive."""
    if (
        not configuration.is_absolute() or not package.is_absolute()
        or not all(re.fullmatch(r"[0-9a-f]{64}", value)
                   for value in (configuration_sha256, package_sha256))
    ):
        raise ValueError("Invalid protected OpenCode worker release pins")
    return f'''#!/usr/bin/python3 -I
import asyncio
from hashlib import file_digest, sha256
import json
from pathlib import Path
import stat
import sys

package = Path({str(package)!r})
if package.resolve(strict=True) != package:
    raise SystemExit("Protected OpenCode worker package is not canonical")
for parent in package.parents:
    info = parent.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise SystemExit("Protected OpenCode worker package parent is writable")
info = package.stat()
if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or info.st_nlink != 1:
    raise SystemExit("Protected OpenCode worker package is not root-owned")
with package.open("rb") as stream:
    if file_digest(stream, "sha256").hexdigest() != {package_sha256!r}:
        raise SystemExit("Protected OpenCode worker package digest differs")
sys.path.insert(0, str(package))
from uif.stokowski_trial_opencode_worker import run_trial_opencode_worker

path = Path({str(configuration)!r})
raw = path.read_bytes()
if sha256(raw).hexdigest() != {configuration_sha256!r}:
    raise SystemExit("Protected OpenCode worker configuration digest differs")
namespace = {{"__file__": str(path), "__name__": "_protected_opencode_worker"}}
exec(compile(raw, str(path), "exec"), namespace)
if sys.argv[1:] == ["--account-readback"]:
    from uif.stokowski_trial_openrouter_readback import observe
    print(json.dumps(observe(), ensure_ascii=True))
    raise SystemExit(0)
if sys.argv[1:]:
    raise SystemExit("Invalid protected OpenCode worker mode")
payload = sys.stdin.buffer.read(256 * 1024 + 1)
if len(payload) > 256 * 1024:
    raise SystemExit("Protected OpenCode worker input exceeds bound")
result = asyncio.run(run_trial_opencode_worker(namespace["worker"], json.loads(payload)))
print(json.dumps(result, ensure_ascii=True))
'''.encode("ascii")
