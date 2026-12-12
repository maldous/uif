"""Read absence from both enrolled authority stores during guarded retirement.

The caller supplies the independently enrolled paths and holds the exclusive
cooperative authority/Control/Native guard for the whole operation. This reader
neither acquires that exclusion nor proves process or enrollment identity.
SQLite's ordinary read-only connection includes committed WAL frames; immutable
mode must not be used. No database, journal, or checkpoint is created here.
"""
from contextlib import ExitStack, closing
from pathlib import Path
import os
import sqlite3
import stat
from uuid import UUID

from .effect_authority import pinned_sha
from .handoff_store import Hold, require


_ISSUE_TABLES = frozenset(('claims', 'grants', 'attempts', 'effects',
    'claim_generations', 'assessment_dispatch', 'provider_results'))
_NORMAL = frozenset(('normal_deliveries', 'normal_delivery_receipts'))
# Reviewed authority.mjs and source-overlay.mjs inventory. Unknown schemas fail
# closed, including tables with indirect subject bindings in JSON/fence columns.
_OTHER = frozenset(('_cf_KV', 'installation', 'authorizations', 'control', 'startup',
    'project_bindings', 'morgan_dispatch', 'receipts', 'completions',
    'historical_completions', 'recovery_entries', 'next_attempts',
    'assessment_attestations', 'review_bindings', 'carryovers', 'facts',
    'destination_results', 'budget_breaches', 'usage', 'usage_checkpoints',
    'source_attempts', 'source_recovery', 'source_paths', 'source_changes'))


def _custody(path, *, directory=False):
    require(isinstance(path, Path), 'foo_retirement_store_path')
    require(path.is_absolute() and path.resolve(strict=True) == path,
            'foo_retirement_store_alias')
    info = path.lstat()
    require((stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
            and info.st_uid == 0 and not info.st_mode & 0o022
            and (directory or info.st_nlink == 1), 'foo_retirement_store_custody')
    return (info.st_dev, info.st_ino, info.st_uid, info.st_gid,
            info.st_mode, info.st_nlink)


def _files(path):
    # SQLite may create a shared-memory sidecar even on a mode=ro connection.
    # Require the existing protected WAL pair instead of authorizing that effect.
    wal, shm, journal = (Path(str(path) + suffix) for suffix in ('-wal', '-shm', '-journal'))
    require(not journal.exists() and not journal.is_symlink(), 'foo_retirement_store_journal')
    found = {path: _custody(path)}
    found.update((parent, _custody(parent, directory=True)) for parent in path.parents)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        header = os.read(fd, 100)
        opened = os.fstat(fd)
        require((opened.st_dev, opened.st_ino) == found[path][:2],
                'foo_retirement_store_changed')
    finally:
        os.close(fd)
    require(len(header) == 100 and header[:16] == b'SQLite format 3\x00'
            and header[18:20] in (b'\x01\x01', b'\x02\x02'), 'foo_retirement_store_header')
    if header[18:20] == b'\x02\x02':
        found[wal] = _custody(wal)
        found[shm] = _custody(shm)
    elif any(p.exists() or p.is_symlink() for p in (wal, shm)):
        raise Hold('foo_retirement_store_wal_pair')
    return found


def _quote(name):
    return '"' + name.replace('"', '""') + '"'


def _verify(db, *, role, issue_id, installation, epoch):
    schema = db.execute("SELECT name,type,sql FROM sqlite_schema WHERE substr(name,1,7) != 'sqlite_'").fetchall()
    require(all(kind in ('table', 'index') and not (sql or '').lstrip().upper().startswith('CREATE VIRTUAL')
                for _, kind, sql in schema), 'foo_retirement_store_schema')
    tables = {name for name, kind, _ in schema if kind == 'table'}
    require(_ISSUE_TABLES | {'installation', 'control'} <= tables
            and tables <= _ISSUE_TABLES | _NORMAL | _OTHER,
            'foo_retirement_store_schema')
    normal = tables & _NORMAL
    require(normal == _NORMAL if role == 'candidate' else normal in (frozenset(), _NORMAL),
            'foo_retirement_store_normal_schema')
    require(db.execute('SELECT singleton,realm FROM installation').fetchall() == [(1, installation)],
            'foo_retirement_store_installation')
    controls = db.execute('SELECT singleton,epoch,stopped FROM control').fetchall()
    require(len(controls) == 1 and controls[0][0] == 1
            and type(controls[0][1]) is int and controls[0][2] in (0, 1)
            and (controls[0][1:] == (epoch, 0) if role == 'candidate'
                 else 0 < controls[0][1] <= epoch), 'foo_retirement_store_epoch')
    for table in sorted(tables):
        columns = [row[1] for row in db.execute('PRAGMA table_info(' + _quote(table) + ')')]
        if table == '_cf_KV':
            # Existing local stores retain this legacy table. Treat its BLOBs
            # like other indirect bindings, never as authority for new work.
            require(columns == ['key', 'value'], 'foo_retirement_store_kv_schema')
        if table in _ISSUE_TABLES | _NORMAL:
            require('issue' in columns, 'foo_retirement_store_issue_schema')
            # Native issueKey is workspace UUID + ':' + issue UUID. The suffix
            # comparison also covers any independently enrolled workspace.
            row = db.execute('SELECT 1 FROM ' + _quote(table) +
                ' WHERE issue=? OR substr(issue, -?)=? LIMIT 1',
                (issue_id, len(issue_id) + 1, ':' + issue_id)).fetchone()
            require(row is None, 'foo_retirement_store_subject_present')
        # Conservatively reject indirect retained bindings as well. Never emit
        # row bodies or payloads; an unreadable/unknown binding is not absence.
        if table not in ('installation', 'control'):
            expression = ' OR '.join('instr(CAST(' + _quote(column) + ' AS TEXT),?)>0'
                                     for column in columns)
            require(expression and db.execute('SELECT 1 FROM ' + _quote(table) +
                ' WHERE ' + expression + ' LIMIT 1', (issue_id,) * len(columns)).fetchone() is None,
                'foo_retirement_store_subject_present')


def verify_retirement_stores(*, databases, issue_id, installation, epoch):
    """Return True for guarded absence; raise Hold for uncertainty or any row.

    Both stores must share the supplied installation. The candidate must have
    the supplied active epoch; standby may retain an older epoch, never a newer
    one. The
    parked schema may omit both normal-delivery tables, never just one. Paths,
    listener/process identities and the encompassing exclusion remain the
    caller's independently enrolled responsibility. Transactions are bounded by
    SQLite's 250ms busy timeout and a finite VM-step budget per store.
    """
    try:
        require(type(databases) is dict and set(databases) == {'candidate', 'standby'},
                'foo_retirement_store_bindings')
        require(type(issue_id) is str and str(UUID(issue_id)) == issue_id,
                'foo_retirement_store_issue')
        pinned_sha(installation)
        require(type(epoch) is int and epoch > 0, 'foo_retirement_store_epoch')
        paths = list(databases.values())
        before = [_files(path) for path in paths]
        require(before[0][paths[0]][:2] != before[1][paths[1]][:2], 'foo_retirement_store_alias')
        with ExitStack() as stack:
            for (role, path), files in zip(databases.items(), before, strict=True):
                db = stack.enter_context(closing(sqlite3.connect(path.as_uri() + '?mode=ro',
                    uri=True, timeout=0.25, isolation_level=None)))
                db.enable_load_extension(False)
                db.execute('PRAGMA trusted_schema=OFF')
                db.execute('PRAGMA query_only=ON')
                require(db.execute('PRAGMA query_only').fetchone() == (1,),
                        'foo_retirement_store_query_only')
                remaining = [10000]
                def bounded():
                    remaining[0] -= 1
                    return remaining[0] <= 0
                db.set_progress_handler(bounded, 1000)
                db.execute('BEGIN')
                _verify(db, role=role, issue_id=issue_id, installation=installation, epoch=epoch)
                require(_files(path) == files, 'foo_retirement_store_changed')
            # Keep both snapshots open until all observations and custody agree.
            require(all(_files(path) == files for path, files in zip(paths, before, strict=True)),
                    'foo_retirement_store_changed')
        return True
    except Hold:
        raise
    except (OSError, sqlite3.Error, ValueError, TypeError) as error:
        raise Hold('foo_retirement_store_unavailable') from error
