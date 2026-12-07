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
