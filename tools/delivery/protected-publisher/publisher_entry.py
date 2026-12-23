"""Bind custody only from the already-enrolled Foo publisher's native unit."""
import os
from pathlib import Path
import pwd
import re
import runpy
import stat


def native_actor(cgroup_text, uid, selected=None, *, recovery=False):
    if recovery:
        if selected is not None:
            raise RuntimeError("unexpected recovery issue parameter")
        unit = "uif-publisher-recovery.service"
    else:
        if type(selected) is not str or not re.fullmatch(r"UIF-[1-9][0-9]*", selected):
            raise RuntimeError("unsupported publisher issue")
        unit = f"uif-publish@{selected}.service"
    unified = [line[3:] for line in cgroup_text.splitlines() if line.startswith("0::")]
    if len(unified) != 1:
        raise RuntimeError("publisher cgroup unavailable")
    prefix = f"/user.slice/user-{uid}.slice/user@{uid}.service/"
    if not unified[0].startswith(prefix):
        raise RuntimeError("publisher not in enrolled user manager")
    parts = unified[0][len(prefix):].split("/")
    if parts[-1] != unit or any(not p.endswith(".slice") for p in parts[:-1]):
        raise RuntimeError("publisher is not the exact enrolled unit")
    return unit


def private_owned(path, uid, *, directory=False):
    status = path.stat(follow_symlinks=False)
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if (not expected(status.st_mode) or status.st_uid != uid or status.st_mode & 0o077
            or (not directory and status.st_nlink != 1)):
        raise RuntimeError("enrolled publisher source is not private")


class ReadbackOnly:
    def __init__(self, receiver):
        self._receiver = receiver

    def pending_originals(self, *, limit=64, after=0):
        return self._receiver.pending_originals(limit=limit, after=after)

    def pending_originals_snapshot(self):
        return self._receiver.pending_originals_snapshot()

    def next_recovery_batch(self, keys, *, lane, size):
        return self._receiver.next_recovery_batch(keys, lane=lane, size=size)

    def inspect(self, key):
        return self._receiver.inspect(key)

    def readback(self, *, authorize=None):
        return self._receiver.egress(authorize=authorize)

    def reconcile(self, key, verify, *, authorize=None):
        return self._receiver.reconcile(key, verify, authorize=authorize)


def enrolled_receiver(here, selected=None, *, recovery=False):
    """Source/distribution entry: test via fixtures, do not bypass on CLI input."""
    uid = os.geteuid()
    home = Path(pwd.getpwuid(uid).pw_dir)
    installed = home / ".local/share/uif/stock-1348/publish-next"
    if Path(here) != installed:
        raise RuntimeError("publisher is not the enrolled installed source")
    actor = native_actor(Path("/proc/self/cgroup").read_text(), uid, selected, recovery=recovery)
    private_owned(installed, uid, directory=True)
    source = installed / "custody_receiver.py"
    private_owned(source, uid)
    private_owned(installed / "publisher_entry.py", uid)
    private_owned(installed / "original_reentry.py", uid)
    private_owned(installed / "verify-test", uid)
    private_owned(installed / "finish-document", uid)
    private_owned(installed / "publish-document", uid)
    for issue,filename in (("UIF-1646","anqr_owner.py"),("UIF-1586","anqr_owner.py"),("UIF-1527","anqr_owner.py"),("UIF-1647","cix_owner.py"),("UIF-1653","cloud_owner.py")):
        owner=installed/filename
        # Generic original source routes are not enumerated by issue UUID;
        # validate every installed owner module before any invocation.
        if owner.exists() or owner.is_symlink() or selected==issue:
            private_owned(owner,uid)
    # OffMenu uses the same protected per-issue receiver; if installed,
    # ensure all owner-specific source modules retain existing custody.
    for filename in ("offmenu_enrollment.py","offmenu_owner.py","offmenu_owner_flow.py",
                     "offmenu_source_authority.py","offmenu_review_receipt.py","offmenu_validation.py",
                     "offmenu_windmill_transport.py","offmenu-owner-rpc.mjs",
                     "offmenu-owner-runtime.mjs","offmenu-owner-integration.mjs"):
        owner=installed/filename
        if owner.exists() or owner.is_symlink():
            private_owned(owner,uid)
    module = runpy.run_path(str(source))
    authority = module["Authority"](installed / "pr-receipts")
    receiver = module["EnrolledInvocationReceiver"](authority, actor, ttl_seconds=120)
    return ReadbackOnly(receiver) if recovery else receiver


def enrolled_recovery_receiver(here):
    return enrolled_receiver(here, recovery=True)
