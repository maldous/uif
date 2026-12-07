"""Render a read-only Native probe for the independently pinned runtime package."""
from pathlib import PurePosixPath
import re

MODULES = ("ordinary_owner_transport", "ordinary_completion_recovery_transport",
           "ordinary_pool_review_transport", "observe_foo_retained_native")
STAGE = re.compile(r"/opt/uif-stokowski/uif1313-normal-[a-z0-9][a-z0-9.-]{1,65}")


def render_probe(sources, stage):
    if type(sources) is not dict or set(sources) != set(MODULES) or not (
            type(stage) is str and STAGE.fullmatch(stage)):
        raise ValueError("retained probe must use an exact stage and reviewed modules")
    files = []
    for module in MODULES:
        src = sources[module]
        if type(src) is not bytes or not 0 < len(src) <= 64_000:
            raise ValueError("invalid retained probe module")
        compile(src, module + ".py", "exec", dont_inherit=True)
        files.append((module, src))
    path = str(PurePosixPath(stage) / "venv/lib/python3.12/site-packages")
    rendered = (f"RUNTIME = {path!r}\nMODULES = {tuple(files)!r}\n" + _SOURCE).encode()
    compile(rendered, "native-read-probe.py", "exec", dont_inherit=True)
    return rendered


_SOURCE = '''
import sys
if not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode):
    raise PermissionError("expected isolated read probe")
import os, json
from types import ModuleType
if os.getuid() != 879 or os.geteuid() != 879 or len(sys.argv) != 4:
    raise PermissionError("expected enrolled guard read-only probe")
sys.path.insert(0, RUNTIME)
for leaf, raw in MODULES:
    name = "uif.stokowski_cloudflare." + leaf
    m = ModuleType(name)
    m.__package__ = "uif.stokowski_cloudflare"
    sys.modules[name] = m
    exec(compile(raw, leaf + ".py", "exec", dont_inherit=True), m.__dict__)
from uif.stokowski_cloudflare.observe_foo_retained_native import observe_retained_native, LIMIT
answer = observe_retained_native(sys.stdin.buffer.read(LIMIT + 1), native_pid=int(sys.argv[1]),
                                 request_sha256=sys.argv[2], release_sha256=sys.argv[3])
print(json.dumps(answer, sort_keys=True, separators=(",", ":")))
'''
