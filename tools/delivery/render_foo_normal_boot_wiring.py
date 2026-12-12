"""Render persistent systemd socket dependencies for the normal Foo release.

Pure packaging: no unit is started, enabled, written to /etc, or granted authority.
Unit and socket names are stable role interfaces, not release or issue selectors.
"""

PEERS = tuple(f"uif-normal-{name}.socket" for name in (
    "admission-publisher", "git-custody", "deployment-readback", "source-owner",
))
PROTECTED_PEERS = (PEERS[1], PEERS[3])
TMPFILES_SERVICE = b"systemd-tmpfiles-setup.service"


def _dependencies(units):
    members = " ".join(units)
    return f"[Unit]\nWants={members}\nAfter={members}\n".encode("ascii")


def _protected(unit):
    section = b"[Unit]\n"
    if not unit.startswith(section) or TMPFILES_SERVICE in unit:
        raise ValueError("Expected enrolled socket unit without an existing tmpfiles dependency")
    return unit.replace(section, section + b"Wants=" + TMPFILES_SERVICE + b"\nAfter=" +
                        TMPFILES_SERVICE + b"\n", 1)


def render(abstract_sockets, native_group):
    """Return install-relative bytes using already enrolled socket unit inputs."""
    if set(abstract_sockets) != set(PROTECTED_PEERS):
        raise ValueError("Both enrolled protected socket definitions are required")
    if type(native_group) is not int or not 0 < native_group < 2**32 - 1:
        raise ValueError("The enrolled non-root Native socket group is required")
    systemd = "etc/systemd/system/"
    out = {
        systemd + "stokowski-foo.service.d/zzzz-normal-peer-sockets.conf": _dependencies(PEERS),
        systemd + "uif1348-control.service.d/70-normal-peer-sockets.conf": _dependencies((PEERS[0],)),
        "etc/tmpfiles.d/uif-normal-owner-sockets.conf": (
            "# Recreate the enrolled socket parents after reboot.\n"
            f"d /run/uif-normal-git-custody 0710 0 {native_group} -\n"
            f"d /run/uif-normal-source-owner 0710 0 {native_group} -\n"
        ).encode("ascii"),
    }
    out.update({systemd + unit: _protected(data) for unit, data in abstract_sockets.items()})
    return out
