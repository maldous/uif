"""Render pinned, inert Foo role sites for an isolated replacement.

The renderer consumes source bytes only to verify the reviewed predecessor
entrypoint shape.  It never evaluates predecessor code or accepts code through
its command line.
"""
import ast
from hashlib import sha256
from pathlib import Path
import re


_ENTRY = {'native': 'build_author_ports', 'probe': 'main', 'source': 'main',
          'publisher': 'main', 'custody': 'main', 'control': 'get_inputs'}


def _pin(value):
    if type(value) is not str or not re.fullmatch(r'[0-9a-f]{64}', value):
        raise ValueError('Expected protected digest')
    return value


def _path(value):
    path = Path(value) if type(value) is str else None
    if (path is None or not path.is_absolute() or path == Path('/') or '..' in path.parts
            or str(path) != value):
        raise ValueError('Expected protected enrollment path')
    return value


def render(preimage, preimage_sha256, *, enrollment_path, enrollment_sha256, role,
           profile_path=None, profile_sha256=None):
    """Return one compiled wrapper bound to a protected isolated enrollment."""
    if type(preimage) is not bytes or sha256(preimage).hexdigest() != _pin(preimage_sha256):
        raise ValueError('Changed role-site preimage')
    if role != 'native':
        raise ValueError('Expected Native author site')
    _path(enrollment_path)
    _pin(enrollment_sha256)
    tree = ast.parse(preimage.decode('utf-8'))
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
    if [node.name for node in functions] != [_ENTRY[role]]:
        raise ValueError('Unexpected protected role entrypoint')
    _path(profile_path)
    _pin(profile_sha256)
    body = f'''def build_author_ports(*, composition, orchestration, publication):
    if getattr(composition, "_foo_configured_normal_launcher", None) is not None:
        raise ValueError("Duplicate normal launcher")
    launch, read_custody = bind_isolated_role(Path(_ENROLLMENT), _ENROLLMENT_SHA256, "native")
    selected = launch.native(profile_path=Path(_PROFILE), profile_sha256=_PROFILE_SHA256,
                             read_custody=read_custody)
    ports = selected.build_author_ports(composition=composition, orchestration=orchestration,
                                        publication=publication)
    composition._foo_configured_normal_launcher = selected
    return ports
'''
    output = f'''"""Generated isolated Foo {role} role site."""
from pathlib import Path
from uif.stokowski_foo_isolation_site import bind_isolated_role

_ENROLLMENT = {enrollment_path!r}
_ENROLLMENT_SHA256 = {enrollment_sha256!r}
'''
    output += f'_PROFILE = {profile_path!r}\n_PROFILE_SHA256 = {profile_sha256!r}\n'
    output += '\n' + body
    if len(output.encode()) > 65536:
        raise ValueError('Isolated role site exceeds bound')
    compile(output, f'isolated-{role}-site.py', 'exec', dont_inherit=True)
    return output.encode()


def render_service(preimage, preimage_sha256, *, enrollment_path, enrollment_sha256,
                   role, profile_path=None, profile_sha256=None):
    """Render one of the six real Foo role entrypoints from pinned source."""
    if role not in _ENTRY:
        raise ValueError('Unsupported isolated role')
    if role == 'native':
        return render(preimage, preimage_sha256, enrollment_path=enrollment_path,
                      enrollment_sha256=enrollment_sha256, role=role,
                      profile_path=profile_path, profile_sha256=profile_sha256)
    if type(preimage) is not bytes or sha256(preimage).hexdigest() != _pin(preimage_sha256):
        raise ValueError('Changed role-site preimage')
    _path(enrollment_path)
    _pin(enrollment_sha256)
    source = preimage.decode('utf-8')
    tree = ast.parse(source)
    functions = [node.name for node in tree.body if isinstance(node, ast.FunctionDef)]
    if _ENTRY[role] not in functions:
        raise ValueError('Unexpected protected role entrypoint')
    if role in ('publisher', 'custody'):
        # Independent socket launchers live beside their src directory. Coupled
        # launchers live at <role-root>/tools/delivery/<role>.py instead.
        original = 'sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))'
        inserts = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                   and ast.unparse(node.func) == 'sys.path.insert']
        if (len(inserts) != 1 or source.splitlines().count(original) != 1
                or ast.get_source_segment(source, inserts[0]) != original
                or not any(isinstance(node, ast.Expr) and node.value is inserts[0]
                           for node in tree.body)):
            raise ValueError('Unexpected protected socket import root')
        source = source.replace(original,
            'sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))', 1)
    header = ('from pathlib import Path as _IsolatedPath\n'
              f'_IsolatedEnrollment = {enrollment_path!r}\n'
              f'_IsolatedEnrollmentSha256 = {enrollment_sha256!r}\n\n')
    if role == 'control':
        output = source + "\n" + header + f'''\n_RealGetInputs = get_inputs
def get_inputs(*, assembly, stop, **kwargs):
    from uif.stokowski_foo_isolation_site import bind_isolated_role as _BindIsolated
    launch, _ = _BindIsolated(_IsolatedPath(_IsolatedEnrollment), _IsolatedEnrollmentSha256, "control")
    return launch.writer(_RealGetInputs, assembly=assembly, stop=stop, **kwargs)
'''
    else:
        header = ('from uif.stokowski_foo_isolation_site import bind_isolated_role as _BindIsolated\n'
                  + header)
        anchor = re.compile(r'if __name__\s*==\s*["\']__main__["\']:\n\s*main\(\)')
        if len(anchor.findall(source)) != 1 or source.count('def main(') != 1:
            raise ValueError('Unexpected protected service main')
        method = 'probe' if role == 'probe' else 'writer'
        renamed = source.replace('def main(', 'def _isolated_real_main(', 1)
        replacement = f'''def main():
    launch, _ = _BindIsolated(_IsolatedPath(_IsolatedEnrollment), _IsolatedEnrollmentSha256, {role!r})
    return launch.{method}(_isolated_real_main)

if __name__ == "__main__":
    main()'''
        if role in ('publisher', 'custody'):
            parse = '    args = p.parse_args()'
            if renamed.count(parse) != 1:
                raise ValueError('Expected socket role argument')
            renamed = renamed.replace(parse, parse + f"\n    if args.role != {role!r}:\n        raise ValueError('Wrong isolated socket role')")
        output = anchor.sub(lambda _: header + replacement, renamed)
    compile(output, f'isolated-{role}-service.py', 'exec', dont_inherit=True)
    return output.encode()
