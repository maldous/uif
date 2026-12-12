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


def render_writer_observer(source, *, expected_sha256):
    """Parameterize the protected observer with enrolled writer facts.

    Preserve the incumbent workspace, sandbox, executable, mount and quietness
    checks. No issue ID, process identity, or namespace comes from the socket.
    """
    raw = render(source, expected_sha256=expected_sha256)
    text = source.decode("utf-8")
    tree = ast.parse(text)
    freezers = [part for part in tree.body if isinstance(part, ast.ClassDef) and part.name == "FreezeOwner"]
    views = [part for part in tree.body if isinstance(part, ast.ClassDef) and part.name == "WriterView"]
    properties = [part for part in tree.body if isinstance(part, ast.FunctionDef) and part.name == "properties"]
    require(len(freezers) == len(views) == len(properties) == 1,
            "foo_freeze_writer_observer_definitions")
    methods = [part for part in freezers[0].body if isinstance(part, ast.FunctionDef) and part.name == "observe"]
    require(len(methods) == 1 and ast.unparse(methods[0].args) == "self, workspace, *, require_quiet"
            and [ast.unparse(d) for d in views[0].decorator_list] == ["dataclass(frozen=True)"],
            "foo_freeze_writer_observer_shape")

    names = {"WRITER": "writer_unit", "BUILD": "writer_build", "ROOT": "workspace_root"}
    seen = []

    class Parameterize(ast.NodeTransformer):
        def visit_Name(self, node):
            if node.id in names:
                seen.append(node.id)
                return ast.copy_location(ast.Name(id=names[node.id], ctx=ast.Load()), node)
            return node

        def visit_Attribute(self, node):
            if isinstance(node.value, ast.Name) and node.value.id == "self" and node.attr == "native_pid":
                seen.append("native_pid")
                return ast.copy_location(ast.Name(id="native_pid", ctx=ast.Load()), node)
            return self.generic_visit(node)

        def visit_Constant(self, node):
            if node.value in (1000, "1000"):
                seen.append("writer_uid")
                expr = ast.parse("str(writer_uid)" if type(node.value) is str else "writer_uid", mode="eval").body
                return ast.copy_location(expr, node)
            return node

    method = Parameterize().visit(methods[0])
    require({item for item in seen} == {*names, "native_pid", "writer_uid"}
            and seen.count("writer_uid") == 2 and not any(
                isinstance(node, ast.Name) and node.id == "self" for stmt in method.body for node in ast.walk(stmt)),
            "foo_freeze_writer_observer_parameters")
    method.name = "observe_enrolled_writer"
    method.args = ast.parse("def x(workspace, *, require_quiet, writer_unit, writer_uid, writer_build,"
                            " workspace_root, native_pid): pass").body[0].args
    guards = ast.parse("""
need(type(writer_unit) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.@-]*[.]service', writer_unit)
     and type(writer_uid) is int and writer_uid > 0 and type(native_pid) is int and native_pid > 0
     and type(require_quiet) is bool and type(writer_build) is str and re.fullmatch(r'[0-9a-f]{64}', writer_build)
     and isinstance(workspace_root, Path) and workspace_root.is_absolute()
     and isinstance(workspace, Path) and workspace.parent == workspace_root,
     'custody-ordinary-writer-binding')
""").body
    method.body = guards + method.body
    rendered = raw + ("\n\n" + ast.unparse(views[0]) + "\n\n" + ast.unparse(properties[0])
                      + "\n\n" + ast.unparse(method) + "\n").encode()
    compile(rendered, "<detached-foo-enrolled-writer>", "exec")
    return rendered
