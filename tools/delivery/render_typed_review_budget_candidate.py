"""Render a local UIF-1348 reviewer-budget proposal; never install it."""
from __future__ import annotations
import argparse
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
from typing import Any

POLICY_SHA256 = "46fc14600cbd241f445ab13617e9e3c5f07c3e619e835c7102ab8147e380b404"
PROVENANCE_SHA256 = "a2cc46d07cb4662f181efc6e6fcd24af5241f01968d504db9b71d6a7bacbf9ac"
PROFILE_SHA256 = "f9a1c855d6d93e2689784a7e97e1e54ee324fef2beb246d1804c21522ad8d0b8"
PROFILE_PIN_SHA256 = "3c4d8799bf385607053db15fcd450f8d8ff4e5426f5ae9218c6595e5e72cb807"
CURRENT_MAX_PROJECTION_BYTES = 67_108_864
CANDIDATE_MAX_PROJECTION_BYTES = 134_217_728
OBSERVED_OFFMENU_PROJECTION_BYTES = 84_044_234
EXISTING_HELPER_STAGE = "/opt/uif-stokowski/review-components/uif1353-48299be9"
EXISTING_HELPER_SHA256 = "519e1d7f210fbb67c3c324e479c9eba5eb0b00e8a6b1816b07f630cf9b601a22"
EXISTING_HELPER_MANIFEST_SHA256 = "0ef23c5bd08fb2ae2b51bbac7cf0cde5144533b38c0e6b9d86fc6a57c0520cee"
EFFECTIVE_BROKER_PREIMAGE_SHA256 = "17eeae47bb90f64bec442401264d4d491c836b067aa219d3cedf018f693670dc"

def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value = dict(pairs)
    if len(value) != len(pairs): raise ValueError("duplicate JSON object field")
    return value

def _load(path: Path, pin: str) -> dict[str, Any]:
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != pin: raise ValueError(f"immutable input pin differs: {path.name}")
    try: value = json.loads(raw, object_pairs_hook=_unique)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc: raise ValueError(f"invalid immutable JSON: {path.name}") from exc
    if type(value) is not dict: raise ValueError(f"immutable input root differs: {path.name}")
    return value

def _wire(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()

def _assert_only(old: dict[str, Any], new: dict[str, Any], *paths: tuple[str, ...]) -> None:
    left, right = deepcopy(old), deepcopy(new)
    for path in paths:
        a, b = left, right
        for key in path[:-1]: a, b = a[key], b[key]
        del a[path[-1]]; del b[path[-1]]
    if left != right: raise AssertionError("candidate changed fields outside declared digest updates")

def render(*, policy: dict[str, Any], provenance: dict[str, Any], profile: dict[str, Any], profile_pin: dict[str, Any]) -> tuple[dict[str, bytes], dict[str, Any]]:
    """Return the complete digest chain with only the capacity and pins changed."""
    if (policy.get("schema") != "uif.ordinary-no-write-review-policy/1" or policy.get("max_projection_bytes") != CURRENT_MAX_PROJECTION_BYTES or policy.get("mode") != "read-only" or policy.get("worker_uid") != 883 or policy.get("worker_gid") != 883 or policy.get("max_processes") != 64 or profile.get("role_policy_sha256") != POLICY_SHA256 or profile.get("runner_provenance_sha256") != PROVENANCE_SHA256 or profile_pin.get("role_policy_sha256") != POLICY_SHA256 or profile_pin.get("profile_sha256") != PROFILE_SHA256):
        raise ValueError("immutable reviewer chain does not match commissioned no-write binding")
    policy_new = deepcopy(policy); policy_new["max_projection_bytes"] = CANDIDATE_MAX_PROJECTION_BYTES
    _assert_only(policy, policy_new, ("max_projection_bytes",)); policy_raw = _wire(policy_new); policy_pin = sha256(policy_raw).hexdigest()
    provenance_new = deepcopy(provenance); provenance_new["role_policy_sha256"] = policy_pin
    _assert_only(provenance, provenance_new, ("role_policy_sha256",)); provenance_raw = _wire(provenance_new); provenance_pin = sha256(provenance_raw).hexdigest()
    profile_new = deepcopy(profile); profile_new["role_policy_sha256"] = policy_pin; profile_new["runner_provenance_sha256"] = provenance_pin
    _assert_only(profile, profile_new, ("role_policy_sha256",), ("runner_provenance_sha256",)); profile_raw = _wire(profile_new); profile_pin_new = sha256(profile_raw).hexdigest()
    pin_new = deepcopy(profile_pin); pin_new["role_policy_sha256"] = policy_pin; pin_new["runner_provenance_sha256"] = provenance_pin; pin_new["profile_sha256"] = profile_pin_new
    _assert_only(profile_pin, pin_new, ("role_policy_sha256",), ("runner_provenance_sha256",), ("profile_sha256",)); pin_raw = _wire(pin_new)
    output = {"no-write-review-policy-v128.json": policy_raw, "guarded-runner-provenance-v128.json": provenance_raw, "ordinary-no-write-profile-v128.json": profile_raw, "profile-pin-v128.json": pin_raw}
    evidence = {"schema": "uif.typed-review-budget-candidate/2", "inputs": {"policy_sha256": POLICY_SHA256, "provenance_sha256": PROVENANCE_SHA256, "profile_sha256": PROFILE_SHA256, "profile_pin_sha256": PROFILE_PIN_SHA256}, "outputs": {name: sha256(raw).hexdigest() for name, raw in output.items()}, "changed_policy_pointer": "/max_projection_bytes", "before_bytes": CURRENT_MAX_PROJECTION_BYTES, "after_bytes": CANDIDATE_MAX_PROJECTION_BYTES, "observed_projection_bytes": OBSERVED_OFFMENU_PROJECTION_BYTES, "candidate_covers_observed_projection": True, "retained_no_write": {key: policy[key] for key in ("mode", "approval_policy", "paid_fallback", "worker_uid", "worker_gid", "max_processes", "model", "effort")}}
    return output, evidence

def _new_stage(path: Path) -> Path:
    if not path.is_absolute() or path == Path("/") or path.exists() or not path.parent.is_dir() or path.parent.is_symlink(): raise ValueError("staging must be a new absolute directory beneath an existing non-symlink parent")
    os.mkdir(path, 0o700); return path

def _write_new(path: Path, raw: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream: stream.write(raw); stream.flush(); os.fsync(stream.fileno())

def prepare(*, inputs: Path, staging: Path) -> dict[str, Any]:
    policy = _load(inputs / "no-write-review-policy.json", POLICY_SHA256)
    provenance = _load(inputs / "guarded-runner-provenance.json", PROVENANCE_SHA256)
    profile = _load(inputs / "ordinary-no-write-profile.json", PROFILE_SHA256)
    profile_pin = _load(inputs / "profile-pin.json", PROFILE_PIN_SHA256)
    output, evidence = render(policy=policy, provenance=provenance, profile=profile, profile_pin=profile_pin); stage = _new_stage(staging)
    starter = {"schema": "uif.typed-review-budget-owner-operation/1", "purpose": "protected maintainer proposal only; no installation or selector change", "candidate_files": {name: sha256(raw).hexdigest() for name, raw in output.items()}, "required_readbacks": ["policy/profile/provenance/profile-pin hashes", "review uid/gid/mode/model/max_processes", "new helper broker typed policy path and SHA-256", "effective selector and rollback selector"], "helper_broker_substitution": {"base_stage": EXISTING_HELPER_STAGE, "base_helper_sha256": EXISTING_HELPER_SHA256, "base_manifest_sha256": EXISTING_HELPER_MANIFEST_SHA256, "effective_broker_preimage_sha256": EFFECTIVE_BROKER_PREIMAGE_SHA256, "instruction": "render a parallel helper using the new protected semantic profile digest; retain current helper and policy for rollback"}, "rollback": "Keep v64 policy/profile/helper paths and selector unchanged until independent protected readback succeeds."}
    output.update({"verification.json": _wire(evidence), "owner-operation-starter.json": _wire(starter)})
    for name, raw in output.items(): _write_new(stage / name, raw)
    return {"staging": str(stage), "files": {name: sha256(raw).hexdigest() for name, raw in output.items()}}

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument("--inputs", required=True, type=Path); parser.add_argument("--staging", required=True, type=Path); args = parser.parse_args()
    print(json.dumps(prepare(inputs=args.inputs, staging=args.staging), sort_keys=True, separators=(",", ":")))

if __name__ == "__main__": main()
