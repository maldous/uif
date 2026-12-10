#!/usr/bin/env python3
"""Render exact Foo launcher, frozen Assess site, and selection; never install."""

from argparse import ArgumentParser
import ast
import hashlib
import io
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile, ZipInfo


_SITE = "ordinary_assessment_site.openai-capped-v3.py"
_OWNER = "ordinary_author_runtime_site.py"
_BRIDGE = "stokowski_foo_author_runtime.py"
_SELECT = "selection.json"


def _digest(content):
    return hashlib.sha256(content).hexdigest()


def _replace(source, original, successor):
    if source.count(original) != 1:
        raise ValueError("Exact Foo Author overlay anchor does not match")
    return source.replace(original, successor, 1)


def _pinned(path, expected, maximum=4 * 1024 * 1024):
    with path.open("rb") as stream:
        body = stream.read(maximum + 1)
    if not body or len(body) > maximum or _digest(body) != expected:
        raise ValueError(f"Exact Author rollout preimage differs: {path.name}")
    return body


def render(launcher, assess_site, selection, *, author_site_sha256=None,
           author_bridge_sha256=None, authority_transport_pins=None):
    """Use byte-exact passed preimages; unarmed when no enrolled site is pinned."""
    if (author_site_sha256 is None) != (author_bridge_sha256 is None) or any(
        type(pin) is not str or not re.fullmatch(r"[0-9a-f]{64}", pin)
        for pin in (author_site_sha256, author_bridge_sha256) if pin is not None
    ):
        raise ValueError("Author site and bridge must both be independently pinned")
    selector = json.loads(selection)
    if (type(selector) is not dict or selector.get("schema") != "uif.stokowski-commissioned-normal/1"
            or selector.get("unit") != "stokowski-foo.service" or selector.get("mode") != "normal"
            or selector.get("launcher_sha256") != _digest(launcher)):
        raise ValueError("Selected Foo launcher differs from its original receipt")
    site = assess_site.decode("utf-8")
    site = _replace(
        site,
        "                       managed_codex=None, stock_assessment_inputs=None, composition=None):\n",
        "                       managed_codex=None, stock_assessment_inputs=None, composition=None,\n"
        "                       author_runtime=None):\n",
    )
    site = _replace(
        site,
        "    bind_mixed_routing(release)(orchestrator,publication)\n",
        "    if author_runtime is None:\n"
        "        bind_mixed_routing(release)(orchestrator,publication)\n"
        "    else:\n"
        "        author_runtime.install_roster(release, orchestrator, publication, preserve_assess=True)\n",
    )
    launcher_text = launcher.decode("utf-8")
    if authority_transport_pins is not None:
        prior, successor = authority_transport_pins
        if any(type(v) is not str or re.fullmatch(r"[0-9a-f]{64}", v) is None
               for v in (prior, successor)):
            raise ValueError("Exact transport pins required")
        launcher_text = _replace(launcher_text, f"(\"remote_authority\", '{prior}')",
                                 f"(\"remote_authority\", '{successor}')")
    site_pin = _digest(site.encode("utf-8"))
    old_site_pin = _digest(assess_site)
    # Keep the launcher, closure and installer pin for the existing site mutually bound.
    launcher_text = _replace(
        launcher_text, f"'{_SITE}', '{old_site_pin}'", f"'{_SITE}', '{site_pin}'",
    )
    site_support = (
        '    _maint = Path("/opt/uif-stokowski/uif1359-local-maintenance-7d054c2")\n'
        '    def _module_bytes(name, digest):\n'
        '        member = _maint / name\n'
        '        raw = _CRaw(member, 131072)\n'
        '        if _CHash.sha256(raw).hexdigest() != digest:\n'
        '            raise ValueError("Ordinary assessment helper pin changed")\n'
        '        ns = {"__name__": "_uif_production_assessment_site", "__file__": str(member)}\n'
        '        exec(compile(raw, str(member), "exec"), ns)\n'
        '        return ns\n'
    )
    launcher_text = _replace(launcher_text, site_support, "")
    configure = "    configure(runner, orchestrator, publication, **_launch_options, assess_only=True,\n"
    bridge_support = f'''    _author_runtime = None
    _author_site_pin = {author_site_sha256!r}
    if _author_site_pin is not None:
        try:
            _bridge_path = _GuardedPath(__file__).parent / "venv/lib/python3.12/site-packages/uif/{_BRIDGE}"
            if _CHash.sha256(_CRaw(_bridge_path, 131072)).hexdigest() != {author_bridge_sha256!r}:
                raise ValueError("Foo Author bridge differs from its approved pin")
            from uif.stokowski_foo_author_runtime import FooAuthorStartup
            _author_site = _module_bytes("{_OWNER}", _author_site_pin)
            _author_runtime = FooAuthorStartup(_author_site["build_author_ports"](
                composition=_RemoteComposition, orchestration=orchestrator, publication=publication,
            ))
        except (FileNotFoundError, OSError, ValueError, TypeError, KeyError, TimeoutError, ImportError) as _author_error:
            print("UIF Author owner not enrolled; Assess remains mounted: "
                  + type(_author_error).__name__, flush=True)
    _author_options = _author_runtime.launcher_ports() if _author_runtime is not None else {{}}
'''
    launcher_text = _replace(
        launcher_text, configure,
        site_support + bridge_support + configure.replace("assess_only=True,", "assess_only=True, **_author_options,"),
    )
    launcher_text = _replace(
        launcher_text, '        _assessment_options = {"composition": _RemoteComposition}\n',
        '        _assessment_options = {"composition": _RemoteComposition}\n'
        '        if _author_runtime is not None:\n'
        '            _assessment_options["author_runtime"] = _author_runtime\n',
    )
    start_owner = r"^(?P<indent> +)return await _native_owner_start\(owner\)\n"
    receiver_lines = (
        "if _author_runtime is None:\n",
        "    return await _native_owner_start(owner)\n",
        "with _author_runtime.owner_running(owner):\n",
        "    return await _native_owner_start(owner)\n",
    )
    launcher_text, count = re.subn(start_owner,
        lambda hit: "".join(hit["indent"] + line for line in receiver_lines),
        launcher_text, flags=re.MULTILINE)
    if count != 1:
        raise ValueError("Exact Foo owner-loop overlay anchor does not match")
    launcher_out = launcher_text.encode("utf-8")
    site_out = site.encode("utf-8")
    compile(launcher_out, "launch.py", "exec")
    compile(site_out, _SITE, "exec")
    selector["launcher_sha256"] = _digest(launcher_out)
    output = {
        "launch.py": launcher_out,
        _SITE: site_out,
        _SELECT: json.dumps(selector, sort_keys=True, separators=(",", ":")).encode("utf-8"),
    }
    manifest = {
        "schema": "uif.foo-author-outer-overlay/1",
        "author_site_sha256": author_site_sha256,
        "author_bridge_sha256": author_bridge_sha256,
        "preimages": {"launch.py": _digest(launcher), _SITE: _digest(assess_site), _SELECT: _digest(selection)},
        "postimages": {name: _digest(body) for name, body in output.items()},
    }
    output["manifest.json"] = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return output


def _selected_assessment_site(launcher):
    """Resolve the single mixed-assessment load, not its unselected baseline."""
    pins = []
    for node in ast.walk(ast.parse(launcher)):
        if not (isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == "_mixed_site"
                        for target in node.targets)):
            continue
        load = node.value
        if (len(node.targets) != 1 or not isinstance(load, ast.Call)
                or not isinstance(load.func, ast.Name) or load.func.id != "_module_bytes"
                or load.keywords or len(load.args) != 2
                or not all(isinstance(arg, ast.Constant) and type(arg.value) is str
                           for arg in load.args)):
            raise ValueError("Expected one literal mixed Assess module selection")
        pins.append(tuple(arg.value for arg in load.args))
    if len(pins) != 1:
        raise ValueError("Expected one literal mixed Assess module selection")
    site_name, pin = pins[0]
    if not re.fullmatch(r"ordinary_assessment_site[.][a-z0-9_-]+[.]py", site_name):
        raise ValueError("Unexpected mixed Assess site basename")
    return site_name, pin


def arm_existing(launcher, assess_site, selection, *, author_site_sha256, author_bridge_sha256):
    """Pin one real owner against the already deployed, unarmed overlay."""
    for pin in (author_site_sha256, author_bridge_sha256):
        if type(pin) is not str or re.fullmatch(r"[0-9a-f]{64}", pin) is None:
            raise ValueError("Both enrolled Author pins are required")
    selector = json.loads(selection)
    if (type(selector) is not dict or selector.get("schema") != "uif.stokowski-commissioned-normal/1"
            or selector.get("unit") != "stokowski-foo.service" or selector.get("mode") != "normal"
            or selector.get("launcher_sha256") != _digest(launcher)):
        raise ValueError("Selected Foo launcher differs from its original receipt")
    text = launcher.decode("utf-8")
    site_name, site_pin = _selected_assessment_site(text)
    if (site_pin != _digest(assess_site)
            or b"author_runtime.install_roster" not in assess_site):
        raise ValueError("The live Assess overlay does not match its exact pin")
    text = _replace(text, "_author_site_pin = None\n",
                    f"_author_site_pin = {author_site_sha256!r}\n")
    text = _replace(text, "_CHash.sha256(_CRaw(_bridge_path, 131072)).hexdigest() != None:",
                    f"_CHash.sha256(_CRaw(_bridge_path, 131072)).hexdigest() != {author_bridge_sha256!r}:")
    compile(text, "launch.py", "exec")
    launcher_out = text.encode("utf-8")
    selector["launcher_sha256"] = _digest(launcher_out)
    output = {"launch.py": launcher_out, site_name: assess_site,
              _SELECT: json.dumps(selector, sort_keys=True, separators=(",", ":")).encode("utf-8")}
    manifest = {
        "schema": "uif.foo-author-outer-overlay/1",
        "author_site_sha256": author_site_sha256, "author_bridge_sha256": author_bridge_sha256,
        "preimages": {"launch.py": _digest(launcher), site_name: site_pin, _SELECT: _digest(selection)},
        "postimages": {name: _digest(body) for name, body in output.items()},
    }
    output["manifest.json"] = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return output


def main():
    parser = ArgumentParser(description=__doc__)
    for key in ("launcher", "assess-site", "selection"):
        parser.add_argument("--" + key, required=True, type=Path)
        parser.add_argument("--" + key + "-sha256", required=True)
    parser.add_argument("--author-site-sha256")
    parser.add_argument("--author-bridge-sha256")
    parser.add_argument("--authority-transport-pins", nargs=2, metavar=("CURRENT", "REPLACEMENT"))
    parser.add_argument("--arm-existing", action="store_true")
    # Parse here, after defining both initial-install and activation options.
    args = parser.parse_args()
    preimages = (_pinned(args.launcher, args.launcher_sha256),
                 _pinned(args.assess_site, args.assess_site_sha256),
                 _pinned(args.selection, args.selection_sha256))
    pins = dict(author_site_sha256=args.author_site_sha256, author_bridge_sha256=args.author_bridge_sha256)
    if args.arm_existing:
        if args.authority_transport_pins is not None:
            parser.error("transport replacement is a separate transaction from arming Author")
        output = arm_existing(*preimages, **pins)
    else:
        output = render(*preimages, **pins, authority_transport_pins=args.authority_transport_pins)
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        for name, body in sorted(output.items()):
            member = ZipInfo(name)
            member.create_system = 3
            member.external_attr = 0o100444 << 16
            archive.writestr(member, body)
    sys.stdout.buffer.write(data.getvalue())


if __name__ == "__main__":
    main()
