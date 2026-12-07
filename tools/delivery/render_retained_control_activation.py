"""Render a fixed Control-owner action for one protected installer selection."""
import re

_STAGE = re.compile(r"/opt/uif-stokowski/uif1313-normal-[a-z0-9][a-z0-9.-]{1,65}")
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}")
_SHA = re.compile(r"[0-9a-f]{64}")


def render_control_activation(*, stage, selection_pin, config_pin, manifest_pin,
                              installation_pin, release_pin, control_unit,
                              control_previous, original_directory, observe_only=False):
    if not (type(stage) is str and _STAGE.fullmatch(stage)
            and all(type(p) is str and _SHA.fullmatch(p) for p in
                    (selection_pin, config_pin, manifest_pin, installation_pin, release_pin))
            and all(type(t) is str and _TOKEN.fullmatch(t) for t in (control_unit, control_previous))
            and control_unit.endswith(".service") and type(observe_only) is bool
            and original_directory == "/var/lib/uif-stokowski/ordinary-uif1348/control/retained-" + selection_pin):
        raise ValueError("invalid protected Control installation scope")
    values = (stage, selection_pin, config_pin, manifest_pin, installation_pin, release_pin,
              control_unit, control_previous, original_directory, observe_only)
    rendered = (f"PINNED = {values!r}\n" + _SOURCE).encode()
    compile(rendered, "retained-control-activation.py", "exec", dont_inherit=True)
    return rendered


_SOURCE = '''
import sys
if not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode):
    raise PermissionError("expected isolated Control runtime")
import json, os
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

def main():
    stage, selection_pin, config_pin, manifest_pin, installation, release, unit, previous, directory, observe_only = PINNED
    if (sys.argv[1:] or os.getuid() != 983 or os.geteuid() != 983 or os.getgid() != 975
            or os.environ.get("UIF_FOO_CONTROL_CONFIG_SHA256") != config_pin):
        raise PermissionError("unexpected Control activation context")
    mount = Path("/run/credentials") / unit
    if Path(os.environ["CREDENTIALS_DIRECTORY"]) != mount:
        raise PermissionError("wrong Control credential mount")
    sys.path.insert(0, stage + "/venv/lib/python3.12/site-packages")
    from uif.stokowski_cloudflare.ordinary_role_assembly import load_enrolled_assembly
    from uif.stokowski_cloudflare.ordinary_foo_control_host_binding import load_control_host_binding
    from uif.stokowski_cloudflare.ordinary_foo_control_site import verify_control_startup
    from uif.stokowski_cloudflare.normal_activation_caller import FixedNormalActivationCaller
    from uif.stokowski_cloudflare.remote_authority import AccessTransport
    from uif.stokowski_cloudflare.startup_control_original import NormalActivationOriginal, observe_original

    role = load_enrolled_assembly(Path("/etc/uif/ordinary-uif1348/control-role.json"),
                                  expected_sha256=manifest_pin)
    if role.role != "control" or role.release_sha256 != release:
        raise PermissionError("wrong enrolled Control role")
    material, _ = load_control_host_binding(assembly=role)
    if material.installation_sha256 != installation:
        raise PermissionError("wrong commissioned Control installation")
    material = replace(material, credential_file=mount / "authority-access.json",
                       systemd_credential_unit=unit)
    verify_control_startup(material)
    evidence = (mount / "installer-evidence.json").read_bytes()
    if len(evidence) > 16_384 or json.loads(evidence)["installation"]["operation_id"] != selection_pin:
        raise PermissionError("installer evidence scope differs")
    native_session = material.identity.session_id
    original = NormalActivationOriginal("retained-" + selection_pin, material.coordinator_epoch,
        Path(stage).name, native_session, sha256(evidence).hexdigest(), material.coordinator_epoch, previous)
    transport = AccessTransport(material.authority_origin, material.credential_file,
                                systemd_credential_unit=unit)
    if observe_only:
        status = transport.request("/v1/status")
        if status.get("role") != "control" or status.get("installation_sha256") != installation or (
                status.get("commissioned_sha256") != installation or status.get("coordinator_epoch") != material.coordinator_epoch):
            raise PermissionError("Control observe identity differs")
        active = status.get("normal_startup_request_id")
        # /v1/status alone is never an acknowledgement. An unchanged prior
        # pointer with a retained submission remains unresolved.
        if active == original.request_id:
            response = observe_original(original, recorded_fingerprint=original.fingerprint(),
                installation_sha256=installation, control_session_id=material.control_identity.session_id,
                read=transport.request)
            outcome = "replacement_bound"
        elif active == previous:
            record = Path(directory) / "normal-activation.original"
            try:
                record.lstat()
            except FileNotFoundError:
                outcome = "prior_without_submission_record"
            else:
                outcome = "prior_with_unresolved_original"
            response = None
        else:
            outcome, response = "foreign_binding", None
        print(json.dumps({"outcome": outcome, "active_request_id": active, "ack": response},
                         sort_keys=True, separators=(",", ":")), flush=True)
        return
    control = FixedNormalActivationCaller(transport,
        control_identity=material.control_identity, native_identity=material.identity,
        installation_sha256=installation, original_directory=directory,
        resolve_verified_installation=lambda: (original, evidence, False))
    response = control()
    if response.get("request_id") != original.request_id or response.get("startup",{}).get("stage") != original.stage:
        raise PermissionError("Control acknowledgement scope differs")
    print(json.dumps(response, sort_keys=True, separators=(",", ":")), flush=True)

if __name__ == "__main__":
    main()
'''
