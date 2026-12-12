"""Verify the reviewed source closure against a running Foo role's namespace."""

import ast
from hashlib import sha256
import os
from pathlib import Path
import re
import stat

from .effect_authority import pinned_sha
from .handoff_store import Hold, require

_ROLES = {'native', 'control', 'publisher', 'candidate', 'standby', 'source'}
_AUTHORITIES = {'candidate', 'standby'}
_PYTHON_FLAGS = {b'-B', b'-E', b'-I', b'-O', b'-OO', b'-P', b'-S', b'-s', b'-u'}
_FENCE_MODULE = 'stokowski_foo_retirement_fence.py'
_ROLE_MODULES = {
    'native': (
        'stokowski_foo_normal_source_transport.py', 'stokowski_foo_retirement_readback.py',
        'stokowski_cloudflare/launcher.py', 'stokowski_cloudflare/native_composition.py',
        'stokowski_cloudflare/ordinary_owner_dispatch.py', 'stokowski_foo_restart_settlement.py',
    ),
    'control': (
        'stokowski_cloudflare/assess_only_completion.py', 'stokowski_cloudflare/author_terminal_lifecycle.py',
        'stokowski_cloudflare/ordinary_completion_reconcile.py', 'stokowski_foo_normal_control_admission.py',
        'stokowski_foo_normal_control_completion.py',
    ),
    'publisher': ('stokowski_foo_admission_publisher_inbox.py',),
    'source': (
        'stokowski_foo_expired_plan.py', 'stokowski_foo_metadata_owner.py', 'stokowski_foo_metadata_site.py',
        'stokowski_foo_retirement_closure.py', 'stokowski_foo_retirement_custody.py',
        'stokowski_foo_retirement_material.py', 'stokowski_foo_retirement_owner.py',
        'stokowski_foo_retirement_stores.py', 'stokowski_foo_retirement_readback.py',
    ),
}
_CONFIG_PIN = 'UIF_FOO_NATIVE_CONFIG_SHA256'
_MAX_MEMBER = 4 * 1024 * 1024
_MAX_CLOSURE = 32 * 1024 * 1024
MAX_CLOSURE_MEMBERS = 512


def _path(value):
    require(type(value) is str and value.startswith('/') and not value.startswith('//')
            and value != '/' and str(Path(value)) == value and '..' not in Path(value).parts,
            'foo_retirement_closure_path')
    return Path(value)


def _root_protected(info):
    return info.st_uid == 0 and not info.st_mode & 0o022


def _protected_ancestors(path):
    for parent in path.parents:
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and _root_protected(info), 'foo_retirement_closure_parent')


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _entry(proc):
    with (proc / 'cmdline').open('rb') as stream:
        raw = stream.read(65537)
    require(0 < len(raw) <= 65536 and raw.endswith(b'\0'), 'foo_retirement_closure_argv')
    argv = raw[:-1].split(b'\0')
    require(re.fullmatch(rb'python(?:3(?:\.[0-9]+)?)?', os.path.basename(argv[0])) is not None,
            'foo_retirement_closure_python')
    index = 1
    while index < len(argv) and argv[index] in _PYTHON_FLAGS:
        index += 1
    if index < len(argv) and argv[index] == b'--':
        index += 1
    require(index < len(argv), 'foo_retirement_closure_argv')
    entry = _path(os.fsdecode(argv[index]))
    require(entry.suffix == '.py', 'foo_retirement_closure_python')
    return entry


def _read_member(path, namespace, pin, remaining):
    _protected_ancestors(path)
    opened = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    with os.fdopen(opened, 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and _root_protected(info) and info.st_nlink == 1
                and 0 < info.st_size <= min(_MAX_MEMBER, remaining), 'foo_retirement_closure_member')
        identity = _identity(info)
        namespaced = namespace / path.relative_to('/')
        require(_identity(path.lstat()) == _identity(namespaced.lstat()) == identity,
                'foo_retirement_closure_namespace')
        raw = stream.read(info.st_size + 1)
        require(len(raw) == info.st_size and sha256(raw).hexdigest() == pinned_sha(pin),
                'foo_retirement_closure_digest')
        require(_identity(os.fstat(stream.fileno())) == _identity(path.lstat())
                == _identity(namespaced.lstat()) == identity, 'foo_retirement_closure_changed')
    return raw


def _native_launch(raw, pin, native_socket):
    syntax = ast.parse(raw)
    expected = (str(_path(os.fspath(native_socket))), 0, 0)
    imports, assignments, sockets = set(), [], []
    for node in ast.walk(syntax):
        if isinstance(node, ast.Import):
            imports.update(alias.asname or alias.name for alias in node.names if alias.name == 'os')
        if isinstance(node, ast.keyword) and node.arg == 'expected_local_socket':
            bound = ast.literal_eval(node.value)
            require(type(bound) is tuple and len(bound) == 3
                    and type(bound[1]) is type(bound[2]) is int, 'foo_retirement_closure_native_socket')
            sockets.append(bound)
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant)
                        and target.slice.value == _CONFIG_PIN and isinstance(target.value, ast.Attribute)
                        and target.value.attr == 'environ' and isinstance(target.value.value, ast.Name)):
                    assignments.append((target.value.value.id, ast.literal_eval(node.value)))
    aliases = {'os', '_ordinary_role_os'}
    require(aliases <= imports and len(assignments) == 2
            and set(assignments) == {(alias, pinned_sha(pin)) for alias in aliases},
            'foo_retirement_closure_native_pin')
    require(sockets == [expected], 'foo_retirement_closure_native_socket')


def verify_retirement_closure(*, role, proc, members, native_pin, native_socket):
    """Require the launched entry and its independently approved source bytes."""
    try:
        require(role in _ROLES and isinstance(proc, Path) and proc.is_absolute()
                and type(members) is dict and 0 < len(members) <= MAX_CLOSURE_MEMBERS,
                'foo_retirement_closure_binding')
        paths = {_path(name): pin for name, pin in members.items()}
        entry = _entry(proc)
        expected = {entry}
        if role in _AUTHORITIES:
            expected.update(entry.with_name(name) for name in ('engine-bridge.mjs', 'authority.mjs'))
        else:
            packages = [path.parent for path in paths if path.name == _FENCE_MODULE and path.parent.name == 'uif']
            require(len(packages) == 1, 'foo_retirement_closure_package')
            package = packages[0]
            expected.update(package / module for module in (_FENCE_MODULE, *_ROLE_MODULES[role]))
        require(expected <= paths.keys(), 'foo_retirement_closure_entry')
        remaining = _MAX_CLOSURE
        for name, pin in paths.items():
            raw = _read_member(name, proc / 'root', pin, remaining)
            remaining -= len(raw)
            if role == 'native' and name == entry:
                _native_launch(raw, native_pin, native_socket)
        require(_entry(proc) == entry, 'foo_retirement_closure_changed')
        return True
    except Hold:
        raise
    except (OSError, TypeError, ValueError, SyntaxError, RecursionError):
        raise Hold('foo_retirement_closure_unavailable') from None
