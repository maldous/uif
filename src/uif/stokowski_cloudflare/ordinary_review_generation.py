"""Kernel evidence for the one enrolled Native Core process on Foo."""
from dataclasses import dataclass
import os
from pathlib import Path
import select
from uuid import UUID

from ..handoff_store import Hold, require


def _start_ticks(pid):
    raw = Path(f'/proc/{pid}/stat').read_bytes()
    # Linux field two (comm) can contain spaces and right parentheses.
    head, delimiter, fields = raw.rpartition(b') ')
    require(bool(delimiter) and head.startswith(f'{pid} ('.encode()), 'ordinary_core_generation_proc')
    try:
        ticks = int(fields.split()[19])  # starttime is field 22; fields starts at state (field 3).
    except (IndexError, ValueError):
        raise Hold('ordinary_core_generation_proc') from None
    require(ticks > 0, 'ordinary_core_generation_proc')
    return ticks


def validate_generation(owner):
    require(type(owner) is dict and set(owner) == {
        'unit', 'uid', 'boot_id', 'pid_namespace', 'pid', 'start_ticks',
    } and owner['unit'] == 'stokowski-foo.service' and type(owner['uid']) is int and owner['uid'] == 1000
        and all(type(owner[key]) is int and owner[key] > 0 for key in ('pid_namespace', 'pid', 'start_ticks'))
        and type(owner['boot_id']) is str and str(UUID(owner['boot_id'])) == owner['boot_id'],
        'ordinary_core_generation_identity')
    return owner


@dataclass(frozen=True)
class CoreReviewGenerationCustody:
    """The release binds the installed service manager reader, outside every request."""
    current_main_pid: object
    unit: str = 'stokowski-foo.service'

    def current(self):
        pid = os.getpid()
        require(self.unit == 'stokowski-foo.service' and callable(self.current_main_pid)
                and os.getresuid() == (1000, 1000, 1000) and self.current_main_pid() == pid
                and os.readlink('/proc/self') == str(pid), 'ordinary_core_generation_custody')
        identity = validate_generation({
            'unit': self.unit, 'uid': 1000, 'pid': pid, 'start_ticks': _start_ticks(pid),
            'pid_namespace': os.stat('/proc/self/ns/pid').st_ino,
            'boot_id': Path('/proc/sys/kernel/random/boot_id').read_text('ascii').strip(),
        })
        require(self.current_main_pid() == pid, 'ordinary_core_generation_custody')
        return identity

    def certified_death(self, previous):
        current = self.current()
        validate_generation(previous)
        require(current != previous and previous['boot_id'] == current['boot_id']
                and previous['pid_namespace'] == current['pid_namespace'], 'ordinary_core_generation_uncertain')
        try:
            pidfd = os.pidfd_open(previous['pid'])
        except ProcessLookupError:
            reason = 'pid-absent'
        except OSError:
            raise Hold('ordinary_core_generation_uncertain') from None
        else:
            try:
                poll = select.poll()
                poll.register(pidfd, select.POLLIN)
                events = poll.poll(0)
                if events and events[0][1] & select.POLLIN:
                    reason = 'process-exited'
                else:
                    require(not events and _start_ticks(previous['pid']) != previous['start_ticks'],
                            'ordinary_core_generation_uncertain')
                    reason = 'pid-reused'
            except OSError:
                raise Hold('ordinary_core_generation_uncertain') from None
            finally:
                os.close(pidfd)
        require(self.current() == current, 'ordinary_core_generation_custody')
        return current, reason
