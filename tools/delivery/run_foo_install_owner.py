"""Installed installer entry point; --check performs configuration reads only."""
import argparse
import asyncio
import json
from pathlib import Path
import signal
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
from uif.stokowski_foo_install_site import bind_foo_install_site
from uif.stokowski_foo_normal_owner_configuration import read_foo_normal_owner_configuration


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('configuration', 'profile'):
        parser.add_argument('--' + name, type=Path, required=True)
        parser.add_argument('--' + name + '-sha256', required=True)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args(argv)
    config = read_foo_normal_owner_configuration(args.configuration, args.configuration_sha256)
    site = bind_foo_install_site(config=config, profile_path=args.profile,
        profile_sha256=args.profile_sha256, check_only=args.check)
    if args.check:
        print(json.dumps({'status': 'installer-configured', 'effects': False}))
        return

    async def run():
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        await site.run(stop)

    asyncio.run(run())


if __name__ == '__main__':
    main()
