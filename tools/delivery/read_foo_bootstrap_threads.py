"""Compare a complete Native thread census to the reviewed idle call stacks.

The caller authenticates the diagnostic binary, launch selection and lock
holder. It supplies nonblocking observations without frame locals. This checks
current executor occupancy, not future admission or earlier remote effects.
"""
from dataclasses import asdict
from hashlib import sha256
import os
from pathlib import Path
import stat

from uif.effect_authority import pinned_sha
from uif.handoff_store import Hold, digest, require
from uif.stokowski_foo_admission_publication_transport import (
    ControlProcessIdentity, bind_control_systemd_identity,
)
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_isolation_stop_owner import _processes


def _source(name):
    if name == '<frozen runpy>':
        return 'frozen'
    path = Path(name)
    require(path.is_absolute() and str(path) == name and path.resolve(strict=True) == path,
            'foo_bootstrap_threads_source')
    for parent in path.parents:
        info = parent.lstat()
        require(info.st_uid == 0 and not info.st_mode & 0o022, 'foo_bootstrap_threads_source')
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022
                and 0 < info.st_size <= 4*1024*1024, 'foo_bootstrap_threads_source')
        raw = stream.read(info.st_size+1)
        def stable(st):
            return st.st_dev,st.st_ino,st.st_mode,st.st_uid,st.st_size,st.st_ctime_ns,st.st_mtime_ns
        require(len(raw) == info.st_size and stable(info) == stable(os.fstat(stream.fileno())) == stable(path.lstat()),
                'foo_bootstrap_threads_source')
        return sha256(raw).hexdigest()


def _tasks(pid, group):
    root = Path('/proc')/str(pid)
    require((root/'cgroup').read_text().splitlines() == ['0::'+group]
            and _processes(group) == (pid,), 'foo_bootstrap_threads_processes')
    members = tuple(sorted(int(p.name) for p in (root/'task').iterdir()))
    require(pid in members and 1 < len(members) <= 512 and members == tuple(sorted(
        int(v) for v in (Path('/sys/fs/cgroup')/group[1:]/'cgroup.threads').read_text().split())),
        'foo_bootstrap_threads_members')
    return members


def _sample(rows, pid, members, idle_pin):
    require(type(rows) is list and len(rows) == len(members), 'foo_bootstrap_threads_incomplete')
    profile, sources, workers, by_tid = [],{},[],{}
    for row in rows:
        require(type(row) is dict and type(row['pid']) is int and row['pid'] == pid
                and type(row['os_thread_id']) is int and row['os_thread_id'] in members
                and row['os_thread_id'] not in by_tid and type(row['frames']) is list
                and 0 < len(row['frames']) <= 128, 'foo_bootstrap_threads_incomplete')
        tid = row['os_thread_id']
        frames = []
        for frame in row['frames']:
            require(type(frame) is dict and not frame.get('locals')
                    and type(frame['filename']) is str and type(frame['name']) is str
                    and type(frame['line']) is int and frame['line'] > 0,
                    'foo_bootstrap_threads_frame')
            name = frame['filename']
            if name not in sources:
                sources[name] = _source(name)
            frames.append((name,frame['name'],frame['line'],sources[name]))
        chain = [function for _,function,_,_ in frames]
        if '_worker' in chain:
            require(chain == ['_worker','Thread.run','Thread._bootstrap_inner','Thread._bootstrap']
                    and frames[0][0].endswith('/concurrent/futures/thread.py') and tid != pid,
                    'foo_bootstrap_threads_executor_busy')
            workers.append(tid)
        profile.append((tid == pid,frames))
        by_tid[tid] = digest(frames)
    require(workers and digest(sorted(profile)) == idle_pin, 'foo_bootstrap_threads_not_idle')
    return len(workers),digest(sorted(by_tid.items()))


def bind_bootstrap_threads(*, intent, native_unit, native_identity, control_group,
                           idle_profile_sha256, read_stacks, verify_scope):
    """Return only counts and receipts. Require two complete unchanged readings."""
    require(type(intent) is HeldOverlayIntent and type(native_identity) is ControlProcessIdentity
            and native_identity.invocation == intent.predecessor_invocation
            and type(control_group) is str and control_group == '/system.slice/'+native_unit
            and callable(read_stacks) and callable(verify_scope), 'foo_bootstrap_threads_scope')
    observe = bind_control_systemd_identity(native_unit)
    pin = pinned_sha(idle_profile_sha256)
    pid = native_identity.pid

    def guarded():
        require(verify_scope() is True and observe() == native_identity, 'foo_bootstrap_threads_scope')
        return _tasks(pid,control_group)

    def read():
        try:
            members = guarded()
            first = _sample(read_stacks(pid),pid,members,pin)
            require(guarded() == members, 'foo_bootstrap_threads_changed')
            second = _sample(read_stacks(pid),pid,members,pin)
            require(guarded() == members and first == second, 'foo_bootstrap_threads_changed')
            return dict(schema='uif.foo-bootstrap-native-threads/1',
                        installation_sha256=intent.installation_sha256,
                        operation_sha256=intent.operation_sha256,native=asdict(native_identity),
                        unit=native_unit,threads=len(members),idle_executor_threads=first[0],
                        idle_profile_sha256=pin,thread_stacks_sha256=first[1],samples=2)
        except Hold:
            raise
        except (OSError,KeyError,TypeError,ValueError) as exc:
            raise Hold('foo_bootstrap_threads_unavailable') from exc
    return read
