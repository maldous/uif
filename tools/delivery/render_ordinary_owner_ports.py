#!/usr/bin/env python3
"""Render the native owner client member from a protected reviewed release record."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from uif.effect_authority import pinned_sha
from uif.handoff_store import Hold, digest, require
from uif.stokowski_foo_issue_selection import FooFreshIssueSelection
from uif.stokowski_cloudflare.ordinary_owner_runtime import render_native_client_member
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.remote_authority import protected_record

_SCHEMA = 'uif.ordinary-owner-client-binding/1'


def _endpoint(entry):
    require(type(entry) is dict and entry.keys() == {'path', 'uid'}
            and type(entry['path']) is str and Path(entry['path']).as_posix() == entry['path'],
            'ordinary_client_endpoint')
    return OwnerEndpoint(Path(entry['path']), entry['uid'])


def render(path, *, expected_sha256):
    """Only render a pinned reviewed record; do not install, probe, or assume authority."""
    entry = protected_record(path)
    require(type(entry) is dict and entry.keys() - {'candidate_batch', 'fresh_issue_selection'} == {
        'schema', 'unit', 'stage', 'source_head', 'source_tree', 'roster_sha256',
        'admission', 'completion', 'reviewer',
    } and entry['schema'] == _SCHEMA and digest(entry) == pinned_sha(expected_sha256),
        'ordinary_client_binding_pin')
    require(type(entry.get('candidate_batch', False)) is bool, 'ordinary_client_binding_batch')
    require(all(type(entry[k]) is str and re.fullmatch('[a-f0-9]{40}', entry[k])
                for k in ('source_head','source_tree')), 'ordinary_client_source')
    pinned_sha(entry['roster_sha256'])
    selection = None
    if 'fresh_issue_selection' in entry:
        value = entry['fresh_issue_selection']
        require(type(value) is dict and value.keys() == {'project', 'ready_aliases'}
                and type(value['ready_aliases']) is list, 'ordinary_client_binding_fresh_selection')
        selection = FooFreshIssueSelection(value['project'], tuple(value['ready_aliases']))
    member = render_native_client_member(unit=entry['unit'], stage=entry['stage'],
        release_binding_sha256=expected_sha256, admission=_endpoint(entry['admission']),
        completion=_endpoint(entry['completion']), reviewer=_endpoint(entry['reviewer']),
        candidate_batch=entry.get('candidate_batch', False), fresh_issue_selection=selection)
    return member, dict(binding_sha256=expected_sha256, client_member_sha256=sha256(member).hexdigest(),
                        source_head=entry['source_head'], stage=entry['stage'], configured_not_installed=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binding', required=True, type=Path)
    parser.add_argument('--binding-sha256', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    try:
        output = args.output.absolute()
        require(output.parent.resolve(strict=True) == output.parent, 'ordinary_client_output')
        member, evidence = render(args.binding, expected_sha256=args.binding_sha256)
        with output.open('xb') as existing:
            existing.write(member)
    except (OSError, Hold):
        parser.exit(1, 'Owner client member not rendered; verify protected binding and target.\n')
    print(json.dumps(evidence, sort_keys=True))


if __name__ == '__main__':
    main()
