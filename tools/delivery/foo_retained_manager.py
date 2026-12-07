"""Fixed Foo systemd connector for the protected retained cutover installer."""
from pathlib import Path
import subprocess

if __package__:
    from .commit_retained_cutover import UNIT
    from .plan_retained_unit_configuration import _pin
    from . import read_normal_effective_state as normal
else:
    from commit_retained_cutover import UNIT
    from plan_retained_unit_configuration import _pin
    import read_normal_effective_state as normal


SYSTEMCTL = "/usr/bin/systemctl"


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


class RetainedFooManager:
    """Only the fixed service. Call under the enrolled installer's exclusive lock."""

    def __init__(self, disk, *, custody_held):
        self.disk = disk
        self.custody_held = custody_held

    def _capture(self):
        fields = ("InvocationID", "FragmentPath", "DropInPaths", "ControlGroup", "Restart")
        argv = [SYSTEMCTL, "show", "--no-pager", *(f"--property={k}" for k in fields), UNIT]
        boot = Path("/proc/sys/kernel/random/boot_id")
        first = boot.read_text().strip()
        before = subprocess.check_output(argv, timeout=8)
        typed = normal._state()
        after = subprocess.check_output(argv, timeout=8)
        _require(before == after and first == boot.read_text().strip()
                 and len(before) < 32768, "effective manager changed during capture")
        extra = dict(row.split("=", 1) for row in before.decode().splitlines())
        _require(set(extra) == set(fields), "manager observation fields differ")
        return {**typed, **extra, "BootID": first}

    def _current(self):
        return self._capture()

    def effective_pin(self, expected_argv):
        before = self._current()
        files = self.disk.snapshot()
        paths = [before["FragmentPath"], *before["DropInPaths"].split()]
        commands = [(row[0], row[1], row[2]) for row in before["ExecStart"]]
        _require(not before["NeedDaemonReload"] and paths == sorted(files)
                 and commands == [(expected_argv[0], list(expected_argv), False)],
                 "effective manager does not select the complete pinned unit")
        after = self._current()
        _require(before == after, "manager changed during unit closure readback")
        return _pin(files)[1]

    def _effect(self, verb):
        _require(verb in ("stop", "start", "daemon-reload") and self.custody_held() is True,
                 "fixed manager action not in installer custody")
        args = [SYSTEMCTL, verb] if verb == "daemon-reload" else [SYSTEMCTL, verb, UNIT]
        subprocess.run(args, check=True, timeout=110, capture_output=True)

    def stop_exact(self, expected):
        now = self._current()
        _require(now == expected and now["ActiveState"] == "active"
                 and now["SubState"] == "running" and now["MainPID"] > 0
                 and now["Job"] == [0, "/"], "active invocation moved before stop")
        self._effect("stop")
        return self.stopped_original(expected)

    def stopped_original(self, before):
        now = self._current()
        stopped = (now["ActiveState"], now["SubState"]) in {
            ("inactive", "dead"), ("failed", "failed")}
        _require(stopped and (now["MainPID"], now["ControlPID"], now["Job"]) == (0, 0, [0, "/"])
                 and now["BootID"] == before["BootID"]
                 and now["ExecMainStartTimestampMonotonic"] == before["ExecMainStartTimestampMonotonic"]
                 and now["NRestarts"] == before["NRestarts"], "exact stopped invocation not verified")
        # On stopped units systemd can clear the cgroup path. Use the prior path.
        group = before["ControlGroup"]
        _require(group == "/system.slice/" + UNIT, "unexpected predecessor cgroup")
        cgroup = Path("/sys/fs/cgroup") / group.lstrip("/")
        if cgroup.exists():
            _require(all(not p.read_bytes().strip() for p in cgroup.rglob("cgroup.procs")),
                     "predecessor still has processes")
        _require(self._current() == now, "manager changed during stopped verification")
        return now

    def reload_stopped(self, before, *, argv, expected_pin):
        self.stopped_original(before)
        _require(_pin(self.disk.snapshot())[1] == expected_pin, "disk selection changed before reload")
        self._effect("daemon-reload")
        self.stopped_original(before)
        _require(self.effective_pin(argv) == expected_pin, "effective selection changed during reload")

    def start_exact(self, before, *, argv, expected_pin):
        self.stopped_original(before)
        _require(self.effective_pin(argv) == expected_pin, "loaded selection changed before start")
        self._effect("start")
        return self.observe_started(before, argv=argv, expected_pin=expected_pin)

    def observe_started(self, before, *, argv, expected_pin):
        """Reconcile the same start if the acknowledgement was lost; never start here."""
        after = self._current()
        _require(after["BootID"] == before["BootID"] and after["ActiveState"] == "active"
                 and after["SubState"] == "running" and after["MainPID"] > 0
                 and after["InvocationID"] not in ("", before["InvocationID"])
                 and after["ExecMainStartTimestampMonotonic"] > before["ExecMainStartTimestampMonotonic"]
                 and after["NRestarts"] == 0, "exact replacement startup unverified")
        _require(self.effective_pin(argv) == expected_pin and self._current() == after,
                 "effective replacement changed during startup readback")
        return after

    def observe_failed_start(self, before, *, argv, expected_pin):
        """Reconcile a known failed sole start without issuing another start."""
        after = self._current()
        _require(after["BootID"] == before["BootID"] and after["Restart"] == "no"
                 and (after["ActiveState"], after["SubState"]) in {("failed", "failed"), ("inactive", "dead")}
                 and after["ExecMainStartTimestampMonotonic"] > before["ExecMainStartTimestampMonotonic"]
                 and after["NRestarts"] == 0 and self.effective_pin(argv) == expected_pin,
                 "failed candidate invocation not reconciled")
        witnessed = after | {"ControlGroup": before["ControlGroup"]}
        self.stopped_original(witnessed)
        return witnessed
