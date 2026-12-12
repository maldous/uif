"""Prepare one independently reviewed operation; --check performs reads only."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
from uif.stokowski_foo_release_preparation_owner import prepare_foo_install_original


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', type=Path, required=True)
    parser.add_argument('--profile-sha256', required=True)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args(argv)
    prepare_foo_install_original(profile_path=args.profile,
        profile_sha256=args.profile_sha256, check_only=args.check)
    print(json.dumps({'status': 'checked' if args.check else 'prepared',
                      'installation_performed': False}))


if __name__ == '__main__':
    main()
