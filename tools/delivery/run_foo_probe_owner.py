"""Launch the independently enrolled process-owned probe or check its pins."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from uif.stokowski_foo_probe_site import bind_probe_site
from uif.stokowski_foo_independent_probe_service import run_foo_probe_owner_entry


def main(*, held_binding=None, successor_writer=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--profile-sha256", required=True)
    parser.add_argument("--enrollment", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    callbacks = bind_probe_site(args.profile, args.profile_sha256, args.enrollment,
                                held_binding=held_binding, successor_writer=successor_writer)
    run_foo_probe_owner_entry(profile_path=args.profile, profile_sha256=args.profile_sha256,
                              callbacks=callbacks, check_only=args.check)


if __name__ == "__main__":
    main()
