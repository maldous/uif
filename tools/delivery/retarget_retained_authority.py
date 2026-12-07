"""Retarget an exact retained authority reference without changing role or credentials."""
from pathlib import PurePosixPath
import re

if __package__:
    from . import guarded_service_upgrade as guard
else:
    import guarded_service_upgrade as guard

_LEAF = re.compile(r"uif1313-normal-[a-z0-9][a-z0-9.-]{1,65}")
UNIT = "stokowski-foo.service"


def validate_runtime_authority(raw, stage_leaf):
    value = _parse(raw)
    guard.require(_LEAF.fullmatch(stage_leaf) is not None and
                  (value["unit"], value["stage"]) == (UNIT, stage_leaf),
                  "archived authority configuration does not bind candidate stage")
    return value


def _parse(raw):
    import json
    value = json.loads(raw)
    guard.require(type(value) is dict and guard.encode(value) == raw
                  and value.get("schema") == "uif.stokowski-remote-authority/1"
                  and type(value.get("access_credential")) is str
                  and value["access_credential"].startswith("/etc/")
                  and ".." not in PurePosixPath(value["access_credential"]).parts,
                  "authority reference is not the protected native configuration")
    return value


def retarget_authority(raw, *, expected_pin, previous_leaf, target_leaf):
    guard.require(guard.hash_pin(expected_pin) and guard.digest(raw) == expected_pin
                  and previous_leaf != target_leaf, "prior authority pin differs")
    value = validate_runtime_authority(raw, previous_leaf)
    result = guard.encode({**value, "stage": target_leaf})
    validate_runtime_authority(result, target_leaf)
    return result


def retarget_owner_ports(raw, *, expected_pin, previous_leaf, target_leaf):
    if not (guard.hash_pin(expected_pin) and guard.digest(raw) == expected_pin
            and _LEAF.fullmatch(previous_leaf) and _LEAF.fullmatch(target_leaf)
            and previous_leaf != target_leaf):
        raise ValueError("prior ordinary owner port pin differs")
    old = repr((UNIT, previous_leaf)).encode()
    new = repr((UNIT, target_leaf)).encode()
    if raw.count(old) != 1:
        raise ValueError("ordinary owner ports do not contain exactly one prior binding")
    changed = raw.replace(old, new)
    compile(changed, "retargeted-ordinary-owner-ports.py", "exec", dont_inherit=True)
    return changed


def retarget_launcher(raw, *, expected_pin, previous_leaf, target_leaf,
                      before_startup, after_startup, before_ports, after_ports):
    if not (all(guard.hash_pin(x) for x in (expected_pin, before_startup, after_startup,
                                           before_ports, after_ports)) and guard.digest(raw) == expected_pin
            and _LEAF.fullmatch(previous_leaf) and _LEAF.fullmatch(target_leaf)
            and previous_leaf != target_leaf and before_startup != after_startup
            and before_ports != after_ports):
        raise ValueError("prior launcher pin differs")
    for pin in (before_startup, before_ports):
        if raw.count(pin.encode()) != 1:
            raise ValueError("launcher does not bind the exact prior startup and owner ports")
    if raw.count(previous_leaf.encode()) < 3 or target_leaf.encode() in raw:
        raise ValueError("launcher does not bind the expected prior stage")
    updated = raw.replace(previous_leaf.encode(), target_leaf.encode())
    updated = updated.replace(before_startup.encode(), after_startup.encode())
    updated = updated.replace(before_ports.encode(), after_ports.encode())
    compile(updated, "retargeted-retained-launch.py", "exec", dont_inherit=True)
    return updated
