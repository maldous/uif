"""Composition for the fixed OffMenu native ingress, not a public entrypoint.

Only private, protected deployment composition imports this module and obtains
the maintained OffMenu modules from its verified immutable release shelf.
"""

from typing import NamedTuple

from scoped_reviewed_release import PROFILE, SHA256

REPOSITORY = "maldous/offmenu"
ROUTE = ("offmenu", REPOSITORY, PROFILE)
OFFMENU_SOURCE = "f40db673ac8d1c39d6b32146198210a09b6ef309"
OFFMENU_TREE = "1880f68de14946f5dd66fe231ae943e2abb77598"


def prepare_fixed_native_package(package, operation, *, owner, publisher,
                                 config_pins, acceptance):
    """Call only inside the protected owner process after role authentication.

    This is not an action, transport, permission check or acceptance issuer.
    The trusted caller supplies the exact reviewed module, original operation,
    existing package acceptance and in-custody role snapshots; never decode
    them from request JSON or derive them from Windmill run identity.
    """
    if type(operation) is not str or not SHA256.fullmatch(operation):
        raise ValueError("INVALID_OFFMENU_PREPARATION_ORIGINAL")
    if (type(owner) is not package.OwnerPackageInputs
            or type(publisher) is not package.PublisherPackageInput
            or type(acceptance) is not package.PackageAcceptance):
        raise TypeError("INVALID_OFFMENU_PREPARATION_INPUTS")
    reviewed = (OFFMENU_SOURCE, OFFMENU_TREE)
    if any((item.head, item.tree) != reviewed for item in (owner, publisher, acceptance)):
        raise PermissionError("UNQUALIFIED_OFFMENU_SOURCE")

    # Canonical create-only operation slot; never catch a partial/already
    # existing result and call the composer again.
    receipt = package.prepare_split_role_package(
        operation, owner=owner, publisher=publisher,
        config_pins=config_pins, acceptance=acceptance)
    if (type(receipt) is not dict
            or set(receipt) != {"schema", "head", "tree", "package_sha256", "role_sha256"}
            or receipt["schema"] != "offmenu.owner-local-package-receipt/1"
            or (receipt["head"], receipt["tree"]) != reviewed
            or type(receipt["role_sha256"]) is not dict
            or set(receipt["role_sha256"]) != {
                "owner_source", "owner_venv", "owner_config", "publisher", "publisher_config"}
            or any(type(value) is not str or not SHA256.fullmatch(value)
                   for value in (receipt["package_sha256"], *receipt["role_sha256"].values()))):
        raise RuntimeError("OFFMENU_PREPARATION_RECEIPT_MISMATCH")
    return receipt


class ProtectedOffMenuApproval(NamedTuple):
    owner: str
    operation_id: str
    release_sha256: str
    package_sha256: str
    protected_request_sha256: str
    head: str
    tree: str
