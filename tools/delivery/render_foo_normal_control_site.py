"""Render a detached, pinned Foo Control site for the existing role launcher."""
from pathlib import Path

from uif.effect_authority import pinned_sha
from uif.handoff_store import require


def render(*, configuration_path, configuration_sha256, retained_source_records, publication_only=False):
    """Bind fixed owner inputs without installing, granting, or starting a role."""
    for path in (configuration_path, retained_source_records):
        require(isinstance(path, Path) and path.is_absolute() and path != Path("/")
                and ".." not in path.parts, "foo_control_site_path")
    require(type(publication_only) is bool, "foo_control_site_completion_mode")
    pin = pinned_sha(configuration_sha256)
    return (
        "from pathlib import Path\n"
        "from time import time\n"
        "from uif.stokowski_cloudflare.ordinary_foo_control_site import get_inputs as _get_inputs\n\n"
        "def get_inputs(*, assembly, stop):\n"
        "    return _get_inputs(assembly=assembly, stop=stop, normal_owner={\n"
        f"        'path': Path({str(configuration_path)!r}),\n"
        f"        'sha256': {pin!r},\n"
        f"        'retained_source_records': Path({str(retained_source_records)!r}),\n"
        "        'clock': time,\n"
        + ("        'publication_only': True,\n" if publication_only else "")
        + "    })\n"
    ).encode("utf-8")
