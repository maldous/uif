"""Build a detached Publisher tree without changing the shared Custody tree."""

import ast
from dataclasses import dataclass
from hashlib import sha256
from importlib.util import resolve_name
from pathlib import Path
import re

from uif.effect_authority import pinned_sha
from uif.handoff_store import digest, require


INBOX = 'src/uif/stokowski_foo_admission_publisher_inbox.py'
FENCE = 'src/uif/stokowski_foo_retirement_fence.py'
UPDATES = {INBOX, FENCE}
_PACKAGE_MEMBER = re.compile(r'src/uif/(?:[a-zA-Z_][a-zA-Z_0-9]*/)*[a-zA-Z_][a-zA-Z_0-9]*\.py')
_IMPORT_ROOT = ast.dump(ast.parse('sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))').body[0])
_REQUIRED_IMPORTS = {
    'uif',
    'uif.effect_authority',
    'uif.handoff_store',
    'uif.stokowski_cloudflare.ordinary_native_evidence_transport',
    'uif.stokowski_cloudflare.ordinary_owner_transport',
    'uif.stokowski_foo_admission_publication_transport',
    'uif.stokowski_foo_normal_owner_configuration',
}


@dataclass(frozen=True)
class PublisherRetirementRelease:
    files: dict[str, bytes]
    closure: dict[str, str]


def _digest(raw):
    return sha256(raw).hexdigest()


def _root(path):
    require(isinstance(path, Path) and path.anchor == '/' and '..' not in path.parts
            and path.name == 'entry.py' and path.parent != Path('/'), 'foo_retirement_publisher_destination')
    return path.parent


def _imports(tree, *, package=None):
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            name = node.module or ''
            if node.level:
                require(package is not None, 'foo_retirement_publisher_entry_import_root')
                name = resolve_name('.' * node.level + name, package)
            names.add(name)
    return {name for name in names if name == 'uif' or name.startswith('uif.')}


def _verify_imports(names, members):
    for name in names:
        parts = name.split('.')
        root = 'src/' + '/'.join(parts)
        ancestors = {'src/' + '/'.join(parts[:count]) + '/__init__.py' for count in range(1, len(parts))}
        require(ancestors <= members and (root + '.py' in members or root + '/__init__.py' in members),
                'foo_retirement_publisher_required_import')


def render(*, selected_entry_path, successor_entry_path, selected_entry, retained_entry,
           installed, installed_sha256, incumbent_manifest_sha256, reviewed_inbox_predecessor, reviewed_successors,
           reviewed_successor_sha256):
    """Preserve selected source and apply only reviewed Inbox and fence changes.

    Package keys are relative to the selected entry's directory. The caller
    supplies a separately retained digest of the canonical map from ``entry.py``
    and the complete Python tree's relative paths to byte SHA-256, plus the two
    reviewed successor digests. Both entries remain byte-identical.
    """
    source_root, target_root = map(_root, (selected_entry_path, successor_entry_path))
    require(not source_root.is_relative_to(target_root) and not target_root.is_relative_to(source_root),
            'foo_retirement_publisher_destination')
    require(type(selected_entry) is type(retained_entry) is bytes and selected_entry == retained_entry,
            'foo_retirement_publisher_entry')
    entry_tree = ast.parse(selected_entry)
    require(sum(ast.dump(node) == _IMPORT_ROOT for node in entry_tree.body) == 1,
            'foo_retirement_publisher_entry_import_root')
    require(type(installed) is type(installed_sha256) is dict and installed.keys() == installed_sha256.keys()
            and {'src/uif/__init__.py', 'src/uif/effect_authority.py', 'src/uif/handoff_store.py', INBOX} <= installed.keys()
            and FENCE not in installed, 'foo_retirement_publisher_inventory')
    for name, raw in installed.items():
        require(type(name) is str and _PACKAGE_MEMBER.fullmatch(name) and type(raw) is bytes
                and _digest(raw) == pinned_sha(installed_sha256[name]), 'foo_retirement_publisher_installed_pin')
    require(digest({'entry.py': _digest(selected_entry), **installed_sha256}) == pinned_sha(incumbent_manifest_sha256),
            'foo_retirement_publisher_incumbent_manifest')
    _verify_imports(_REQUIRED_IMPORTS | _imports(entry_tree), installed.keys())
    require(type(reviewed_inbox_predecessor) is bytes and installed[INBOX] == reviewed_inbox_predecessor,
            'foo_retirement_publisher_reviewed_preimage')
    require(type(reviewed_successors) is type(reviewed_successor_sha256) is dict
            and reviewed_successors.keys() == reviewed_successor_sha256.keys() == UPDATES,
            'foo_retirement_publisher_successor_inventory')
    successor_imports = set()
    for name, raw in reviewed_successors.items():
        require(type(raw) is bytes and _digest(raw) == pinned_sha(reviewed_successor_sha256[name]),
                'foo_retirement_publisher_successor_pin')
        tree = ast.parse(raw, filename=name)
        compile(tree, name, 'exec')
        successor_imports.update(_imports(tree, package='uif'))
    _verify_imports(successor_imports, installed.keys() | reviewed_successors.keys())

    files = {str(target_root / name): raw for name, raw in (installed | reviewed_successors).items()}
    files[str(successor_entry_path)] = selected_entry
    return PublisherRetirementRelease(files, {path: _digest(raw) for path, raw in files.items()})
