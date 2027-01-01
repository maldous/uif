"""Versioned in-process port for the independently released Morgan listener."""

import hashlib
import importlib.abc
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
from types import SimpleNamespace

from .engine import private, require


def _read(path, maximum):
    private(path.parent)
    require(path.parent == path.parent.resolve(strict=True))
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
    ) as f:
        info = os.fstat(f.fileno())
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.getuid()
            and not info.st_mode & 0o7077
            and info.st_nlink == 1
            and 0 < info.st_size <= maximum
        )
        data = f.read(maximum + 1)
        require(len(data) == info.st_size)
        return data


def dependency_digest(files):
    """The Operations bundle verifier checks these exact files at startup."""
    deps = {n: v for n, v in files.items() if n.startswith("site-packages/")}
    require(bool(deps))
    return hashlib.sha256(
        json.dumps(deps, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def verify_pin(pin, root, dependencies):
    record = json.loads(_read(pin, 1024))
    require(set(record) == {"api", "revision", "sha256", "dependencies"})
    require(type(record["api"]) is int and record["api"] == 1)
    require(re.fullmatch("[a-f0-9]{40}", record["revision"]))
    require(re.fullmatch("[a-f0-9]{64}", record["sha256"]))
    require(record["dependencies"] == dependencies)
    private(root)
    path = root / record["sha256"] / "connector.py"
    code = _read(path, 256 * 1024)
    require(hashlib.sha256(code).hexdigest() == record["sha256"])
    return record, path, code


class _VerifiedSource(importlib.abc.SourceLoader):
    """Compile the verified buffer without rereading source or consulting pyc."""

    def __init__(self, path, code):
        self.path, self.code = str(path), code

    def get_filename(self, fullname):
        return self.path

    def get_data(self, path):
        require(path == self.path)
        return self.code


def load(pin, root, dependencies):
    record, path, code = verify_pin(pin, root, dependencies)
    loader = _VerifiedSource(path, code)
    spec = importlib.util.spec_from_loader("uif_mcp_" + record["sha256"], loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    require(module.API_VERSION == record["api"])
    return record, module


def backend(core, config, *, qualification=None, retained=None):
    """Bind only the existing machine scope. The host retains private state."""
    from .ops_auth import permitted
    from .ops_drafts import Drafts
    from .ops_remote import _configuration, _PROJECTIONS, _OPERATOR
    from .ops_requests import Requests

    extra = config.get("operator_tools", [])
    require(type(extra) is list and set(extra) <= _OPERATOR.keys())
    names = set(_PROJECTIONS).union(extra)
    identity = _configuration(
        {k: config[k] for k in ("issuer", "audience", "origin", "email")}
    )
    actor = dict(
        actor="morgan",
        remote=True,
        human=False,
        role="operator",
        scopes=sorted(names),
        **({"local_guide": True} if "ask" in names else {}),
    )

    def read(name, values):
        if name not in names or not permitted(actor, name):
            raise PermissionError()
        if retained is not None and name == "search_logs":
            from .ops_core import validate
            from .ops_history import _RETAINED_STAGES

            args = validate(core.specs[name], values)
            if args.get("stage") in _RETAINED_STAGES:
                if args.keys() - {"stage", "after", "limit"}:
                    raise ValueError("Invalid retained filter")
                page = core.history.search_retained_stage(authorized_scope=retained, **args)
                if page["state"] != "observed":
                    raise ValueError("invalid history filter")
                # Reuse authorized gap sequence numbers and the existing v1 fields.
                return dict(next_after=page["next_after"], items=[
                    dict(seq=item["marker"], stage=item["stage"]) for item in page["items"]
                ])
        return core.call(actor.copy(), name, values)

    def requests(origin, selected):
        require(origin == identity and selected == config.get("request_tools"))
        inbox = Requests(core, identity, selected, qualification=qualification)
        return SimpleNamespace(names=inbox.names, tools=inbox.tools, call=inbox.call)

    def drafts(selected):
        require(selected == config.get("draft_tools"))
        docs = Drafts(selected, core.project, core.revision)
        return SimpleNamespace(names=docs.names, tools=docs.tools, compose=docs.compose)

    return SimpleNamespace(
        api_version=1,
        project=dict(core.project) if extra else {},
        specs={n: core.specs[n] for n in names},
        read=read,
        requests=requests,
        drafts=drafts,
    )


def create(core, config, directory, *, qualification=None, retained=None):
    from .ops_bundle import parse_manifest, MAX_MANIFEST
    from .ops_runtime import options

    home = Path.home()
    bundle = home / ".local/lib/uif-operations" / core.revision
    digest = options(directory / "operations.json", core.revision)["manifest"]
    files = parse_manifest(
        _read(bundle / "manifest.json", MAX_MANIFEST), core.revision, digest
    )
    record, module = load(
        directory / "mcp-connector.json",
        home / ".local/lib/uif-mcp",
        dependency_digest(files),
    )
    scope = (lambda: retained(record)) if retained is not None else None
    host = backend(core, config, qualification=qualification, retained=scope)
    # Only the pinned Access connector can supply this process-local observation.
    # Do not credit a local caller, a prior invocation or a failed status read.
    if retained is not None and getattr(core.sources, "listener", None) is not None:
        from .ops_applicability import observe_listener

        observe_listener(core.sources, host, config, record)
    app = module.create_remote(host, config)
    print(json.dumps(dict(stage="mcp_connector_loaded", **record)), flush=True)
    return app
