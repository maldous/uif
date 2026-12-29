"""Local process and journal telemetry sampled by the existing observer."""

import math
import os
import shutil
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import IntFlag
from pathlib import Path

SAMPLE_SECONDS = 30
_STALE_SECONDS = 60  # Same threshold as the intake health finding.
_DISK_WARNING = 1024**3  # Same threshold as the storage health finding.


class MetricException(IntFlag):
    NONE = 0
    STALE_POLL = 1
    DISK_LOW = 2
    MEMORY_PRESSURE = 4


@dataclass(frozen=True)
class MetricsSample:
    at: datetime
    cpu_pct: float | None
    rss_bytes: int | None
    disk_free_bytes: int | None
    poll_age_s: float | None
    scans: int | None
    active: int | None
    exceptions: MetricException = MetricException.NONE


@dataclass(frozen=True)
class _CpuReading:
    pid: int
    at: datetime
    monotonic: float
    cpu_seconds: float


def _proc(path):
    if sys.platform != "linux":
        return ""
    try:
        with Path(path).open(encoding="ascii") as stream:
            return stream.read(256)
    except (OSError, UnicodeError):
        return ""


def _counter(value):
    return value if type(value) is int and 0 <= value <= 2**63 - 1 else None


def _rss_bytes():
    fields = _proc("/proc/self/statm").split()
    if len(fields) < 2:
        return None
    try:
        pages = _counter(int(fields[1]))
        page_size = os.sysconf("SC_PAGE_SIZE")
        return (
            _counter(pages * page_size) if pages is not None and page_size > 0 else None
        )
    except (OSError, ValueError):
        return None


def _memory_pressure():
    # PSI reports memory stalls measured by the kernel across the host.
    for line in _proc("/proc/pressure/memory").splitlines():
        fields = line.split()
        if fields[:1] != ["full"]:
            continue
        for field in fields[1:]:
            label, _, value = field.partition("=")
            if label == "avg10":
                try:
                    return 0 < float(value) <= 100
                except ValueError:
                    return False
    return False


def _disk_free(core, status):
    free = _counter(status.get("disk_free"))
    if free is not None:
        return free
    try:
        return _counter(shutil.disk_usage(core.journal.parent).free)
    except OSError:
        return None


def _poll_age(at, last_sync):
    if not isinstance(last_sync, str):
        return None
    try:
        stamp = datetime.fromisoformat(last_sync)
        if stamp.tzinfo is not None and stamp <= at:
            return (at - stamp).total_seconds()
    except (ValueError, OverflowError):
        pass
    return None


class MetricsSampler:
    """Track CPU deltas within one process and across adjacent observations."""

    def __init__(self, *, clock=None):
        self._clock = clock if clock is not None else lambda: datetime.now(UTC)
        self._previous = None

    def reset(self):
        self._previous = None

    def _cpu_pct(self, at):
        current = _CpuReading(os.getpid(), at, time.monotonic(), time.process_time())
        previous, self._previous = self._previous, current
        if previous is None or current.pid != previous.pid or current.at <= previous.at:
            return None
        elapsed = current.monotonic - previous.monotonic
        consumed = current.cpu_seconds - previous.cpu_seconds
        if not 0 < elapsed < 2 * SAMPLE_SECONDS or consumed < 0:
            return None
        percent = consumed / elapsed * 100
        return round(percent, 3) if math.isfinite(percent) else None

    def sample(self, core):
        # The display cache is unsuitable for telemetry. A failed read leaves
        # the status fields unavailable while independent host metrics survive.
        try:
            status = core.status()
        except (OSError, RuntimeError, TypeError, ValueError):
            status = {}
        at = self._clock().astimezone(UTC)
        cpu_pct = self._cpu_pct(at)
        poll_age = (
            None
            if status.get("state") == "standby"
            else _poll_age(at, status.get("last_sync"))
        )
        disk_free = _disk_free(core, status)
        exceptions = MetricException.NONE
        if poll_age is not None and poll_age > _STALE_SECONDS:
            exceptions |= MetricException.STALE_POLL
        if disk_free is not None and disk_free < _DISK_WARNING:
            exceptions |= MetricException.DISK_LOW
        if _memory_pressure():
            exceptions |= MetricException.MEMORY_PRESSURE
        return MetricsSample(
            at=at,
            cpu_pct=cpu_pct,
            rss_bytes=_rss_bytes(),
            disk_free_bytes=disk_free,
            poll_age_s=poll_age,
            scans=_counter(status.get("scans")),
            active=_counter(status.get("active")),
            exceptions=exceptions,
        )
