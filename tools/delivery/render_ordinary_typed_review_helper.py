"""Assemble a detached typed-role helper package for ordinary review.

This is deliberately an offline renderer.  It verifies the retained Foo
preimage, preserves every member of that package, and produces bytes/pins for
an owner to place later.  It neither reads a live profile nor writes a host
path.
"""

from hashlib import sha256
import json
import re
from pathlib import PurePosixPath

from transform_ordinary_review_broker import BROKER_SHA256, render_broker


WRAPPER_SHA256 = 'a6b4735319af6403f21a99eb4257a9c02c576afc7209e99ba98124e25e634657'
PACKAGE_MANIFEST_SHA256 = '97c1440cd62386628b56c0a4564465d488df41052d5c232fa4a97b0cd8751f67'
STREAM_SOURCE_SHA256 = '26d0c6c71cf79399505243495d1da373057df384553d82a041a6b755725687e1'
HANDOFF_STORE_SHA256 = '0bc48e2cf927ad3cde548b6413e96fbdc6eeae807d767a1e827fcd181a84616f'
# The retained Foo release contains the interpreter already pinned by the helper.
_REVIEW_PYTHON = '/opt/uif-stokowski/uif1313-normal-uif1348-414fd1d9/venv/bin/python3.12'
_SCHEMA = 'uif.ordinary-typed-review-helper/1'
_MANIFEST_SCHEMA = 'uif-role-package/1'
_HEX = re.compile(r'[a-f0-9]{64}\Z')
_LEAF = re.compile(r'[A-Za-z_][A-Za-z0-9_]*\.py\Z')
_STREAM_IMPORT = 'from ..handoff_store import Hold, decode, require, wire\n'


def _pin(value):
    if type(value) is not str or _HEX.fullmatch(value) is None:
        raise ValueError('expected sha256 pin')
    return value


def _absolute(path):
    value = PurePosixPath(path)
    if (type(path) is not str or re.fullmatch(r'/[A-Za-z0-9_./-]+', path) is None
            or not value.is_absolute() or str(value) == '/'
            or '..' in value.parts or str(value) != path):
        raise ValueError('expected canonical absolute path')
    return value


def _wire(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _decode_manifest(raw, expected_sha256):
    if type(raw) is not bytes or sha256(raw).hexdigest() != _pin(expected_sha256):
        raise ValueError('package manifest pin differs')
    try:
        value = json.loads(raw, object_pairs_hook=lambda pairs: _unique(pairs))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError('invalid package manifest') from None
    if (type(value) is not dict or set(value) != {'schema', 'files'}
            or value['schema'] != _MANIFEST_SCHEMA or type(value['files']) is not dict
            or not value['files'] or any(_LEAF.fullmatch(name) is None or not _HEX.fullmatch(pin)
                                         for name, pin in value['files'].items())):
        raise ValueError('invalid package manifest')
    return value


def _unique(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError('duplicate package manifest field')
    return value


def _checked_base(manifest, files):
    if type(files) is not dict or set(files) != set(manifest['files']):
        raise ValueError('package member set differs')
    checked = {}
    for name, expected in manifest['files'].items():
        raw = files[name]
        if type(raw) is not bytes or sha256(raw).hexdigest() != expected:
            raise ValueError('package member pin differs')
        checked[name] = raw
    if (manifest['files'].get('role_broker.py') != BROKER_SHA256
            or '__init__.py' not in checked):
        raise ValueError('effective broker package differs')
    return checked


def flatten_stream_child(raw):
    """Return the importable, process-free stream portion of the guarded child."""
    if type(raw) is not bytes or sha256(raw).hexdigest() != STREAM_SOURCE_SHA256:
        raise ValueError('guarded stream source pin differs')
    source = raw.decode('utf-8')
    if source.count(_STREAM_IMPORT) != 1:
        raise ValueError('guarded stream import anchor differs')
    source = source.replace(_STREAM_IMPORT, 'from .handoff_store import Hold, decode, require, wire\n')
    marker = '\ndef run(*, codex, raw):\n'
    if source.count(marker) != 1:
        raise ValueError('guarded stream boundary differs')
    source = source.split(marker, 1)[0]
    if 'subprocess.Popen' in source or 'os.fork(' in source:
        raise ValueError('guarded stream unexpectedly creates a process')
    compile(source, 'ordinary_guarded_stock_child.py', 'exec', dont_inherit=True)
    return source.encode()


def _render_wrapper(raw, *, package_root, manifest_sha256, broker_sha256, retirement_only):
    if type(raw) is not bytes or sha256(raw).hexdigest() != WRAPPER_SHA256:
        raise ValueError('typed helper wrapper pin differs')
    root = _absolute(package_root)
    if root.name != 'uif':
        raise ValueError('typed helper package root differs')
    helper = str(root / 'role_broker.py')
    manifest = str(root.parent / 'uif-role-package.json')
    source = raw.decode('utf-8')
    replacements = (
        ("python='/usr/bin/python3.12'", f"python='{_REVIEW_PYTHON}'"),
        ("helper='/opt/uif-stokowski/private-tmp-fix-20261113-a1/uif/role_broker.py'",
         f"helper='{helper}'"),
        (f"helper_sha='{BROKER_SHA256}'", f"helper_sha='{broker_sha256}'"),
        ("manifest='/opt/uif-stokowski/private-tmp-fix-20261113-a1/uif-role-package.json'",
         f"manifest='{manifest}'"),
        (f"manifest_sha='{PACKAGE_MANIFEST_SHA256}'", f"manifest_sha='{manifest_sha256}'"),
    )
    if retirement_only:
        replacements += (('in start|observe|cancel)', 'in retire)'),)
    for prior, replacement in replacements:
        if source.count(prior) != 1:
            raise ValueError('typed helper wrapper anchor differs')
        source = source.replace(prior, replacement)
    return source.encode()


def render_ordinary_typed_review_helper(*, wrapper, base_manifest, base_files,
                                        stream_source, handoff_store_source,
                                        package_root, typed_config_path,
                                        typed_config_sha256, retirement_only=False):
    """Return detached package/wrapper inputs for one future protected install.

    The new helper reads its own separately pinned typed-role configuration
    at runtime. The renderer requires its protected reference and digest.
    """
    manifest = _decode_manifest(base_manifest, PACKAGE_MANIFEST_SHA256)
    files = _checked_base(manifest, base_files)
    if (type(handoff_store_source) is not bytes
            or sha256(handoff_store_source).hexdigest() != HANDOFF_STORE_SHA256):
        raise ValueError('handoff store source pin differs')
    stream = flatten_stream_child(stream_source)
    typed_path = str(_absolute(typed_config_path))
    typed_pin = _pin(typed_config_sha256)
    broker = render_broker(files['role_broker.py'], typed_config_path=typed_path,
                           typed_config_sha256=typed_pin, retirement_only=retirement_only)
    files = {**files, 'role_broker.py': broker,
             'ordinary_guarded_stock_child.py': stream,
             'handoff_store.py': handoff_store_source}
    output_manifest = _wire({'schema': _MANIFEST_SCHEMA,
                             'files': {name: sha256(raw).hexdigest()
                                       for name, raw in sorted(files.items())}})
    output_manifest_sha256 = sha256(output_manifest).hexdigest()
    wrapper = _render_wrapper(wrapper, package_root=package_root,
                              manifest_sha256=output_manifest_sha256,
                              broker_sha256=sha256(broker).hexdigest(), retirement_only=retirement_only)
    return {
        'schema': _SCHEMA,
        'wrapper': wrapper,
        'package_manifest': output_manifest,
        'package_files': files,
        'pins': {
            'wrapper_preimage_sha256': WRAPPER_SHA256,
            'base_package_manifest_sha256': PACKAGE_MANIFEST_SHA256,
            'effective_broker_preimage_sha256': BROKER_SHA256,
            'stream_preimage_sha256': STREAM_SOURCE_SHA256,
            'handoff_store_preimage_sha256': HANDOFF_STORE_SHA256,
            'wrapper_sha256': sha256(wrapper).hexdigest(),
            'package_manifest_sha256': output_manifest_sha256,
            'role_broker_sha256': sha256(broker).hexdigest(),
        },
        'typed_config': {'path': typed_path, 'sha256': typed_pin},
    }
