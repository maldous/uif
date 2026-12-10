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


def native_inner(raw,*,sender_sha256):
    """Change only the existing physical sender loader's leaf and source pin."""
    import re
    if not re.fullmatch('[0-9a-f]{64}',sender_sha256):raise ValueError('Sender source pin required')
    text=checked_python(raw)
    # The full physical owner must already provide the retained placement seam.
    if 'observe_workspace=lambda admission:observe_for(admission,True)' not in text:
        raise ValueError('Full Native retained effect-time workspace observer required')
    text=once(text,repr(V1_SENDER),repr(SENDER_TARGET.name))
    text=once(text,repr(V1_SENDER_PIN),repr(sender_sha256))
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


def acceptance(raw):
    """Add exactly the four new Root metadata/source leaves, without a prefix grant."""
    text=checked_python(raw);tree=ast.parse(text)
    assignments=[node for node in tree.body if isinstance(node,ast.Assign) and
        any(isinstance(target,ast.Name) and target.id=='PUBLIC_CANARY_FILES' for target in node.targets)]
    if not assignments:raise ValueError('Actual finite protected owner allowlist required')
    if any(str(path) in text for path in NEW_PUBLIC_FILES):
        raise ValueError('Unexpected existing optional selection leaf')
    lines=text.splitlines(keepends=True);at=assignments[-1].end_lineno
    addition='PUBLIC_CANARY_FILES = PUBLIC_CANARY_FILES | frozenset((\n'+''.join(
        '    Path('+repr(str(path))+'),\n' for path in NEW_PUBLIC_FILES)+'))\n'
    lines.insert(at,addition)
    result=''.join(lines).encode();checked_python(result)
    return result


def delivery_factory(raw,*,old_path,old_sha256,new_path,new_sha256):
    """Repin only its authenticated finite acceptance-reader source."""
    return source_loader(raw,old_path=old_path,old_sha256=old_sha256,new_path=new_path,new_sha256=new_sha256)
