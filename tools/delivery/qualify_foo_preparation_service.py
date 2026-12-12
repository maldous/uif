"""Compare a detached preparation unit with the enrolled Foo installer, read-only."""
import argparse
from hashlib import sha256
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT)]

from tools.delivery.apply_foo_dynamic_release import read
from tools.delivery.render_foo_preparation_service import UNIT, render
from uif.handoff_store import decode, digest, require, wire
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_install_site import _path, _separate, bind_foo_install_site
from uif.stokowski_foo_normal_owner_configuration import read_foo_normal_owner_configuration


def qualify(*, configuration, configuration_sha256, installer_profile,
            installer_profile_sha256, plan, plan_target, plan_sha256, unit_file):
    """Verify exact template bytes, existing installer custody and their shared bindings."""
    config = read_foo_normal_owner_configuration(configuration, configuration_sha256)
    enrolled = protected_record(installer_profile)
    require(digest(enrolled) == installer_profile_sha256,
            'foo_preparation_qualification_installer_pin')
    bind_foo_install_site(config=config, profile_path=installer_profile,
                         profile_sha256=installer_profile_sha256, check_only=True)
    require(protected_record(installer_profile) == enrolled,
            'foo_preparation_qualification_installer_changed')

    limit = 65536
    service_plan = decode(read(plan, maximum=limit), limit=limit)
    expected = render(service_plan, plan_path=plan_target, plan_sha256=plan_sha256)[UNIT]
    require(read(unit_file, maximum=limit) == expected,
            'foo_preparation_qualification_unit_bytes')
    peers = ('installer_unit', 'native_unit')
    require(all(service_plan[key] == enrolled[key] for key in peers),
            'foo_preparation_qualification_peers')
    proposal = _path(service_plan['proposal_root'])
    for key in ('input_root', 'preparation_root', 'install_root'):
        _separate([proposal, _path(enrolled[key])])
    return dict(status='preparation-template-qualified', unit=UNIT,
                unit_sha256=sha256(expected).hexdigest(), plan_sha256=plan_sha256,
                installer_unit=enrolled['installer_unit'], native_unit=enrolled['native_unit'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('configuration', 'installer-profile', 'plan'):
        parser.add_argument('--' + name, type=Path, required=True)
        parser.add_argument('--' + name + '-sha256', required=True)
    parser.add_argument('--plan-target', type=Path, required=True,
                        help='protected destination named in the detached unit')
    parser.add_argument('--unit-file', type=Path, required=True)
    print(wire(qualify(**vars(parser.parse_args(argv)))).decode())


if __name__ == '__main__':
    main()
