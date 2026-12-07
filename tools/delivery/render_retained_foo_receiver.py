"""Render the fixed, no-argument receiver of one independently pinned Foo cutover."""
from hashlib import sha256
import re

if __package__:
    from .render_normal_install_receiver import _RECEIVER, SOURCE_MODULES as BASE, MAX_SOURCE
else:
    from render_normal_install_receiver import _RECEIVER, SOURCE_MODULES as BASE, MAX_SOURCE


SOURCES = (*BASE, "verify_retained_cutover_checkpoint", "commit_retained_cutover",
           "plan_retained_unit_configuration", "apply_retained_unit_configuration",
           "foo_retained_manager", "retarget_retained_authority", "verify_retained_workflow", "retained_foo_protection", "install_retained_foo_cutover")
ROOT = "/var/lib/uif-stokowski/idle-upgrade/retained-cutovers-v1"
_SHA = re.compile(r"[0-9a-f]{64}")


def render_retained_foo_receiver(sources, *, selection_sha256, packet_sha256, stage_only, recover_only=False):
    if (type(sources) is not dict or set(sources) != set(SOURCES) or type(stage_only) is not bool or type(recover_only) is not bool
            or stage_only and recover_only
            or not all(type(pin) is str and _SHA.fullmatch(pin) for pin in (selection_sha256, packet_sha256))):
        raise ValueError("expected exact protected retained release inputs")
    ordered = []
    for name in SOURCES:
        source = sources[name]
        if type(source) is not bytes or not 0 < len(source) <= MAX_SOURCE:
            raise ValueError("invalid retained source module")
        compile(source, name + ".py", "exec", dont_inherit=True)
        ordered.append((name, sha256(source).hexdigest()))
    loader, sep, _ = _RECEIVER.partition("\ndef main():\n")
    key = 'ROOT = Path("/var/lib/uif-stokowski/idle-upgrade/normal-install-v1")'
    if not sep or loader.count(key) != 1:
        raise ValueError("protected installer loader differs")
    loader = loader.replace(key, f"ROOT = Path({(ROOT + '/' + selection_sha256)!r})")
    header = ("#!/usr/bin/python3 -ISB\n"
              f"SOURCES = {tuple(ordered)!r}\nMAX_SOURCE = {MAX_SOURCE}\n"
              f"SELECTION_SHA256 = {selection_sha256!r}\nPACKET_SHA256 = {packet_sha256!r}\n"
              f"STAGE_ONLY = {stage_only!r}\nRECOVER_ONLY = {recover_only!r}\n")
    script = (header + loader + _MAIN).encode()
    compile(script, "retained_foo_receiver.py", "exec", dont_inherit=True)
    return script


_MAIN = '''
def main():
    if sys.argv[1:] or os.getresuid() != (0, 0, 0):
        raise PermissionError("expected fixed retained root action with no arguments")
    with _protected_directory() as directory:
        src = [(name, _read_pinned(directory, name + ".py", MAX_SOURCE, pin)) for name, pin in SOURCES]
        packet = _read_pinned(directory, "owner-packet.json", MAX_SOURCE, PACKET_SHA256)
        selected = _read_pinned(directory, "selection.json", MAX_SOURCE, SELECTION_SHA256)
        loaded = _load_modules(src)
    inputs = loaded["retained_foo_protection"].ProtectedRetainedInputs(
        root=ROOT, packet=packet, packet_sha256=PACKET_SHA256, selection_sha256=SELECTION_SHA256)
    if STAGE_ONLY:
        inputs.stage_selected_inputs()
        return {"disposition": "staged_not_selected", "selection_sha256": SELECTION_SHA256}
    owner = loaded["install_retained_foo_cutover"]
    action = owner._reconcile_from_trusted_owner if RECOVER_ONLY else owner._commit_from_trusted_owner
    return action(lambda: (inputs, selected, SELECTION_SHA256))


if __name__ == "__main__":
    sys.stdout.write(json.dumps(main(), sort_keys=True, separators=(",", ":")) + "\\n")
'''
