"""Atomic protected actor-choice revisions, separate from issue approval.

The record selects eligible actors for future grants only.  It carries no
issue, source, scope, approval, grant, claim, or lease data.
"""
from dataclasses import asdict, dataclass
import fcntl
import os
from pathlib import Path
import stat
import tempfile

from ..effect_authority import pinned_sha
from ..handoff_store import digest, require, wire
from .ordinary_control_inputs import _absolute
from .remote_authority import protected_record


SCHEMA = 'uif.ordinary-actor-choice/1'
LIMIT = 32 * 1024
_CHOICES = frozenset({'foo', 'morgan', 'both', 'neither'})


@dataclass(frozen=True)
class ActorChoiceRevision:
    installation_sha256: str
    generation: int
    revision_sha256: str
    choices: dict

    def __post_init__(self):
        pinned_sha(self.installation_sha256)
        pinned_sha(self.revision_sha256)
        require(type(self.generation) is int and self.generation >= 0
                and type(self.choices) is dict
                and all(type(project) is str and type(choice) is str and choice in _CHOICES
                        for project, choice in self.choices.items()),
                'ordinary_actor_choice_revision')


def _projects(projects):
    require(not isinstance(projects, str), 'ordinary_actor_choice_projects')
    result = frozenset(projects)
    require(bool(result) and all(type(project) is str and project for project in result),
            'ordinary_actor_choice_projects')
    return result


def decode_actor_choice(record, *, installation_sha256, projects):
    """Validate one immutable, project-complete routing revision."""
    installation, allowed = pinned_sha(installation_sha256), _projects(projects)
    require(type(record) is dict and set(record) == {
        'schema', 'installation_sha256', 'generation', 'choices'}
        and record['schema'] == SCHEMA and record['installation_sha256'] == installation
        and type(record['generation']) is int and record['generation'] > 0
        and type(record['choices']) is dict and set(record['choices']) == allowed
        and all(type(choice) is str and choice in _CHOICES for choice in record['choices'].values()),
        'ordinary_actor_choice_shape')
    return ActorChoiceRevision(installation, record['generation'], digest(record), dict(record['choices']))


def default_actor_choice(*, installation_sha256, projects, choices):
    """A deterministic in-memory default when no optional revision is installed."""
    installation, allowed = pinned_sha(installation_sha256), _projects(projects)
    require(type(choices) is dict and set(choices) == allowed
            and all(type(choice) is str and choice in _CHOICES for choice in choices.values()),
            'ordinary_actor_choice_default')
    record = {'schema': SCHEMA, 'installation_sha256': installation, 'generation': 0,
              'choices': dict(choices)}
    return ActorChoiceRevision(installation, 0, digest(record), dict(choices))


def next_actor_choice(current, reviewed, *, expected_current_sha256, reviewed_sha256,
                      installation_sha256, projects):
    """Generation/CAS update with exact replay; never touches grant state."""
    installation, allowed = pinned_sha(installation_sha256), _projects(projects)
    require(digest(reviewed) == pinned_sha(reviewed_sha256), 'ordinary_actor_choice_review_pin')
    incoming = decode_actor_choice(reviewed, installation_sha256=installation, projects=allowed)
    if current is None:
        require(expected_current_sha256 is None and incoming.generation == 1,
                'ordinary_actor_choice_bootstrap')
    else:
        prior = decode_actor_choice(current, installation_sha256=installation, projects=allowed)
        if current == reviewed:
            return current
        require(digest(current) == pinned_sha(expected_current_sha256)
                and incoming.generation == prior.generation + 1,
                'ordinary_actor_choice_generation_conflict')
    return reviewed


def bind_actor_choice_reader(*, snapshot_path, installation_sha256, projects, defaults):
    """Read one protected revision, falling back only to the fixed supplied default."""
    path = _absolute(str(snapshot_path))
    installation, allowed = pinned_sha(installation_sha256), _projects(projects)
    fallback = default_actor_choice(installation_sha256=installation, projects=allowed, choices=defaults)

    def read():
        try:
            record = protected_record(path)
        except FileNotFoundError:
            return fallback
        return decode_actor_choice(record, installation_sha256=installation, projects=allowed)

    return read


def publish_actor_choice(*, snapshot_path, independently_reviewed_record, reviewed_sha256,
                         expected_current_sha256, installation_sha256, projects):
    """Root-custody CAS publisher for a reviewed operator revision only."""
    path = _absolute(str(snapshot_path))
    allowed = _projects(projects)
    require(os.getuid() == os.geteuid() == 0, 'ordinary_actor_choice_publisher')
    for parent in path.parents:
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
                'ordinary_actor_choice_custody')
    custody = path.parent.lstat()
    require(stat.S_IMODE(custody.st_mode) == 0o750 and custody.st_gid != 0,
            'ordinary_actor_choice_custody')
    lock_path = path.with_name(path.name + '.lock')
    fd = os.open(lock_path, os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_RDWR, 0o600)
    with os.fdopen(fd, 'rb') as lock:
        info = os.fstat(lock.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
                and stat.S_IMODE(info.st_mode) == 0o600, 'ordinary_actor_choice_lock')
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            current = protected_record(path)
        except FileNotFoundError:
            current = None
        incoming = next_actor_choice(current, independently_reviewed_record,
            expected_current_sha256=expected_current_sha256, reviewed_sha256=reviewed_sha256,
            installation_sha256=installation_sha256, projects=allowed)
        raw = wire(incoming)
        require(len(raw) <= LIMIT, 'ordinary_actor_choice_size')
        if current != incoming:
            temp_fd, tmp = tempfile.mkstemp(prefix='.actor-choice-', dir=path.parent)
            try:
                with os.fdopen(temp_fd, 'wb') as out:
                    os.fchown(out.fileno(), 0, custody.st_gid)
                    os.fchmod(out.fileno(), 0o640)
                    out.write(raw); out.flush(); os.fsync(out.fileno())
                os.replace(tmp, path)
            finally:
                Path(tmp).unlink(missing_ok=True)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        postimage = protected_record(path)
        revision = decode_actor_choice(postimage, installation_sha256=installation_sha256, projects=allowed)
        require(postimage == incoming, 'ordinary_actor_choice_postimage')
        return asdict(revision)
