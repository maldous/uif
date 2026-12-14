"""Render the shared Foo accounting/feed launcher against enrolled code only.

This is a pure byte renderer.  Installation is responsible for protected
no-symlink placement; this module rejects any ambiguous lexical path before it
can be rendered into the launcher.
"""
from hashlib import sha256
from pathlib import PurePosixPath
import re

from uif.handoff_store import digest, require


_LAUNCHER = 'run_foo_effect_observer.py'
_MODULES = ('stokowski_foo_accounting_owner.py', 'stokowski_foo_effect_feed.py')
_OLD = b'sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))'


def _pin(value):
    require(type(value) is str and re.fullmatch(r'[0-9a-f]{64}', value),
            'foo_accounting_launcher_pin')
    return value


def _path(value):
    require(type(value) is str, 'foo_accounting_launcher_path')
    path = PurePosixPath(value)
    require(path.is_absolute() and path != PurePosixPath('/') and str(path) == value
            and '..' not in path.parts and '.' not in path.parts and '//' not in value,
            'foo_accounting_launcher_path')
    return path


def render_accounting_launcher(*, launcher_path, reviewed_launcher, reviewed_launcher_sha256,
                               forward_root, module_pins, manifest, manifest_sha256, role_launchers):
    """Return the sole approved import-root substitution for the shared launcher.

    ``module_pins`` is an explicit absolute-path-to-digest map for the two
    modules the launcher imports from ``uif``.  Both entries must also be exact
    forward members of the pinned coupled manifest.  The supplied launcher is
    merely reviewed bytes: it is never read from, nor may it share a path with,
    the forward tree.
    """
    launcher = _path(launcher_path)
    root = _path(forward_root)
    require(root.name == 'forward' and launcher.name == _LAUNCHER
            and launcher.parent.name == 'delivery' and launcher.parent.parent.name == 'tools'
            and not launcher.is_relative_to(root), 'foo_accounting_launcher_scope')
    require(type(role_launchers) is dict and set(role_launchers) == {'accounting', 'feed'}
            and set(role_launchers.values()) == {launcher_path}, 'foo_accounting_launcher_roles')
    require(type(reviewed_launcher) is bytes
            and sha256(reviewed_launcher).hexdigest() == _pin(reviewed_launcher_sha256),
            'foo_accounting_launcher_review')
    require(type(manifest) is dict and digest(manifest) == _pin(manifest_sha256)
            and type(manifest.get('members')) is dict, 'foo_accounting_launcher_manifest')
    require(manifest.get('schema') == 'uif.foo-isolation-coupled-artifacts/1'
            and type(manifest.get('directions')) is dict
            and type(manifest['directions'].get('forward')) is dict,
            'foo_accounting_launcher_manifest')
    roles = manifest['directions']['forward'].get('roles')
    require(type(roles) is dict and all(type(row) is dict for row in roles.values())
            and {name: row['launcher'] for name, row in roles.items()
                 if row.get('launcher') == launcher_path} == role_launchers,
            'foo_accounting_launcher_roles')
    shared = manifest['members'].get(launcher_path)
    require(type(shared) is dict and shared.get('role') == 'shared'
            and type(shared.get('forward')) is dict
            and type(shared['forward'].get('artifact')) is dict
            and shared['forward']['artifact'].get('sha256') == reviewed_launcher_sha256
            and shared['forward'].get('custody') == dict(uid=0, gid=0, mode=0o400, acl=None),
            'foo_accounting_launcher_preimage')
    src = root / 'src'
    expected = {str(src / 'uif' / name) for name in _MODULES}
    require(type(module_pins) is dict and set(module_pins) == expected,
            'foo_accounting_launcher_modules')
    members = manifest['members']
    for path, pin in module_pins.items():
        _path(path)
        pin = _pin(pin)
        member = members.get(path)
        require(type(member) is dict and type(member.get('forward')) is dict
                and type(member['forward'].get('artifact')) is dict
                and member['forward']['artifact'].get('sha256') == pin,
                'foo_accounting_launcher_modules')
    # The import target is unambiguous: it is not the shared launcher, is
    # within only this enrolled forward root, and no alternate module target is
    # accepted from the manifest.  The placement port must additionally perform
    # physical no-symlink checks when it writes these lexical paths.
    require(launcher_path not in expected and all(_path(path).is_relative_to(src)
                for path in expected), 'foo_accounting_launcher_scope')
    require(reviewed_launcher.count(_OLD) == 1
            and reviewed_launcher.count(b'sys.path.insert(') == 1
            and b'from uif.stokowski_foo_accounting_owner import bind_foo_accounting_owner' in reviewed_launcher
            and b'from uif.stokowski_foo_effect_feed import read_stream_profile, serve_feed' in reviewed_launcher,
            'foo_accounting_launcher_preimage')
    replacement = ('sys.path.insert(0, ' + repr(str(src)) + ')').encode('ascii')
    rendered = reviewed_launcher.replace(_OLD, replacement)
    require(rendered.count(replacement) == 1 and rendered.count(b'sys.path.insert(') == 1,
            'foo_accounting_launcher_render')
    compile(rendered, launcher_path, 'exec', dont_inherit=True)
    return rendered
