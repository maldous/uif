"""Render an owner's pinned local health sampler without loading or running it."""

import ast
from hashlib import sha256
import re


_FIELDS = {"repository", "branch", "revision", "artifact", "deployment"}
_HEX = re.compile(r"[0-9a-f]{64}")


def _require(condition):
    if not condition:
        raise ValueError("Sampler preimage or deployment binding does not match")


def _target(value):
    _require(type(value) is dict and value.keys() == _FIELDS)
    _require(all(type(v) is str for v in value.values()))
    _require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_][A-Za-z0-9_.-]*", value["repository"]))
    _require(value["branch"] == "develop")
    _require(re.fullmatch(r"[0-9a-f]{40}", value["revision"]))
    _require(_HEX.fullmatch(value["artifact"]))
    _require(re.fullmatch(r"foo-[0-9a-f]{64}", value["deployment"]))


def _slots(source, target, pin, pid, unit):
    """Find literal values by field. JSON and Python dictionary order may differ."""
    try:
        tree = ast.parse(source.decode("utf-8"))
    except (UnicodeError, SyntaxError, RecursionError):
        raise ValueError("Invalid sampler input") from None
    bindings = {}
    for name in ("TARGET", "PIN", "UNIT"):
        stores = [n for n in ast.walk(tree) if isinstance(n, ast.Name)
                  and n.id == name and not isinstance(n.ctx, ast.Load)]
        _require(len(stores) == 1)
        assignments = [n for n in tree.body if isinstance(n, ast.Assign)
                       and n.targets == stores]
        _require(len(assignments) == 1)
        bindings[name] = assignments[0].value
    values = bindings["TARGET"]
    _require(isinstance(values, ast.Dict) and len(values.keys) == len(_FIELDS))
    _require(all(isinstance(k, ast.Constant) and type(k.value) is str for k in values.keys))
    fields = {k.value: v for k, v in zip(values.keys, values.values)}
    _require(fields.keys() == _FIELDS)
    pids = [n.value for n in ast.walk(tree) if isinstance(n, ast.keyword) and n.arg == "MainPID"]
    _require(len(pids) == 1)
    fields.update(PIN=bindings["PIN"], UNIT=bindings["UNIT"], MainPID=pids[0])
    for name, value in dict(target, PIN=pin, UNIT=unit, MainPID=str(pid)).items():
        node = fields[name]
        _require(isinstance(node, ast.Constant) and node.value == value)
    return fields


def render_sampler(template: bytes, *, expected_sha256: str, previous: dict, desired: dict,
                   previous_observer: bytes, desired_observer: bytes, previous_pid: int,
                   desired_pid: int, unit_sha256: str) -> bytes:
    """Bind an already verified predecessor to an independently verified successor.

    The operator owns all files and must verify the two artifacts, live manager
    identity, journal startup, unchanged unit and observer bytes independently.
    An inverse is another forward binding to the actual recovery invocation.
    """
    _require(all(type(b) is bytes and 0 < len(b) <= 1024 * 1024
                 for b in (template, previous_observer, desired_observer)))
    _require(sha256(template).hexdigest() == expected_sha256)
    _require(type(unit_sha256) is str and _HEX.fullmatch(unit_sha256))
    _require(all(type(pid) is int and pid > 1 for pid in (previous_pid, desired_pid)))
    _target(previous)
    _target(desired)
    _require(previous["repository"] == desired["repository"])
    _require(previous["deployment"] != desired["deployment"])
    if previous["revision"] == desired["revision"]:
        _require(previous["artifact"] == desired["artifact"])
    old_pin = sha256(previous_observer).hexdigest()
    pin = sha256(desired_observer).hexdigest()
    _require(old_pin != pin)
    slots = _slots(template, previous, old_pin, previous_pid, unit_sha256)
    # Python AST column offsets count UTF-8 bytes, including those before a
    # literal. Replace from the end, retaining comments and line endings.
    offsets = [0]
    for line in template.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    edits = []
    for name, value in dict(desired, PIN=pin, MainPID=str(desired_pid)).items():
        node = slots[name]
        if node.value != value:
            start = offsets[node.lineno - 1] + node.col_offset
            end = offsets[node.end_lineno - 1] + node.end_col_offset
            edits.append((start, end, repr(value).encode("utf-8")))
    result = template
    for start, end, literal in sorted(edits, reverse=True):
        result = result[:start] + literal + result[end:]
    _slots(result, desired, pin, desired_pid, unit_sha256)
    return result
