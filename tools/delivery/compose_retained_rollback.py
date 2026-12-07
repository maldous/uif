"""Render a checkpoint-aware wrapper for a pinned incumbent launcher."""
from hashlib import sha256
from pathlib import PurePosixPath
import re

_SHA = re.compile(r"[0-9a-f]{64}")


def _under(path, parent):
    if type(path) is not str:
        return False
    p = PurePosixPath(path)
    return str(p) == path and ".." not in p.parts and p.is_relative_to(parent) and p != parent


def render_rollback_launcher(*, original_path, original_sha256, startup_path,
                             startup_sha256, binder, binder_sha256):
    if (not _under(original_path, PurePosixPath("/opt/uif-stokowski"))
            or not _under(startup_path, PurePosixPath("/opt/uif-stokowski"))
            or not all(type(pin) is str and _SHA.fullmatch(pin) for pin in
                       (original_sha256, startup_sha256, binder_sha256))
            or type(binder) is not bytes or not 0 < len(binder) <= 65536
            or sha256(binder).hexdigest() != binder_sha256):
        raise ValueError("rollback input differs from reviewed closure")
    compile(binder, "retained_retry_holds.py", "exec", dont_inherit=True)
    rendered = (_WRAPPER.replace("@@ORIGINAL@@", repr((original_path, original_sha256)))
                        .replace("@@STARTUP@@", repr((startup_path, startup_sha256)))
                        .replace("@@BINDER@@", repr(binder)))
    compile(rendered, "retained-rollback-launch.py", "exec", dont_inherit=True)
    return rendered.encode()


_WRAPPER = '''"""Fixed retained rollback; preserve the incumbent CLI and original file locations."""
from hashlib import sha256
from pathlib import Path
import stat
import sys
import types

ORIGINAL = @@ORIGINAL@@
STARTUP = @@STARTUP@@
BINDER = @@BINDER@@


def pinned_original():
    path, digest = ORIGINAL
    item = Path(path).lstat()
    if not stat.S_ISREG(item.st_mode) or item.st_uid != 0 or item.st_mode & 0o022:
        raise RuntimeError("unprotected rollback launcher")
    raw = Path(path).read_bytes()
    if len(raw) > 65536 or sha256(raw).hexdigest() != digest:
        raise RuntimeError("rollback launcher pin differs")
    return raw


def wrap_pause_polling(install):
    def configure(orchestrator_type):
        install(orchestrator_type)
        # Import the binder under the incumbent's installed package after it
        # installed its pinned imports. Keep the original launcher on disk.
        name = "uif.stokowski_cloudflare._retained_rollback_binder"
        if name in sys.modules:
            raise RuntimeError("rollback binder already loaded")
        helper = types.ModuleType(name)
        helper.__package__ = "uif.stokowski_cloudflare"
        sys.modules[name] = helper
        exec(compile(BINDER, "retained-rollback-binder.py", "exec"), helper.__dict__)
        bind = helper.bind_retained_startup(*STARTUP)
        old_start = orchestrator_type.start

        async def start(owner):
            # Restore into the real cold owner, before startup cleanup or
            # the first tick. The binder restores every project pause first.
            bind(owner)
            return await old_start(owner)

        orchestrator_type.start = start
    return configure


def main():
    path, _ = ORIGINAL
    scope = {"__file__": path, "__name__": "_retained_incumbent"}
    exec(compile(pinned_original(), path, "exec"), scope)
    if not callable(scope.get("install_pause_polling")) or not callable(scope.get("cli")):
        raise RuntimeError("rollback launcher does not expose the reviewed pause seam")
    scope["install_pause_polling"] = wrap_pause_polling(scope["install_pause_polling"])
    scope["cli"]()


if __name__ == "__main__":
    main()
'''
