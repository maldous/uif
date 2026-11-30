#!/usr/bin/env python3
"""Render a detached commissioned launcher from the exact accepted #216 launcher."""

import argparse
from hashlib import sha256
from pathlib import Path, PurePosixPath
import re

from render_protected_polling_workflow import LEDGER_MEMBER, WORKFLOW_MEMBER, _object, identifiers

from commissioned_normal_service import check_normal_stage, normal_entry_pins
from compose_remote_native_launch import (
    MAIN_HEADER, NORMAL_ADAPTER_CHECK, NORMAL_NATIVE_SOURCE_CHECK, render_startup,
)


PREIMAGE = 'd7fb5ac21f94c2bfec6ce5b6d9c57f5353c43149183a8fcfc5f8c077f9084af8'
PRIOR_STAGE = '/opt/uif-stokowski/uif1313-normal-f96ea4c-candidate'
PRIOR_HEAD = 'f96ea4cd7f94f65ad81082e771e4ffd7a6736874'
PRIOR_TREE = '411a438190e7b5aa7d0ce1813c6da61638ca1e4c'
PRIOR_ADAPTER = 'ea887324746de826b214611a96b4245c1b1b64a086f1dd167a93b54d600a6417'


def bind_polling_workflow(prefix, stage, members, *, ledger_source, ledger_path, enabled):
    """Bind the existing entry to the exact immutable workflow and old ledger."""
    checked = check_normal_stage(stage)
    live = tuple(sorted(identifiers(enabled)))
    ledger = PurePosixPath(ledger_path)
    if (not ledger.is_absolute() or '..' in ledger.parts or ledger.as_posix() != ledger_path
            or ledger.is_relative_to(checked) or ledger.name != 'ledger.jsonl'
            or type(ledger_source) is not bytes
            or b'DEFAULT_LEDGER_PATH = Path(".stokowski") / "ledger.jsonl"' not in ledger_source
            or b'rel if rel.is_absolute() else base / rel' not in ledger_source
            or WORKFLOW_MEMBER not in members):
        raise ValueError('unrecognized existing native ledger binding')
    rows = _object(members[WORKFLOW_MEMBER][0])['projects']
    identifiers([row['name'] for row in rows])
    if any(type(row.get('paused')) is not bool for row in rows) or set(live) != {
                row['name'] for row in rows if not row['paused']}:
        raise ValueError('native workflow and launcher enabled projects differ')
    workflow = str(Path(checked) / WORKFLOW_MEMBER)
    source = dict(members, **{LEDGER_MEMBER: (ledger_source, 0o444)})
    needle = '    _NativeSinks(orchestrator, _RemoteComposition)\n'
    entry = '    runpy.run_module("stokowski",run_name="__main__")\n'
    if prefix.count(needle) != 1 or prefix.count(entry) != 1 or prefix.index(needle) >= prefix.index(entry):
        raise ValueError('unrecognized protected native startup')
    verify = ''
    for name, (raw, mode) in sorted(source.items()):
        if (name not in {WORKFLOW_MEMBER, LEDGER_MEMBER}
                and not re.fullmatch(r'workflow/prompts/[A-Za-z0-9_.-]+\.md', name)
                or type(raw) is not bytes or not raw or len(raw) > 4*1024*1024 or mode != 0o444):
            raise ValueError('unverified native workflow dependency')
        member = str(Path(checked) / name)
        verify += (f'    if _CHash.sha256(_CRaw(Path({member!r}), 4*1024*1024)).hexdigest()'
                   f' != {sha256(raw).hexdigest()!r}:\n        raise SystemExit(78)\n')
    prefix = prefix.replace(needle, verify + needle)
    return prefix.replace(entry, f"""    from stokowski import ledger as _BoundLedger
    _ledger_class = _BoundLedger.Ledger
    _ledger_descriptor = vars(_ledger_class)['for_workflow']
    _native_ledger = _ledger_class.for_workflow
    _owner_type = orchestrator.Orchestrator
    _native_owner_start = _owner_type.start

    def _bound_ledger(cls, workflow_path, configured=None):
        if configured is None and Path(workflow_path) == Path({workflow!r}):
            configured = {ledger_path!r}
        return _native_ledger(workflow_path, configured)

    async def _bound_owner_start(owner):
        # Native pause only blocks claim capacity, not startup cleanup,
        # tracker polling or reconciliation. Unstarted owners still appear
        # in the configured roster but perform none of those effects.
        if owner.workflow_path == Path({workflow!r}) and owner.project_name not in {live!r}:
            return
        return await _native_owner_start(owner)

    _saved_argv = sys.argv[:]
    _ledger_class.for_workflow = classmethod(_bound_ledger)
    _owner_type.start = _bound_owner_start
    try:
        sys.argv[:] = [sys.argv[0], {workflow!r}]
        runpy.run_module("stokowski",run_name="__main__")
    finally:
        sys.argv[:] = _saved_argv
        _owner_type.start = _native_owner_start
        _ledger_class.for_workflow = _ledger_descriptor
""")



def compose(source, stage, pins, *, commissioned_source, managed_codex_pin, polling=None):
    if sha256(source).hexdigest() != PREIMAGE:
        raise ValueError('Unrecognized #216 commissioned launcher bytes')
    stage = check_normal_stage(stage)
    if stage == PRIOR_STAGE:
        raise ValueError('Expected a new commissioned stage')
    if len(pins) != 6 or not all(type(pin) is str and re.fullmatch('[a-f0-9]{64}', pin)
                                 for pin in (*pins, managed_codex_pin)):
        raise ValueError('Expected reviewed package and owner member digests')

    body = source.decode()
    prefix, header, previous = body.partition(MAIN_HEADER)
    if (not header or MAIN_HEADER in previous
            or not all(marker in previous for marker in (PRIOR_STAGE, PRIOR_HEAD, PRIOR_TREE, PRIOR_ADAPTER))
            or not previous.rstrip().endswith('guarded_staged_entry(**_StartupArgs)')
            or '_NativeSinks(orchestrator, _RemoteComposition)' not in prefix):
        raise ValueError('Unrecognized #216 commissioned entry layout')

    # The approved prefix keeps the native entry and its authority behavior.
    # Retarget only the prior stage and the existing launcher adapter pin.
    prefix = re.sub(re.escape(PRIOR_STAGE) + r"(?=/|['\"])", stage, prefix)
    prefix = prefix.replace(PRIOR_ADAPTER, pins[0])
    if PRIOR_STAGE in prefix:
        raise ValueError('Unrecognized #216 stage reference')
    if polling is not None:
        prefix = bind_polling_workflow(prefix, stage, **polling)
    startup = render_startup(stage, pins, normal_entry_pins(stage, *commissioned_source),
                             NORMAL_NATIVE_SOURCE_CHECK, NORMAL_ADAPTER_CHECK,
                             repr(Path(stage).name), managed_codex_pin)
    rendered = (prefix + startup + previous[len(previous.rstrip()):]).encode()
    compile(rendered, 'commissioned-forward-launch.py', 'exec')
    return rendered


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('preimage', 'stage', 'launcher_pin', 'composition_pin', 'transport_pin',
                 'source_pin', 'native_pin', 'turn_pin', 'output'):
        parser.add_argument(name)
    parser.add_argument('--commissioned-source', nargs=2, metavar=('HEAD', 'TREE'), required=True)
    parser.add_argument('--managed-codex-pin', required=True)
    args = parser.parse_args()
    pins = (args.launcher_pin, args.composition_pin, args.transport_pin,
            args.source_pin, args.native_pin, args.turn_pin)
    rendered = compose(Path(args.preimage).read_bytes(), args.stage, pins,
                       commissioned_source=args.commissioned_source, managed_codex_pin=args.managed_codex_pin)
    with Path(args.output).open('xb') as stream:
        stream.write(rendered)


if __name__ == '__main__':
    main()
