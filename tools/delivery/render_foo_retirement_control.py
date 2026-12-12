"""Render the six Control leaves required by the paused retirement fence."""

import ast
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from render_foo_control_entry_overlay import render as render_control_entry
from uif.effect_authority import pinned_sha
from uif.handoff_store import require


PREDECESSOR_MODULES = frozenset({
    'uif.stokowski_cloudflare.assess_only_completion',
    'uif.stokowski_cloudflare.author_terminal_lifecycle',
    'uif.stokowski_cloudflare.ordinary_completion_reconcile',
    'uif.stokowski_foo_normal_control_admission',
    'uif.stokowski_foo_normal_control_completion',
})
FENCE_MODULE = 'uif.stokowski_foo_retirement_fence'
SUCCESSOR_MODULES = PREDECESSOR_MODULES | {FENCE_MODULE}


@dataclass(frozen=True)
class ControlRetirementRelease:
    files: dict[str, bytes]
    closure: dict[str, str]


def _digest(raw):
    return sha256(raw).hexdigest()


def _absolute(path):
    return isinstance(path, Path) and path.anchor == '/' and '..' not in path.parts and path != Path('/')


def render(*, entry, entry_sha256, entry_path, package_root, installed,
           reviewed_predecessor, reviewed_successor, reviewed_successor_sha256):
    """Return detached source bytes and the Control retirement enrollment pins.

    Supply installed bytes for the five leaves from the exact predecessor entry's
    pinned paths. A leaf with local changes must receive its own reviewed overlay
    before it can be used here.
    """
    require(type(entry) is bytes and _digest(entry) == pinned_sha(entry_sha256),
            'foo_retirement_control_entry_pin')
    require(_absolute(entry_path) and entry_path.suffix == '.py' and _absolute(package_root)
            and package_root.name == 'uif' and not entry_path.is_relative_to(package_root),
            'foo_retirement_control_destination')
    for members, expected in ((installed, PREDECESSOR_MODULES),
                              (reviewed_predecessor, PREDECESSOR_MODULES),
                              (reviewed_successor, SUCCESSOR_MODULES)):
        require(type(members) is dict and members.keys() == expected
                and all(type(raw) is bytes and 0 < len(raw) <= 4 * 1024 * 1024 for raw in members.values()),
                'foo_retirement_control_members')
    require(type(reviewed_successor_sha256) is dict and reviewed_successor_sha256.keys() == SUCCESSOR_MODULES,
            'foo_retirement_control_successor_pins')

    statements = [node for node in ast.parse(entry).body if isinstance(node, ast.Assign)
                  and any(isinstance(target, ast.Name) and target.id == 'MODULES' for target in node.targets)]
    require(len(statements) == 1, 'foo_retirement_control_entry_table')
    prior = ast.literal_eval(statements[0].value)
    require(type(prior) is dict and PREDECESSOR_MODULES <= prior.keys() and FENCE_MODULE not in prior,
            'foo_retirement_control_entry_table')
    require(all(type(row) is dict and type(row.get('path')) is str for row in prior.values()),
            'foo_retirement_control_entry_table')
    require(all(not Path(row['path']).is_relative_to(package_root) and Path(row['path']) != entry_path
                for row in prior.values()), 'foo_retirement_control_destination')
    for name in PREDECESSOR_MODULES:
        require(_digest(installed[name]) == prior[name].get('sha256'),
                'foo_retirement_control_installed_pin')
        require(installed[name] == reviewed_predecessor[name],
                'foo_retirement_control_reviewed_preimage')

    files = {}
    replacements = {}
    for name in sorted(SUCCESSOR_MODULES):
        raw = reviewed_successor[name]
        pin = pinned_sha(reviewed_successor_sha256[name])
        require(_digest(raw) == pin, 'foo_retirement_control_successor_pin')
        path = str(package_root.joinpath(*name.split('.')[1:]).with_suffix('.py'))
        compile(raw, path, 'exec')
        files[path] = raw
        replacements[name] = {'path': path, 'sha256': pin, 'package': False}

    files[str(entry_path)] = render_control_entry(entry, expected_sha256=entry_sha256, replacements=replacements)
    return ControlRetirementRelease(files, {path: _digest(raw) for path, raw in files.items()})
