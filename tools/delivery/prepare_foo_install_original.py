"""Prepare one independently reviewed operation; --check performs reads only."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT)]

from uif.effect_authority import pinned_sha
from uif.handoff_store import decode, digest, require
from uif.stokowski_foo_release_preparation_owner import prepare_foo_install_original


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', type=Path, required=True)
    parser.add_argument('--profile-sha256', required=True)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--production-profile', type=Path,
                        help='reconfirm exact reviewed proposal against its enrolled producer inputs')
    parser.add_argument('--production-profile-sha256')
    args = parser.parse_args(argv)
    if (args.production_profile is None) != (args.production_profile_sha256 is None):
        parser.error('both production profile arguments are required together')
    if args.production_profile is not None:
        from tools.delivery.produce_foo_install_preparation import produce_foo_install_preparation
        files = produce_foo_install_preparation(profile_path=args.production_profile,
            profile_sha256=args.production_profile_sha256)
        require(digest(decode(files['profile-proposal.json'], limit=65536))
                == pinned_sha(args.profile_sha256), 'foo_preparation_production_profile_changed')
    prepare_foo_install_original(profile_path=args.profile,
        profile_sha256=args.profile_sha256, check_only=args.check)
    print(json.dumps({'status': 'checked' if args.check else 'prepared',
                      'installation_performed': False}))


if __name__ == '__main__':
    main()
