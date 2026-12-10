#!/usr/bin/env python3
"""Render Native Author inputs around an independently pinned sender owner.

The output is source for render_foo_author_site, not a commissioned identity.
Neither input source nor a callback is executed by this tool.
"""

import argparse
import ast
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path
import re
import sys


def render(sender_owner, *, sender_owner_sha256, policy_sha256, installation_sha256,
           policy_path, admission_root, workspace_root, journal_root, source_records,
           native_uid=1000):
    for pin in (sender_owner_sha256, policy_sha256, installation_sha256):
        if type(pin) is not str or re.fullmatch("[0-9a-f]{64}", pin) is None:
            raise ValueError("Expected independently retained Author input pins")
    if (type(sender_owner) is not bytes or not 0 < len(sender_owner) <= 65536
            or not compare_digest(sha256(sender_owner).hexdigest(), sender_owner_sha256)):
        raise ValueError("Author sender owner differs from the selected source")
    paths = (policy_path, admission_root, workspace_root, journal_root, source_records)
    if (any(not isinstance(path, Path) or not path.is_absolute() or path == Path("/")
            or ".." in path.parts for path in paths)
            or type(native_uid) is not int or native_uid <= 0):
        raise ValueError("Expected protected owner locations and Native identity")
    source = sender_owner.decode("utf-8")
    factories = [node for node in ast.parse(source).body
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and node.name == "build_enrolled_author_senders"]
    if len(factories) != 1 or not isinstance(factories[0], ast.FunctionDef):
        raise ValueError("Expected the enrolled sender owner's synchronous factory")
    rendered = f'''"""Protected Native Author owner inputs; independent selection required."""
from pathlib import Path
from uif.stokowski_foo_author_owner_site import build_foo_author_attempt_inputs, bind_retained_author_source_reader
from uif.stokowski_cloudflare.ordinary_foo_native_host_binding import _source_reader

_SENDER_OWNER = {source!r}

def build_enrolled_author_inputs(*, composition, orchestration, publication):
    site = {{"__name__": "_uif_enrolled_author_sender"}}
    exec(compile(_SENDER_OWNER, "<enrolled Author sender>", "exec"), site)
    supplied = site["build_enrolled_author_senders"](
        composition=composition, orchestration=orchestration, publication=publication)
    if type(supplied) is not dict or set(supplied) - {{"prepared_author", "continue_dispatch", "normal_delivery_ready", "normal_delivery_restore"}} != {{"senders"}}:
        raise ValueError("Author sender owner did not return protected sender ports")
    return build_foo_author_attempt_inputs(
        policy_path=Path({str(policy_path)!r}), policy_sha256={policy_sha256!r},
        installation_sha256={installation_sha256!r},
        admission_root=Path({str(admission_root)!r}), workspace_root=Path({str(workspace_root)!r}),
        journal_root=Path({str(journal_root)!r}), native_uid={native_uid!r},
        observe_source=_source_reader(Path({str(source_records)!r})),
        observe_retained_source=bind_retained_author_source_reader(Path({str(source_records)!r})), **supplied)
'''.encode("utf-8")
    if len(rendered) > 90000:
        raise ValueError("Author owner exceeds the outer renderer bound")
    compile(rendered, "<Native Author owner inputs>", "exec")
    return rendered


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sender-owner", type=Path, required=True)
    for name in ("sender-owner", "policy", "installation"):
        parser.add_argument("--" + name + "-sha256", required=True)
    for name in ("policy-path", "admission-root", "workspace-root", "journal-root", "source-records"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = vars(parser.parse_args())
    path = args.pop("sender_owner")
    with path.open("rb") as stream:
        sender_owner = stream.read(65537)
    sys.stdout.buffer.write(render(sender_owner, **args))


if __name__ == "__main__":
    main()
