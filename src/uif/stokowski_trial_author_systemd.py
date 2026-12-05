"""Protected DynamicUser process launcher for the enrolled author owner."""

from base64 import b64decode
from dataclasses import asdict, dataclass
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from uuid import uuid4
from tempfile import TemporaryFile

from .native_model_adapter import OpenCodeProcess, UnconfirmedTurn
from .stokowski_trial_author_owner import TrialAuthorExit, TrialAuthorPostimage

_CAPTURE_MAX = 2 * 1024 * 1024
_SYSTEMD_RUN = "/usr/bin/systemd-run"


@dataclass(frozen=True)
class TrialAuthorSystemd:
    worker: Path
    worker_sha256: str
    credential: Path
    timeout_seconds: int
    release_artifacts: tuple[tuple[Path, str], ...] = ()


def _trusted(path, *, executable=False, public=False):
    if not isinstance(path, Path) or not path.is_absolute() or path.resolve(strict=True) != path:
        return False
    metadata = path.stat()
    parents = tuple(parent.stat() for parent in path.parents)
    return (
        stat.S_ISREG(metadata.st_mode) and metadata.st_uid == 0
        and metadata.st_nlink == 1 and not metadata.st_mode & 0o022
        and (bool(metadata.st_mode & 0o001) if executable
             else bool(metadata.st_mode & 0o004) if public else not metadata.st_mode & 0o077)
        and all(parent.st_uid == 0 and not parent.st_mode & 0o022
                and (not (public or executable) or parent.st_mode & 0o001)
                for parent in parents)
        and re.fullmatch(r"/[A-Za-z0-9_./-]+", str(path)) is not None
    )


def bind_trial_author_systemd(binding):
    """Bind the release-pinned, root-owned worker and encrypted credential."""
    if (
        type(binding) is not TrialAuthorSystemd or os.geteuid() != 0
        or type(binding.timeout_seconds) is not int or not 1 <= binding.timeout_seconds <= 600
        or not isinstance(binding.worker_sha256, str)
        or not re.fullmatch(r"[0-9a-f]{64}", binding.worker_sha256)
        or type(binding.release_artifacts) is not tuple
        or any(type(row) is not tuple or len(row) != 2 for row in binding.release_artifacts)
        or not _trusted(binding.worker, executable=True) or not _trusted(binding.credential)
        or any(not isinstance(path, Path) or not isinstance(pin, str)
               or not re.fullmatch(r"[0-9a-f]{64}", pin) for path, pin in binding.release_artifacts)
    ):
        raise ValueError("Invalid protected systemd author binding")

    def launch(original, source, prompt, *, offer=None):
        if not re.fullmatch(r"[0-9a-f]{32}", original.invocation):
            raise ValueError("Invalid trial author invocation")
        if not _trusted(binding.worker, executable=True):
            return OpenCodeProcess(False, None, "", "protected author worker is not executable")
        with binding.worker.open("rb") as compiled:
            if file_digest(compiled, "sha256").hexdigest() != binding.worker_sha256:
                return OpenCodeProcess(False, None, "", "protected author worker pin changed")
        for path, pin in binding.release_artifacts:
            try:
                if not _trusted(path, public=True):
                    return OpenCodeProcess(False, None, "", "protected author artifact custody changed")
                with path.open("rb") as artifact:
                    if file_digest(artifact, "sha256").hexdigest() != pin:
                        return OpenCodeProcess(False, None, "", "protected author artifact pin changed")
            except OSError:
                return OpenCodeProcess(False, None, "", "protected author artifact unavailable")
        request = {"original": asdict(original), "source": asdict(source), "prompt": prompt}
        if offer is not None:
            request["offer"] = offer
        packet = json.dumps(request, ensure_ascii=True).encode("ascii")
        if len(packet) > 256 * 1024:
            return OpenCodeProcess(False, None, "", "protected author input exceeds bound")
        unit = f"uif1374-author-{original.invocation}"
        argv = (
            _SYSTEMD_RUN, "--wait", "--pipe", "--quiet", "--collect", f"--unit={unit}",
            "--property=DynamicUser=yes", "--property=ExitType=cgroup",
            "--property=KillMode=control-group", "--property=CapabilityBoundingSet=",
            "--property=NoNewPrivileges=yes", "--property=ProtectHome=yes",
            "--property=PrivateTmp=yes", "--property=MemoryMax=2G",
            "--property=TasksMax=64", "--property=LimitFSIZE=2097152",
            f"--property=RuntimeMaxSec={binding.timeout_seconds}",
            f"--property=RuntimeDirectory={unit}", "--property=RuntimeDirectoryMode=0700",
            f"--property=LoadCredentialEncrypted=openrouter-api-key:{binding.credential}",
            "--", str(binding.worker),
        )
        # --wait with ExitType=cgroup requires the complete service cgroup to
        # finish. Any unsuccessful or lost outer receipt is ambiguous.
        with TemporaryFile() as output, TemporaryFile() as errors:
            try:
                status = subprocess.run(argv, input=packet, stdout=output, stderr=errors,
                                        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                                        timeout=binding.timeout_seconds + 15, check=False)
            except (OSError, subprocess.TimeoutExpired):
                raise UnconfirmedTurn("Protected systemd author operation is uncertain") from None
            if status.returncode or output.tell() > _CAPTURE_MAX or errors.tell() > _CAPTURE_MAX:
                raise UnconfirmedTurn("Protected systemd author terminal receipt is unavailable")
            output.seek(0)
            try:
                value = json.loads(output.read(_CAPTURE_MAX))
                if value.pop("unit") != unit or value.pop("original") != asdict(original):
                    raise ValueError("Protected systemd author result identity changed")
                postimages = tuple(
                    TrialAuthorPostimage(path=row["path"], before_sha256=row["before_sha256"],
                                         content=b64decode(row["content_base64"], validate=True))
                    for row in value.pop("postimages")
                )
                process = OpenCodeProcess(**value.pop("process"))
                if process.started is False and process.returncode is None and not postimages:
                    if (value.get("source_commit") != source.commit
                            or type(value.get("author_uid")) is not int
                            or value["author_uid"] <= 0
                            or not isinstance(value.get("unit_invocation"), str)
                            or not re.fullmatch(r"[0-9a-f]{32}", value["unit_invocation"])):
                        raise ValueError("Protected author no-start identity differs")
                    return process
                return TrialAuthorExit(process=process, postimages=postimages,
                                       child_tree_gone=True, **value)
            except (KeyError, TypeError, ValueError):
                raise UnconfirmedTurn("Protected systemd author result is invalid") from None

    return launch


def bind_trial_account_systemd(binding):
    """Run the fixed metadata mode with the same reviewed worker and mount."""
    def read():
        try:
            if not _trusted(binding.worker, executable=True) or not _trusted(binding.credential):
                return None
            with binding.worker.open("rb") as stream:
                if file_digest(stream, "sha256").hexdigest() != binding.worker_sha256:
                    return None
            argv = (
                _SYSTEMD_RUN, "--wait", "--pipe", "--quiet", "--collect",
                f"--unit=uif1374-account-{uuid4().hex}",
                "--property=DynamicUser=yes", "--property=NoNewPrivileges=yes",
                "--property=ProtectHome=yes", "--property=ProtectSystem=strict",
                "--property=CapabilityBoundingSet=", "--property=RuntimeMaxSec=16",
                f"--property=LoadCredentialEncrypted=openrouter-api-key:{binding.credential}",
                "--", str(binding.worker), "--account-readback",
            )
            with TemporaryFile() as output:
                result = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=output,
                                        stderr=subprocess.DEVNULL, timeout=20, check=False,
                                        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
                if result.returncode or output.tell() > 4096:
                    return None
                output.seek(0)
                return json.loads(output.read(4096))
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return None
    return read
