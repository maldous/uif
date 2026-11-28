"""Render a fixed no-argument receiver for one independently pinned upgrade.

The installed first-selection receiver and its original are never replaced.
Each upgrade has a distinct protected operation directory; no request chooses
paths, source pins or either release. Provisioning and invocation remain with
the existing authenticated maintenance owner.
"""
from hashlib import sha256
import re

from render_normal_install_receiver import SOURCE_MODULES as FIRST_MODULES, MAX_SOURCE, _RECEIVER

SOURCE_MODULES = (*FIRST_MODULES, 'commit_commissioned_normal_upgrade', 'install_commissioned_normal_upgrade')
ROOT = '/var/lib/uif-stokowski/idle-upgrade/normal-upgrades-v1'


def render_normal_upgrade_receiver(sources, original_sha256, operation_id):
    if not all(type(value) is str and re.fullmatch(r'[0-9a-f]{64}', value)
               for value in (original_sha256, operation_id)):
        raise ValueError('expected independent upgrade original and operation pins')
    if type(sources) is not dict or sources.keys() != set(SOURCE_MODULES):
        raise ValueError('expected exact normal upgrade source modules')
    pins = []
    for module in SOURCE_MODULES:
        raw = sources[module]
        if type(raw) is not bytes or not 0 < len(raw) <= MAX_SOURCE:
            raise ValueError('invalid reviewed upgrade source bytes')
        compile(raw, module + '.py', 'exec', dont_inherit=True)
        pins.append((module, sha256(raw).hexdigest()))
    # Reuse the already reviewed protected-directory reader and isolated loader,
    # not its first-selection main or fixed first-install location.
    reader, separator, _ = _RECEIVER.partition('\ndef main():\n')
    if not separator:
        raise ValueError('reviewed receiver reader template differs')
    original_root = 'ROOT = Path("/var/lib/uif-stokowski/idle-upgrade/normal-install-v1")'
    if reader.count(original_root) != 1:
        raise ValueError('reviewed fixed receiver root template differs')
    reader = reader.replace(original_root,
                            f'ROOT = Path({(ROOT + "/" + operation_id)!r})')
    header = ('#!/usr/bin/python3 -ISB\n'
              '"""Fixed exact normal upgrade receiver; never reload or start."""\n'
              f'SOURCES = {tuple(pins)!r}\nORIGINAL_SHA256 = {original_sha256!r}\n'
              f'OPERATION_ID = {operation_id!r}\nMAX_SOURCE = {MAX_SOURCE}\n')
    rendered = (header + reader + _MAIN).encode()
    compile(rendered, 'private_windmill_normal_upgrade_receiver.py', 'exec', dont_inherit=True)
    return rendered


_MAIN = '''
def main():
    if sys.argv[1:] or os.getresuid() != (0, 0, 0):
        raise PermissionError("expected isolated fixed root normal upgrade with no arguments")
    with _protected_directory() as directory:
        inputs = [(name, _read_pinned(directory, name + ".py", MAX_SOURCE, pin))
                  for name, pin in SOURCES]
        raw = _read_pinned(directory, "upgrade-original.json", MAX_SOURCE, ORIGINAL_SHA256)
        loaded = _load_modules(inputs)
        transaction = loaded["commit_commissioned_normal_upgrade"]
        first = loaded["commit_commissioned_normal_selection"]
        guard = loaded["guarded_service_upgrade"]
        staging = loaded["stage_commissioned_normal_runtime"]
        normal = loaded["commissioned_normal_service"]
        original = transaction.decode_upgrade_original(raw, ORIGINAL_SHA256)
        guard.require(original.operation_id == OPERATION_ID, "upgrade operation differs")
        prior_raw = _read_pinned(directory, "prior-selection-original.json", MAX_SOURCE,
                                 original.prior_original_sha256)
        schema = guard.record(prior_raw, ("schema", "original"))["schema"]
        if schema == "uif.foo-normal-selection-original/2":
            prior = first.decode_selection_original(prior_raw, original.prior_original_sha256)
        else:
            prior = transaction.decode_upgrade_original(prior_raw, original.prior_original_sha256)
        archive = _read_pinned(directory, "bundle.tar", staging.MAX_ARCHIVE,
                               original.staged.archive_sha256)
        selector = _read_pinned(directory, "selection.json", guard.MAX_RECORD,
                                original.approved_normal_selector_sha256)
        dropin = _read_pinned(directory, normal.DROPIN, guard.MAX_RECORD,
                              original.approved_normal_dropin_sha256)
        prior_archive = _read_pinned(directory, "prior-bundle.tar", staging.MAX_ARCHIVE,
                                     prior.staged.archive_sha256)
        prior_selector = _read_pinned(directory, "prior-selection.json", guard.MAX_RECORD,
                                      original.prior_selector_sha256)
        prior_dropin = _read_pinned(directory, "prior-" + normal.DROPIN, guard.MAX_RECORD,
                                    original.prior_normal_dropin_sha256)
        transaction._target(original, selector, dropin)
        transaction.predecessor(original, prior_raw, prior_selector, prior_dropin)
    installer = loaded["install_commissioned_normal_upgrade"]
    return installer._stage_and_select_from_trusted_owner(lambda: (
        original, archive, selector, dropin, prior_raw, prior_archive, prior_selector, prior_dropin))


if __name__ == "__main__":
    sys.stdout.write(json.dumps(main(), sort_keys=True, separators=(",", ":")) + "\\n")
'''
