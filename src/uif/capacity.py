"""Process-wide upper bound for independent issue operations."""

# Capacity for nested commands is measured separately from operation slots.
# A full test tree peaked at about 92 MiB and 12 tasks in two simultaneous
# sandboxes. Keep reserve for the service, Git, HTTP and concurrent growth.
from contextlib import contextmanager
from pathlib import Path
from threading import Condition


SLOTS = 64


class SandboxBudget:
    def __init__(self):
        self.changed = Condition()
        self.active = 0

    def available(self, group):
        for name, estimate, reserve in (
            ("memory", 128 * 1024**2, 512 * 1024**2),
            ("pids", 16, 2 * SLOTS + 32),
        ):
            maximum = (group / (name + ".max")).read_text().strip()
            if maximum == "max":
                continue
            current = int((group / (name + ".current")).read_text())
            if max(current, reserve + self.active * estimate) + estimate > int(maximum):
                return False
        return True

    @contextmanager
    def admit(self, check):
        path = Path("/proc/self/cgroup").read_text().strip().removeprefix("0::")
        group = Path("/sys/fs/cgroup") / path.lstrip("/")
        # A candidate's inner namespace has no host control-group mount.
        if not path.endswith("/uif.service"):
            yield
            return
        with self.changed:
            while not self.available(group):
                check()
                if not self.active:
                    raise RuntimeError("Insufficient service sandbox headroom")
                self.changed.wait(timeout=0.5)
            check()
            self.active += 1
        try:
            yield
        finally:
            with self.changed:
                self.active -= 1
                self.changed.notify_all()


sandboxes = SandboxBudget()
