"""Extract the exact reviewed workspace-freeze primitives, not the canary owner."""
import ast
from hashlib import sha256

from uif.effect_authority import pinned_sha
from uif.handoff_store import require

# The source-only extraction retains the approved low-level implementation.
# It omits issue lists, service policy, record roots and the canary receiver.
_NAMES = frozenset({"Refused", "need", "canonical", "mounts", "nearest", "isolated_target",
                   "_MountAttr", "_syscall", "fd_mount_id", "clone_readonly_mount",
                   "freeze_handles"})


def render(source, *, expected_sha256):
    require(type(source) is bytes and len(source) <= 131072
            and sha256(source).hexdigest() == pinned_sha(expected_sha256),
            "foo_freeze_primitive_source")
    text = source.decode("utf-8")
    tree = ast.parse(text)
    definitions = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef))
                   and node.name in _NAMES]
    require(len(definitions) == len(_NAMES) and {node.name for node in definitions} == _NAMES
            and not any(node.decorator_list for node in definitions),
            "foo_freeze_primitive_definitions")
    imports = [node for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))]
    require(all(isinstance(node, ast.Import) or node.level == 0 for node in imports),
            "foo_freeze_primitive_imports")
    # Enroll only the literal syscall constants that the extracted definitions
    # refer to. Refuse a computed or nonliteral top-level initializer.
    referenced = {node.id for part in definitions for node in ast.walk(part) if isinstance(node, ast.Name)}
    constants = []
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
            continue
        name = node.targets[0].id
        if not name.isupper() or name not in referenced:
            continue
        if name == "_LIBC":
            require(ast.unparse(node.value) == "ctypes.CDLL(None, use_errno=True)",
                    "foo_freeze_primitive_libc")
        else:
            require(type(ast.literal_eval(node.value)) is int, "foo_freeze_primitive_constant")
        constants.append(node)
    selected = sorted([*imports, *definitions, *constants], key=lambda node: node.lineno)
    raw = ('"""Detached restricted Foo workspace-freeze primitives."""\n'
           + "\n\n".join(ast.get_source_segment(text, node) for node in selected) + "\n").encode()
    compile(raw, "<detached-foo-freeze-primitives>", "exec")
    return raw
