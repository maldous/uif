"""Render the normal delivery bridge from an independently pinned owner source."""
import ast
from hashlib import sha256


def render(source, *, expected_sha256):
    """No imports or calls into the provided owner are made while rendering."""
    if (type(source) is not bytes or len(source) > 60000
            or sha256(source).hexdigest() != expected_sha256):
        raise ValueError("Normal delivery owner source pin differs")
    tree = ast.parse(source)
    if sum(type(node) is ast.FunctionDef and node.name == "build_foo_delivery_ports"
           for node in tree.body) != 1:
        raise ValueError("Expected one existing normal delivery owner factory")
    output = f"""from hashlib import sha256
from uif.stokowski_foo_delivery_site import bind_foo_control_scoped_delivery_ports

_OWNER = {source!r}
_PIN = {expected_sha256!r}

def build_foo_delivery_ports(*, composition, orchestration, publication, release):
    if sha256(_OWNER).hexdigest() != _PIN:
        raise ValueError("Enrolled normal delivery owner changed")
    owner = {{"__name__": "_uif_enrolled_normal_delivery_owner"}}
    exec(compile(_OWNER, "<enrolled normal delivery owner>", "exec"), owner)
    ports = owner["build_foo_delivery_ports"](composition=composition,
        orchestration=orchestration, publication=publication, release=release)
    return bind_foo_control_scoped_delivery_ports(composition=composition, ports=ports)
""".encode()
    if len(output) > 90000:
        raise ValueError("Normal delivery bridge exceeds the selected site owner bound")
    return output
