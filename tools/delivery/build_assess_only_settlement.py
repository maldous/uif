#!/usr/bin/env python3
"""Render a proposed Foo Control/Native packet from an enrolled Assess receipt.

The operator must supply an independently verified retained original digest and
the current lease readback. This emits a proposal, not a grant or attestation.
No transport, filesystem mutation, review dispatch, or tracker effect occurs.
"""
import argparse
from pathlib import Path

from uif.handoff_store import decode, wire
from uif.stokowski_cloudflare.assess_only_completion import LIMIT, render


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('retained_result', type=Path)
    parser.add_argument('verified_result_sha256')
    parser.add_argument('current_lease', type=Path)
    args = parser.parse_args()
    with args.retained_result.open('rb') as stream:
        raw = stream.read(LIMIT + 1)
    with args.current_lease.open('rb') as stream:
        lease = decode(stream.read(4097), limit=4096)
    print(wire(render(raw, args.verified_result_sha256, lease)).decode('utf-8'))


if __name__ == '__main__':
    main()
