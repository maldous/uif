"""Request one independently approved Assess admission; does not launch an issue."""

import argparse
import os
from pathlib import Path
import sys

from ..effect_authority import pinned_sha
from ..handoff_store import Hold, digest, require
from .ordinary_owner_transport import AssessAdmissionHint, OwnerEndpoint, request_assess_admission
from .remote_authority import protected_record


def notify_from_control_manifest(*, manifest, manifest_sha256, hint):
    """Use existing enrolled Control coordinates; never accept a caller-chosen socket."""
    require(isinstance(manifest, Path) and manifest.is_absolute()
            and '..' not in manifest.parts and type(hint) is AssessAdmissionHint,
            'ordinary_admin_assess_manifest')
    record = protected_record(manifest)
    require(type(record) is dict and record.get('schema') == 'uif.ordinary-role-assembly/7'
            and record.get('role') == 'control' and record.get('uid') == 983
            and digest(record) == pinned_sha(manifest_sha256),
            'ordinary_admin_assess_manifest')
    endpoint = record['endpoints']['admission']
    require(type(endpoint) is dict and endpoint.keys() == {'path', 'peer_uid'}
            and endpoint['peer_uid'] == os.getuid() == os.geteuid() == 1000,
            'ordinary_admin_assess_manifest_peer')
    request_assess_admission(endpoint=OwnerEndpoint(Path(endpoint['path']), record['uid']),
        release_sha256=record['release_sha256'], hint=hint)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', required=True, type=Path)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--issue-id', required=True)
    parser.add_argument('--scope-sha256', required=True)
    parser.add_argument('--attempt-id', required=True)
    args = parser.parse_args(argv)
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        parser.exit(78, 'Use the installed isolated interpreter with -I -B.\n')
    try:
        notify_from_control_manifest(manifest=args.manifest, manifest_sha256=args.manifest_sha256,
            hint=AssessAdmissionHint(args.issue_id, args.scope_sha256, args.attempt_id))
    except (Hold, OSError, KeyError, TypeError, ValueError):
        parser.exit(75, 'Assess admission outcome unconfirmed; observe the same original before retry.\n')
    print('Control acknowledged the request. Read back the protected Native admission before dispatch.')


if __name__ == '__main__':
    main()
