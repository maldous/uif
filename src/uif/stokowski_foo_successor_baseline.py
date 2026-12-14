"""Pinned pre-cutover successor inventory, rendered without storage effects.

The installer captures the input with ``snapshot_bootstrap_inventory`` while
its existing exclusion is held.  This module only renders that exact snapshot
for a root-owned artifact and later reads a separately protected, pinned copy.
It never creates the artifact or resamples the filesystem.
"""
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from uuid import UUID

from .effect_authority import pinned_sha
from .handoff_store import digest, require, wire
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_successor_journal_inventory import _ROOTS


_SCHEMA = "uif.foo-successor-baseline/1"


def _path(value):
    require(type(value) is str, "foo_successor_baseline_path")
    path = Path(value)
    require(path.is_absolute() and path != Path("/")
            and ".." not in path.parts and str(path) == value,
            "foo_successor_baseline_path")
    return path


def _entry(value):
    require(type(value) in (tuple, list) and value and value[0] in ("dir", "file"),
            "foo_successor_baseline_entry")
    row = tuple(value)
    size = 7 if row[0] == "dir" else 12
    require(len(row) == size and type(row[1]) is str and str(Path(row[1])) == row[1]
            and not Path(row[1]).is_absolute() and ".." not in Path(row[1]).parts
            and ((row[0] == "dir" and all(type(item) is int and item >= 0 for item in row[2:]))
                 or (row[0] == "file" and all(type(item) is int and item >= 0 for item in row[2:-1])
                     and type(row[-1]) is str)),
            "foo_successor_baseline_entry")
    if row[0] == "file":
        pinned_sha(row[-1])
    return row


def _entries(value):
    require(type(value) in (tuple, list) and value, "foo_successor_baseline_entries")
    rows = tuple(_entry(item) for item in value)
    require(len(rows) == len({row[1] for row in rows}) and rows[0][:2] == ("dir", "."), "foo_successor_baseline_entries")
    return rows


def _snapshot(value):
    require(type(value) is dict and set(value) == {"roots", "markers"}
            and type(value["roots"]) is dict and set(value["roots"]) == set(_ROOTS)
            and type(value["markers"]) is dict, "foo_successor_baseline_snapshot")
    roots = tuple(sorted((name, _entries(value["roots"][name])) for name in _ROOTS))
    markers = []
    for issue, entry in sorted(value["markers"].items()):
        require(type(issue) is str and issue.startswith("UIF-") and issue[4:].isdigit()
                and int(issue[4:]) > 0, "foo_successor_baseline_marker")
        if type(entry) is str:
            require(entry in ("no-git-directory", "no-marker-directory"),
                    "foo_successor_baseline_marker")
        else:
            entry = _entries(entry)
        markers.append((issue, entry))
    require(len(markers) == len({issue for issue, _ in markers}), "foo_successor_baseline_marker")
    return roots, tuple(markers)


def _admission_issue_ids(roots):
    entries = dict(roots)["admissions"]
    result = []
    for entry in entries:
        if entry[0] != "file":
            continue
        path = Path(entry[1])
        if len(path.parts) != 1 or path.suffix != ".json":
            continue
        issue = path.stem
        try:
            valid = str(UUID(issue)) == issue
        except ValueError:
            valid = False
        if valid:
            result.append(issue)
    result = tuple(sorted(result))
    require(len(result) == len(set(result)), "foo_successor_baseline_admissions")
    return result


def _record(*, snapshot, roots, workspace_root, intent):
    require(hasattr(intent, "installation_sha256") and hasattr(intent, "operation_sha256"),
            "foo_successor_baseline_intent")
    installation = pinned_sha(intent.installation_sha256)
    operation = pinned_sha(intent.operation_sha256)
    require(type(roots) is dict and set(roots) == set(_ROOTS), "foo_successor_baseline_roots")
    root_paths = {name: _path(str(roots[name])) for name in _ROOTS}
    require(len(set(root_paths.values())) == len(root_paths)
            and all(not one.is_relative_to(other) for one in root_paths.values()
                    for other in root_paths.values() if one != other),
            "foo_successor_baseline_roots")
    workspace = _path(str(workspace_root))
    require(all(not workspace.is_relative_to(root) and not root.is_relative_to(workspace)
                for root in root_paths.values()), "foo_successor_baseline_roots")
    inventory_roots, markers = _snapshot(snapshot)
    issue_ids = _admission_issue_ids(inventory_roots)
    return dict(schema=_SCHEMA, installation_sha256=installation, operation_sha256=operation,
                roots={name: str(root_paths[name]) for name in sorted(root_paths)},
                workspace_root=str(workspace),
                snapshot=dict(roots={name: [list(entry) for entry in entries]
                                     for name, entries in inventory_roots},
                              markers={name: [list(entry) for entry in entries] if type(entries) is tuple else entries
                                       for name, entries in markers}),
                original_admission_issue_ids=list(issue_ids))


def render_successor_baseline(*, snapshot, roots, workspace_root, intent):
    """Return canonical bytes for the caller's already-authorized root artifact."""
    data = wire(_record(snapshot=snapshot, roots=roots, workspace_root=workspace_root, intent=intent))
    require(len(data) <= 128000, "foo_successor_baseline_size")
    return data


@dataclass(frozen=True)
class SuccessorBaseline:
    root_paths: tuple
    workspace_root: Path
    inventory_roots: tuple
    markers: tuple
    original_admission_issue_ids: tuple

    def snapshot(self):
        """Restore ``snapshot_bootstrap_inventory``'s tuple-valued structure."""
        return MappingProxyType({"roots": MappingProxyType(dict(self.inventory_roots)),
                                 "markers": MappingProxyType(dict(self.markers))})

    @property
    def roots(self):
        return MappingProxyType(dict(self.root_paths))


def bind_successor_baseline(*, path, sha256, roots, workspace_root, intent):
    """Read one protected baseline and require its exact scoped identity."""
    path = _path(str(path))
    expected = pinned_sha(sha256)

    def read():
        row = protected_record(path)
        require(digest(row) == expected and type(row) is dict and row.get("schema") == _SCHEMA,
                "foo_successor_baseline_pin")
        expected_row = _record(snapshot=row.get("snapshot"), roots=roots,
                               workspace_root=workspace_root, intent=intent)
        require(row == expected_row, "foo_successor_baseline_scope")
        inventory_roots, markers = _snapshot(row["snapshot"])
        return SuccessorBaseline(tuple((name, _path(value)) for name, value in sorted(row["roots"].items())),
            _path(row["workspace_root"]), inventory_roots, markers,
            tuple(row["original_admission_issue_ids"]))

    return read
