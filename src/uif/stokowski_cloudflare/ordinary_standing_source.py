"""Protected per-project source selection for standing native intake.

Control may choose an enrolled project name, but it cannot supply a repository,
checkout, bundle, or source pin.  The current source is selected from one
root-owned record and then independently re-observed by Native under its own
identity.  This is source discovery only: it neither approves an issue nor
acquires a shared claim.
"""

from dataclasses import asdict, dataclass
from pathlib import Path
import stat

from ..effect_authority import SourcePin, pinned_sha
from ..handoff_store import Hold, require
from ..quota_handoff import token
from .ordinary_admission_evidence import CurrentOrdinarySource
from .remote_authority import protected_record


INITIAL_SCHEMA = 'uif.ordinary-standing-source/1'
PUBLICATION_SCHEMA = 'uif.ordinary-standing-source/2'
MAINTENANCE_SCHEMA = 'uif.ordinary-standing-source-maintenance/1'


@dataclass(frozen=True)
class SourceAuthority:
    """Installed project-to-repository binding, not scheduler input."""

    repository: str

    def __post_init__(self):
        # SourcePin provides the canonical repository grammar without making a
        # synthetic caller-selected revision part of this binding.
        SourcePin(self.repository, 'develop', '0' * 40, '0' * 40, '0' * 40)


def _root(value):
    require(isinstance(value, Path) and value.is_absolute() and value != Path('/')
            and '..' not in value.parts, 'ordinary_standing_source_root')
    try:
        info = value.lstat()
    except OSError as error:
        raise Hold('ordinary_standing_source_root') from error
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
            'ordinary_standing_source_root')
    return value


def _authorities(value):
    require(type(value) is dict and bool(value), 'ordinary_standing_source_authorities')
    result = {}
    for project, authority in value.items():
        token(project)
        require(type(authority) is SourceAuthority and project not in result,
                'ordinary_standing_source_authorities')
        result[project] = authority
    return result


def _record(root, project, authority):
    # ``project`` is a token, therefore this cannot escape the fixed source
    # root or name a caller-controlled record path.
    record = protected_record(root / (project + '.json'))
    return parse_standing_source(record, project, authority), record.get('bundle_sha256')


def parse_standing_source(record, project, authority):
    fields = {'schema', 'project', 'source'}
    require(type(record) is dict and record.get('project') == project
            and type(record.get('source')) is dict, 'ordinary_standing_source_record')
    if record.get('schema') == PUBLICATION_SCHEMA:
        require(set(record) == fields | {'operation', 'release_sha256'}, 'ordinary_standing_source_record')
        pinned_sha(record['operation'])
        pinned_sha(record['release_sha256'])
    elif record.get('schema') == MAINTENANCE_SCHEMA:
        pins = {'operation', 'approval_sha256', 'bundle_sha256'}
        require(set(record) == fields | pins, 'ordinary_standing_source_record')
        for key in pins:
            pinned_sha(record[key])
    else:
        require(record.get('schema') == INITIAL_SCHEMA and set(record) == fields, 'ordinary_standing_source_record')
    try:
        source = SourcePin(**record['source'])
    except (TypeError, ValueError):
        raise Hold('ordinary_standing_source_record') from None
    require(asdict(source) == record['source'] and source.repository == authority.repository
            and source.branch == 'develop' and source.head == source.base,
            'ordinary_standing_source_record')
    return source


def bind_standing_source_selector(*, source_root, authorities, observe_source):
    """Return ``project -> CurrentOrdinarySource`` using installed bindings.

    ``observe_source`` is the authenticated Native evidence port.  It performs
    the current-ref probe and bundle streaming under UID1000; this selector
    deliberately cannot access another role's checkout or paths.  The source
    record is reread for every call, so a root-owner atomic record refresh is
    immediately visible without caching a release-specific pin.
    """
    root = _root(source_root)
    allowed = _authorities(authorities)
    require(callable(observe_source), 'ordinary_standing_source_native_port')

    def select(project):
        require(type(project) is str and project in allowed, 'ordinary_standing_source_project')
        source, bundle = _record(root, project, allowed[project])
        observed = observe_source(source)
        require(type(observed) is CurrentOrdinarySource and observed.source == source
                and observed.current_develop == source.base
                and (bundle is None or observed.bundle_sha256 == bundle),
                'ordinary_standing_source_native_mismatch')
        return observed

    return select
