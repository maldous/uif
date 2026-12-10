"""Pure exact-source transformations for a later supported Stock v2 rollout.

No file/service/claim/model effect occurs here. The normal protected Native
renderer owns generated Author enrollment and the strict release installer owns
physical preimages, preservation checks and selection. Never splice these
changes into either issue's product source or the organic two-file projector.
"""
import ast
from pathlib import Path

OWNER=Path('/etc/uif/ordinary-uif1348/canary-20261210/owner/control')
INNER_TARGET=OWNER/'native_site.models-v2.py'
OUTER_TARGET=Path('/opt/uif-stokowski/uif1382-canary-20261210/native-site.models-v2.py')
SENDER_TARGET=OWNER/'stock_sender.models-v2.py'
POLICY_TARGET=OWNER/'stock/model-policy.models-v2.json'
EVIDENCE_TARGET=OWNER/'stock/coding-class-evidence.models-v2.json'
NEW_PUBLIC_FILES=(INNER_TARGET,SENDER_TARGET,POLICY_TARGET,EVIDENCE_TARGET)
CLASS_INNER_TARGET=OWNER/'native_site.coding-class-v3.py'
CLASS_OUTER_TARGET=OUTER_TARGET.with_name('native-site.coding-class-v3.py')
CLASS_SENDER_TARGET=OWNER/'stock_sender.coding-class-v3.py'
CLASS_POLICY_TARGET=OWNER/'stock/coding-class-policy.models-v3.json'
CLASS_PUBLIC_FILES=(CLASS_INNER_TARGET,CLASS_SENDER_TARGET,CLASS_POLICY_TARGET)
V1_SENDER='stock_sender.scope-v1.py'
V1_SENDER_PIN='91aea9621abfd8abc8fb95b89891df8fb92fc0d23ed4ea3865e511ee32f83224'


def once(raw,old,new):
    if type(raw) is not str or raw.count(old)!=1:
        raise ValueError('Missing or ambiguous exact source dependency')
    return raw.replace(old,new,1)


def checked_python(raw):
    if type(raw) is not bytes:raise TypeError('Pinned source bytes required')
    compile(raw,'<pinned-stock-model-native>','exec')
    return raw.decode()


def native_inner(raw,*,sender_sha256,coding_class=False,current_sender=None):
    """Change only the existing physical sender loader's leaf and source pin."""
    import re
    if not re.fullmatch('[0-9a-f]{64}',sender_sha256):raise ValueError('Sender source pin required')
    text=checked_python(raw)
    # The full physical owner must already provide the retained placement seam.
    if 'observe_workspace=lambda admission:observe_for(admission,True)' not in text:
        raise ValueError('Full Native retained effect-time workspace observer required')
    sender=CLASS_SENDER_TARGET if coding_class else SENDER_TARGET
    previous_name, previous_pin = V1_SENDER, V1_SENDER_PIN
    if current_sender is not None:
        if (not isinstance(current_sender, dict) or set(current_sender) != {"target", "sha256"}
                or Path(current_sender["target"]) != OWNER / "stock_sender.candidate-v1.py"
                or not re.fullmatch("[0-9a-f]{64}", current_sender["sha256"]) or not coding_class):
            raise ValueError("Expected the selected candidate-aware Stock sender")
        previous_name = Path(current_sender["target"]).name
        previous_pin = current_sender["sha256"]
    text=once(text,repr(previous_name),repr(sender.name))
    text=once(text,repr(previous_pin),repr(sender_sha256))
    result=text.encode();checked_python(result)
    return result


def source_loader(raw,*,old_path,old_sha256,new_path,new_sha256):
    """Retarget one existing protected loader; preserve its custody checks."""
    text=checked_python(raw)
    text=once(text,repr(str(old_path)),repr(str(new_path)))
    count=text.count(repr(old_sha256))
    if count not in (1,2):
        raise ValueError('Unexpected protected source check/cache pin count')
    text=text.replace(repr(old_sha256),repr(new_sha256))
    result=text.encode();checked_python(result)
    return result


def acceptance(raw,*,coding_class=False):
    """Add only the fixed public leaves required by the selected owner edition."""
    files=CLASS_PUBLIC_FILES if coding_class else NEW_PUBLIC_FILES
    text=checked_python(raw);tree=ast.parse(text)
    assignments=[node for node in tree.body if isinstance(node,ast.Assign) and
        any(isinstance(target,ast.Name) and target.id=='PUBLIC_CANARY_FILES' for target in node.targets)]
    if not assignments:raise ValueError('Actual finite protected owner allowlist required')
    if any(str(path) in text for path in files):
        raise ValueError('Unexpected existing optional selection leaf')
    lines=text.splitlines(keepends=True);at=assignments[-1].end_lineno
    addition='PUBLIC_CANARY_FILES = PUBLIC_CANARY_FILES | frozenset((\n'+''.join(
        '    Path('+repr(str(path))+'),\n' for path in files)+'))\n'
    lines.insert(at,addition)
    result=''.join(lines).encode();checked_python(result)
    return result


def delivery_factory(raw,*,old_path,old_sha256,new_path,new_sha256):
    """Repin only its authenticated finite acceptance-reader source."""
    return source_loader(raw,old_path=old_path,old_sha256=old_sha256,new_path=new_path,new_sha256=new_sha256)


def organic_predecessor(role_manifest, deployment, canonical):
    """Preserve the selected role and overlay a verified organic deployment's targets.

    The caller verifies both input manifest digests and reads the resulting
    postimages from the installed locations. This calculation alone establishes
    no deployment fact.
    """
    expected = {"stokowski_native_provider_runner.py", "stokowski_ordinary_route_owner.py"}
    if set(Path(path).name for path in canonical) != expected or len(canonical) != len(expected):
        raise ValueError("Both canonical source blobs are required")
    if deployment.get("schema") != "uif.foo-dynamic-release/1" or deployment.get("state_effects") is not False:
        raise ValueError("Expected a Native source deployment")
    targets = {row["target"]: row for row in role_manifest["effects"]}
    if len(targets) != len(role_manifest["effects"]):
        raise ValueError("Duplicate selected role target")
    updated = set()
    for row in deployment["effects"]:
        target, member = row["target"], row["member"]
        if target in updated:
            raise ValueError("Duplicate organic deployment target")
        if member.startswith("package/"):
            if (target not in canonical or member != "package/" + Path(target).name
                    or row["after_sha256"] != canonical[target]):
                raise ValueError("Organic package differs from accepted canonical source")
        elif member not in {"launch.py", "selection.json"} and not member.startswith("assess/"):
            raise ValueError("Unexpected organic deployment member")
        previous = targets.get(target)
        if previous is not None and previous["after_sha256"] != row["before_sha256"]:
            raise ValueError("Organic preimage differs from the selected role source")
        targets[target] = row
        updated.add(target)
    if not set(canonical).issubset(updated):
        raise ValueError("Organic deployment did not include both canonical sources")
    return {**role_manifest, "effects": list(targets.values())}


def terminal_role_predecessor(raw):
    """Identify the selected terminal wrapper's single protected predecessor."""
    tree = ast.parse(checked_python(raw))
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "previous"]
    if not functions:
        return None
    if len(functions) != 1:
        raise ValueError("Ambiguous terminal role predecessor")
    def assignments_to(statements, name):
        return [node.value for node in statements if isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == name for target in node.targets)]

    assignments = assignments_to(functions[0].body, "path")
    if len(assignments) != 1:
        raise ValueError("Missing terminal role predecessor path")
    expr = assignments[0]
    if not (isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div) and
            isinstance(expr.left, ast.Name) and expr.left.id == "BASE" and
            isinstance(expr.right, ast.Constant) and expr.right.value in {
                "native-site.successor-placement-v1.py", "native-site.predecessor-family-v1.py"}):
        raise ValueError("Unknown terminal role predecessor")
    bases = assignments_to(tree.body, "BASE")
    expected_base = ast.parse(f"Path({str(OUTER_TARGET.parent)!r})", mode="eval").body
    if len(bases) != 1 or ast.dump(bases[0]) != ast.dump(expected_base):
        raise ValueError("Unexpected terminal role source directory")
    import re
    pins = assignments_to(tree.body, "PREVIOUS")
    pin = pins[0].value if len(pins) == 1 and isinstance(pins[0], ast.Constant) else None
    if not isinstance(pin, str) or not re.fullmatch(r"[0-9a-f]{64}", pin):
        raise ValueError("Missing protected terminal role predecessor pin")
    return OUTER_TARGET.parent / expr.right.value, pin


def stock_assess_catalogue_pin(raw, *, catalogue_sha256):
    """Retarget only the existing Assess catalogue source-integrity guard.

    This keeps the selected assessor and its included-only per-turn admission;
    the catalogue remains metadata-only and cannot enroll another model.
    """
    import re
    if type(catalogue_sha256) is not str or re.fullmatch('[0-9a-f]{64}',catalogue_sha256) is None:
        raise ValueError('Catalogue source pin required')
    text=checked_python(raw);tree=ast.parse(text)
    imports=[node for node in ast.walk(tree) if isinstance(node,ast.ImportFrom)
        and node.module=='uif' and any(alias.name=='stokowski_foo_stock_catalogue'
            and alias.asname=='_stock_catalogue' for alias in node.names)]
    expression="_hash.sha256(Path(_stock_catalogue.__file__).read_bytes()).hexdigest()"
    guards=[node for node in ast.walk(tree) if isinstance(node,ast.Compare)
        and ast.unparse(node.left)==expression and len(node.ops)==1
        and isinstance(node.ops[0],ast.NotEq) and len(node.comparators)==1]
    if len(imports)!=1 or len(guards)!=1:
        raise ValueError('Missing or ambiguous enrolled stock Assess catalogue guard')
    pin=guards[0].comparators[0]
    if not isinstance(pin,ast.Constant) or type(pin.value) is not str or re.fullmatch('[0-9a-f]{64}',pin.value) is None:
        raise ValueError('Existing catalogue source pin required')
    lines=text.splitlines(keepends=True)
    if pin.lineno!=pin.end_lineno:
        raise ValueError('Unexpected catalogue source pin layout')
    line=lines[pin.lineno-1]
    lines[pin.lineno-1]=line[:pin.col_offset]+repr(catalogue_sha256)+line[pin.end_col_offset:]
    result=''.join(lines).encode();checked_python(result)
    return result
