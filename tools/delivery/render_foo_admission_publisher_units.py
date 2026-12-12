"""Render detached systemd assets for the enrolled admission Publisher."""
from pathlib import Path
import re

from uif.effect_authority import pinned_sha
from uif.handoff_store import require
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration

_UNIT = "uif-normal-admission-publisher"


def _path(value):
    require(isinstance(value, Path) and re.fullmatch(r"/[A-Za-z0-9._/-]+", str(value))
            and value != Path("/") and ".." not in value.parts,
            "foo_publisher_unit_path")
    return str(value)


def render(*, config, configuration_path, configuration_sha256,
           interpreter, entry_path, site_path, site_sha256):
    """Return files for review; this does not write or activate a unit."""
    require(type(config) is FooNormalOwnerConfiguration
            and config.publisher_endpoint.path.is_relative_to(Path("/run")),
            "foo_publisher_unit_binding")
    interpreter, entry, site, record, socket = map(_path, (
        interpreter, entry_path, site_path, configuration_path, config.publisher_endpoint.path))
    record_pin, site_pin = map(pinned_sha, (configuration_sha256, site_sha256))
    launcher = (
        "import argparse\n"
        "import asyncio\n"
        "from pathlib import Path\n"
        "from uif.handoff_store import require\n"
        "from uif.stokowski_cloudflare.ordinary_role_launch import _load_site_inputs\n"
        "from uif.stokowski_foo_normal_owner_configuration import run_foo_configured_admission_publisher\n"
        "parser = argparse.ArgumentParser()\n"
        "for name in ('configuration', 'configuration-sha256', 'site', 'site-sha256'):\n"
        "    parser.add_argument('--' + name, required=True)\n"
        "args = parser.parse_args()\n"
        "inputs = _load_site_inputs(args.site, args.site_sha256)()\n"
        "require(type(inputs) is dict and set(inputs) <= {'observe_source'}, 'foo_publisher_site_inputs')\n"
        "asyncio.run(run_foo_configured_admission_publisher(\n"
        "    configuration_path=Path(args.configuration), configuration_sha256=args.configuration_sha256,\n"
        "    observe_source=inputs.get('observe_source')))\n"
    )
    socket_unit = (
        "[Unit]\nDescription=UIF normal admission Publisher listener\n\n"
        "[Socket]\n"
        f"ListenStream={socket}\nService={_UNIT}.service\n"
        f"Accept=no\nSocketUser={config.control_endpoint.uid}\n"
        "SocketGroup=0\nSocketMode=0600\nDirectoryMode=0755\nRemoveOnStop=yes\n"
    )
    service_unit = (
        "[Unit]\nDescription=UIF normal admission Publisher\n"
        f"Requires={_UNIT}.socket\nAfter={_UNIT}.socket\n\n"
        "[Service]\nType=exec\nUser=0\nGroup=0\nUMask=0077\nNoNewPrivileges=yes\n"
        f"ExecStart={interpreter} -I -B {entry} --configuration {record} --configuration-sha256 {record_pin} "
        f"--site {site} --site-sha256 {site_pin}\n"
    )
    return {"publisher-entry.py": launcher.encode(), f"{_UNIT}.socket": socket_unit.encode(),
            f"{_UNIT}.service": service_unit.encode()}
