#!/usr/bin/env python3
"""Manual owner-only no-echo input to the existing UIF credential directory."""
import getpass
import os
from pathlib import Path
import stat
import sys
import warnings

# Only the exact separate free-account candidates reviewed in this lane.
# Add another provider only under the existing explicit owner scope.
PROVIDERS = frozenset({"xkiro", "requesty", "groq", "zai", "bazaarlink", "zro", "septor", "gemini"})
ROOT = Path("/home/user/.config/uif")


def checked_target(root, provider):
    if provider not in PROVIDERS:
        raise ValueError("provider outside exact reviewed scope")
    info = root.lstat()
    if root.resolve() != root or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("existing owner-only directory unavailable")
    file = root / f"{provider}-delivery"
    if os.path.lexists(file):
        raise FileExistsError("existing credential preserved")
    return file


def write_new(root, provider, key):
    file = checked_target(root, provider)
    if not 16 <= len(key) <= 4096 or any(ch.isspace() or ord(ch) < 32 for ch in key):
        raise ValueError("invalid key format")
    fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o400)
    try:
        # The process owns this newly-created descriptor; no secret appears in
        # command arguments, environment, logs, shell history or stdout.
        with os.fdopen(fd, "wb") as out:
            os.fchmod(out.fileno(), 0o400)
            out.write(key.encode("utf-8") + b"\n")
            out.flush()
            os.fsync(out.fileno())
        dfd = os.open(root, os.O_DIRECTORY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
        result = file.lstat()
        if not stat.S_ISREG(result.st_mode) or result.st_uid != os.geteuid() or stat.S_IMODE(result.st_mode) != 0o400 or result.st_nlink != 1:
            raise RuntimeError("stored credential metadata differs")
    except Exception:
        # An uncertain write is retained, never silently removed/replayed.
        raise RuntimeError("credential write needs owner reconciliation") from None
    return file


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in PROVIDERS:
        raise SystemExit("Specify one reviewed provider: bazaarlink, gemini, groq, requesty, septor, xkiro, zai or zro. Never pass a key as an argument.")
    provider = sys.argv[1]
    if os.geteuid() != 1000 or Path.home() != Path("/home/user"):
        raise SystemExit("Run directly in the existing Foo owner account, not root or a remote job.")
    try:
        checked_target(ROOT, provider)
        tty = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
        try:
            if not os.isatty(tty):
                raise ValueError("owner terminal required")
        finally:
            os.close(tty)
        warnings.simplefilter("error", getpass.GetPassWarning)
        key = getpass.getpass(f"Paste the {provider} API key directly (hidden): ")
        file = write_new(ROOT, provider, key)
        del key
        # Verification is metadata only; no reread of credential contents.
        print(f"Owner-only credential retained at {file} (mode0400, UID1000); no activation.")
    except FileExistsError:
        raise SystemExit("Existing credential preserved. Reconcile the original; do not overwrite.") from None
    except (OSError, ValueError, RuntimeError, getpass.GetPassWarning):
        raise SystemExit("Secure entry stopped; reconcile any original before retry. No activation.") from None


if __name__ == "__main__":
    main()
