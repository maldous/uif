"""Entry member of the approved Foo archive for the isolated recovery roles."""
import os
from pathlib import Path
import sys


def get_inputs(*, assembly, stop):
    from uif.stokowski_cloudflare.ordinary_foo_reviewer_site import get_historical_recovery_inputs

    return get_historical_recovery_inputs(assembly=assembly, stop=stop)


def main(args):
    path = Path(__file__).resolve(strict=True)
    stage = path.parent
    if stage.parent != Path('/opt/uif-stokowski') or not stage.name.startswith('uif1313-normal-'):
        raise SystemExit('Expected a staged Foo normal archive.')
    sys.path.insert(0, str(stage / 'venv/lib/python3.12/site-packages'))

    if args[:1] == ['native']:
        from uif.stokowski_cloudflare.ordinary_foo_historical_native import main as run_native

        run_native(args[1:])
    elif args == ['controller']:
        from uif.stokowski_cloudflare.ordinary_foo_review_controller_host import (
            run_historical_recovery_controller,
        )

        # The authenticated controller entry has no caller arguments.
        sys.argv[1:] = []
        run_historical_recovery_controller()
    elif args == ['reviewer']:
        from uif.stokowski_cloudflare.ordinary_role_launch import main as run_reviewer

        run_reviewer([
            'reviewer',
            '--manifest', '/etc/uif/ordinary-uif1348/recovery/reviewer-role.json',
            '--manifest-sha256', os.environ['UIF_FOO_HISTORICAL_REVIEWER_MANIFEST_SHA256'],
            '--site', str(path),
            '--site-sha256', os.environ['UIF_FOO_HISTORICAL_REVIEW_ENTRY_SHA256'],
            '--recovery-interval', '30',
        ])
    elif args in (['control', 'check'], ['control', 'attest']):
        from uif.stokowski_cloudflare.ordinary_foo_historical_control import main as run_control

        run_control(args[1:])
    else:
        raise SystemExit('Expected one enrolled historical recovery role.')


if __name__ == '__main__':
    main(sys.argv[1:])
