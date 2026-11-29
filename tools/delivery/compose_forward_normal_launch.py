#!/usr/bin/env python3
"""Render a detached commissioned launcher from the exact accepted #216 launcher."""

import argparse
from hashlib import sha256
from pathlib import Path
import re

from commissioned_normal_service import check_normal_stage, normal_entry_pins
from compose_remote_native_launch import (
    MAIN_HEADER, NORMAL_ADAPTER_CHECK, NORMAL_NATIVE_SOURCE_CHECK, render_startup,
)


PREIMAGE = 'd7fb5ac21f94c2bfec6ce5b6d9c57f5353c43149183a8fcfc5f8c077f9084af8'
PRIOR_STAGE = '/opt/uif-stokowski/uif1313-normal-f96ea4c-candidate'
PRIOR_HEAD = 'f96ea4cd7f94f65ad81082e771e4ffd7a6736874'
PRIOR_TREE = '411a438190e7b5aa7d0ce1813c6da61638ca1e4c'
PRIOR_ADAPTER = 'ea887324746de826b214611a96b4245c1b1b64a086f1dd167a93b54d600a6417'


def compose(source, stage, pins, *, commissioned_source, managed_codex_pin):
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
