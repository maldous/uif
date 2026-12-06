"""Create-only hosted completion evidence under the enrolled worker identity."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat

from .native_model_adapter import UnconfirmedTurn


def _identity(packet):
    turn = packet["turn"]
    operation = turn["invocation"]
    prompt_sha = packet["prompt_sha256"]
    if not re.fullmatch(r"[0-9a-f]{32}", operation) or not re.fullmatch(r"[0-9a-f]{64}", prompt_sha):
        raise ValueError("Hosted completion identity invalid")
    identity = {"turn": turn, "scope": packet["scope"], "prompt_sha256": prompt_sha}
    if "offer" in packet:
        identity["offer"] = packet["offer"]
    if "enrollment" in packet:
        enrollment = packet["enrollment"]
        if (
            type(enrollment) is not dict
            or set(enrollment) != {"route_id", "account_sha256", "credential_epoch_sha256", "source_sha256"}
            or not all(type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value)
                       for key, value in enrollment.items() if key != "route_id")
            or not isinstance(enrollment["route_id"], str) or not enrollment["route_id"]
        ):
            raise ValueError("Hosted completion enrollment invalid")
        identity["enrollment"] = enrollment
    return operation, identity


class CompletionCapture:
    def __init__(self, root: Path):
        self.root = root

    def _directory(self):
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            os.close(fd)
            raise PermissionError("Hosted completion custody differs")
        return fd

    def assert_unused(self, packet):
        operation, _ = _identity(packet)
        directory = self._directory()
        try:
            try:
                os.stat(operation + ".json", dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                return
            raise UnconfirmedTurn("hosted-original-already-captured")
        finally:
            os.close(directory)

    def reserve(self, packet):
        """Fence this invocation before any upstream submission."""
        operation, identity = _identity(packet)
        directory = self._directory()
        try:
            self.assert_unused(packet)
            try:
                fd = os.open(operation + ".intent",
                             os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=directory)
            except FileExistsError:
                raise UnconfirmedTurn("hosted-original-already-captured") from None
            with os.fdopen(fd, "wb") as stream:
                stream.write(json.dumps(identity, sort_keys=True).encode())
                stream.flush()
                os.fsync(stream.fileno())
            os.fsync(directory)
        finally:
            os.close(directory)

    def retain(self, packet, response):
        operation, identity = _identity(packet)
        raw = json.dumps({"identity": identity, "response": response}, sort_keys=True).encode()
        if len(raw) > 512 * 1024:
            raise UnconfirmedTurn("hosted-capture-size")
        directory = self._directory()
        try:
            name = operation + ".json"
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.fsync(directory)
        finally:
            os.close(directory)
        return sha256(raw).hexdigest()

    def read(self, packet):
        operation, identity = _identity(packet)
        directory = self._directory()
        try:
            fd = os.open(operation + ".json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600:
                    raise PermissionError("Hosted completion bytes have wrong custody")
                raw = stream.read(512 * 1024 + 1)
            if len(raw) > 512 * 1024:
                raise ValueError("Hosted completion capture exceeds its bound")
        finally:
            os.close(directory)
        row = json.loads(raw)
        if row.get("identity") != identity or type(row.get("response")) is not dict:
            raise ValueError("Hosted completion capture does not bind the original")
        return row["response"]
