"""Render a detached Control entry without widening its pinned import closure."""
import ast
import hashlib
from pathlib import Path
import re

from uif.effect_authority import pinned_sha
from uif.handoff_store import require


def _valid_member(module, row):
    return (type(module) is str and re.fullmatch(r"uif(?:\.[a-z_][a-z0-9_]*)*", module)
            and type(row) is dict and set(row) == {"path", "sha256", "package"}
            and type(row["path"]) is str and type(row["package"]) is bool
            and Path(row["path"]).is_absolute() and ".." not in Path(row["path"]).parts
            and Path(row["path"]).name == ("__init__.py" if row["package"] else
                                          module.rsplit(".", 1)[-1] + ".py")
            and pinned_sha(row["sha256"]) == row["sha256"])


def render(source, *, expected_sha256, replacements):
    """Replace only explicit leaf pins under the already reviewed loader.

    Keep the old importer, privilege and dependency checks unchanged. Owner
    supplies protected successor paths and bytes independently. The result
    is source only and does not select, load, or install any role.
    """
    require(type(source) is bytes and hashlib.sha256(source).hexdigest() ==
            pinned_sha(expected_sha256), "foo_control_entry_predecessor")
    require(type(replacements) is dict and replacements
            and all(_valid_member(name, row) and not row["package"]
                    for name, row in replacements.items()), "foo_control_entry_replacements")
    original = source.decode("utf-8")
    node = ast.parse(original)
    slots = [part for part in node.body if isinstance(part, ast.Assign)
             and len(part.targets) == 1 and isinstance(part.targets[0], ast.Name)
             and part.targets[0].id == "MODULES"]
    require(len(slots) == 1 and slots[0].lineno == slots[0].end_lineno,
            "foo_control_entry_module_table")
    table = ast.literal_eval(slots[0].value)
    require(type(table) is dict and all(_valid_member(name, row) for name, row in table.items())
            and all(name.rpartition(".")[0] in table and table[name.rpartition(".")[0]]["package"]
                    and (name not in table or not table[name]["package"])
                    for name in replacements), "foo_control_entry_module_table")
    merged = table | replacements
    require(len({row["path"] for row in merged.values()}) == len(merged),
            "foo_control_entry_duplicate_path")
    lines = original.splitlines(keepends=True)
    lines[slots[0].lineno - 1] = "MODULES = " + repr(dict(sorted(merged.items()))) + "\n"
    rendered = "".join(lines).encode("utf-8")
    compile(rendered, "<detached-control-entry>", "exec")
    return rendered
