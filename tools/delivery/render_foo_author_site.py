#!/usr/bin/env python3
"""Render the protected Native Author adapter from existing owner originals."""

from argparse import ArgumentParser
import ast
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path
import re
import sys


def _pin(value):
    if type(value) is not str or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("Expected an independently recorded SHA-256 pin")
    return value


def _check(data, pin, limit):
    if type(data) is not bytes or not 0 < len(data) <= limit:
        raise ValueError("Protected Author input is missing or exceeds its bound")
    if not compare_digest(sha256(data).hexdigest(), _pin(pin)):
        raise ValueError("Protected Author input differs from the selected original")
    return data


def render(manifest, owner_source, *, manifest_sha256, owner_sha256,
           installation_sha256, release_sha256):
    """Assemble an adapter; neither issue credentials nor run owner callbacks."""
    _check(manifest, manifest_sha256, 65536)
    _check(owner_source, owner_sha256, 90000)
    _pin(installation_sha256)
    _pin(release_sha256)

    # Existing launcher checks an independent pin of these final bytes before
    # compiling them. The exact enrolled owner source remains private.
    source = owner_source.decode("utf-8")
    tree = ast.parse(source)
    factories = [n for n in tree.body if isinstance(n, ast.FunctionDef)
                 and n.name == "build_enrolled_author_inputs"]
    if len(factories) != 1:
        raise ValueError("Expected exactly one enrolled Author input factory")
    adapter = f'''"""Protected generated Foo Native Author adapter."""

from uif.stokowski_foo_author_enrollment import bind_pinned_foo_author_site

_OWNER_SOURCE = {source!r}
_MANIFEST = {manifest!r}


def build_author_ports(*, composition, orchestration, publication):
    # Load only the exact owner source embedded in this independently pinned
    # site. Do not resolve module paths or provider identities from discovery.
    site = {{"__name__": "_uif_protected_author_inputs"}}
    exec(compile(_OWNER_SOURCE, "<enrolled Author owner>", "exec"), site)
    inputs = site["build_enrolled_author_inputs"](
        composition=composition, orchestration=orchestration, publication=publication)
    required = {{"read_control_decision", "observe_workspace", "senders"}}
    if type(inputs) is not dict or set(inputs) - {{"prepared_author", "continue_dispatch", "normal_delivery_ready", "normal_delivery_restore", "read_retained_control_decision", "read_reclaimed_admission", "observe_retained_workspace"}} != required:
        raise ValueError("Enrolled Author owner did not return its typed ports")
    builder = bind_pinned_foo_author_site(
        manifest=_MANIFEST, manifest_sha256={manifest_sha256!r},
        installation_sha256={installation_sha256!r}, release_sha256={release_sha256!r},
        **inputs)
    return builder(composition=composition, orchestration=orchestration,
                   publication=publication)
'''.encode("utf-8")
    if len(adapter) > 131072:
        raise ValueError("Generated Author site exceeds the launcher bound")
    compile(adapter, "ordinary_author_runtime_site.py", "exec")
    return adapter


def _read(path, maximum):
    with path.open("rb") as stream:
        return stream.read(maximum + 1)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--owner-source", required=True, type=Path)
    for flag in ("manifest", "owner", "installation", "release"):
        parser.add_argument(f"--{flag}-sha256", required=True)
    args = parser.parse_args()
    sys.stdout.buffer.write(render(
        _read(args.manifest, 65536), _read(args.owner_source, 90000),
        manifest_sha256=args.manifest_sha256, owner_sha256=args.owner_sha256,
        installation_sha256=args.installation_sha256, release_sha256=args.release_sha256))


if __name__ == "__main__":
    main()
