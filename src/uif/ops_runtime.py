"""Optional listener inside the installed service. Never owns delivery resources."""

from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import site
import sys
import time
from threading import Event, Thread

from .engine import private, require


def options(path, revision):
    private(path.parent)
    private(path)
    require(
        path.is_file() and path.stat().st_nlink == 1 and 0 < path.stat().st_size <= 4096
    )
    config = json.loads(path.read_bytes())
    require(config.keys() == {"release", "manifest", "port", "origins", "read_only"})
    require(config["read_only"] is True and config["release"] == revision)
    require(re.fullmatch("[0-9a-f]{64}", config["manifest"]))
    port = config["port"]
    require(type(port) is int and 1024 <= port <= 65535)
    origins = config["origins"]
    require(isinstance(origins, list) and 1 <= len(origins) <= 4)
    for origin in origins:
        require(
            origin in (f"http://localhost:{port}", f"http://127.0.0.1:{port}")
            or re.fullmatch(r"https://[a-z0-9-]+\.[a-z0-9-]+\.ts\.net", origin)
        )
    return config


def remote_options(path, revision, local_port):
    private(path.parent)
    private(path)
    require(
        path.is_file() and path.stat().st_nlink == 1 and 0 < path.stat().st_size <= 4096
    )
    config = json.loads(path.read_bytes())
    require(
        config.keys() - {"draft_tools", "request_tools", "operator_tools", "qualification"}
        == {"release", "port", "issuer", "audience", "origin", "email"}
    )
    require(config.pop("release") == revision)
    port = config.pop("port")
    require(type(port) is int and 1024 <= port <= 65535 and port != local_port)
    return port, config


def _qualification(core, path, local_port, port, granted, stop, target):
    """Narrow an existing signed grant to an owner-named, inert regression."""
    from .ops_requests import TOOLS, identifier
    from .route_change import _closed

    names = granted.get("request_tools")
    require(type(names) is list and set(names) == TOOLS.keys() and len(names) == len(TOOLS))
    # The coordinator binds the loaded artifact and manager-verified invocation.
    require(type(target) is dict and target.keys() == {
        "repository", "branch", "revision", "artifact", "deployment"
    })
    require(target["repository"] == core.project["repository"]
            and target["revision"] == core.revision)

    def authorize(action, nonce):
        # The owner fills the permit only after witnessing this invocation.
        # Re-read it inside the inbox transaction, including after lock waits.
        current_port, current = remote_options(path, core.revision, local_port)
        permit = current.pop("qualification", None)
        require(current_port == port and current == granted and type(permit) is dict)
        require(permit.keys() == {"deployment", "expires", "requests"})
        ids = permit["requests"]
        require(type(ids) is dict and ids.keys() == TOOLS.keys())
        require(len({identifier(value) for value in ids.values()}) == len(ids))
        require(ids.get("request_" + action) == nonce)
        require(target == core.sources._config()["acceptance"]["target"]
                and target["deployment"] == permit["deployment"]
                and core.sources._target(target) == target)
        _closed(path.parent / "operations-window.json")
        require(not stop.is_set() and datetime.fromisoformat(permit["expires"]) > datetime.now(UTC))

    return target["deployment"], authorize


def _remote(core, path, local_port, stop, monitor_only=False, *, target=None):
    try:
        from .ops_remote import create_remote
        from .ops_http import serve

        port, options = remote_options(path, core.revision, local_port)
        restricted = {}
        if "qualification" in options:
            require(monitor_only and type(options.pop("qualification")) is dict)
            restricted["qualification"] = _qualification(
                core, path, local_port, port, options.copy(), stop, target
            )
        if monitor_only:
            if not restricted:
                options.pop("request_tools", None)
            options.pop("draft_tools", None)
            if "operator_tools" in options:
                tools = options["operator_tools"]
                require(type(tools) is list and tools.count("ask") <= 1)
                options["operator_tools"] = [tool for tool in tools if tool != "ask"]
        pin = path.with_name("mcp-connector.json")
        try:
            pin.lstat()
        except FileNotFoundError:
            # Once installed, loss of the pin must not select the legacy route.
            require(not restricted)
            require(not os.path.lexists(Path.home() / ".local/lib/uif-mcp"))
            app = create_remote(core, options)
        else:
            from .ops_connector import create

            if not monitor_only and target is not None and not core.standby:
                from .ops_retained import retained_scope

                restricted["retained"] = retained_scope(
                    core, path, port, options, stop, target
                )
            if "retained" in restricted and getattr(core.sources, "continuity", None):
                core.sources.listener = port
            app = create(core, options, path.parent, **restricted)
        if not stop.is_set():
            try:
                serve(app, port, stop)
            finally:
                if getattr(core.sources, "continuity", None):
                    core.sources.signed_status = None
                    core.sources.listener = None
    except (Exception, SystemExit) as exc:
        _failure("remote_mcp", exc)


def _failure(stage, exc):
    # No payloads, URLs, paths, exception messages or secrets.
    print(
        json.dumps(
            dict(
                at=datetime.now(UTC).isoformat(),
                stage=stage,
                outcome=type(exc).__name__,
            )
        ),
        flush=True,
    )


def observe(core, stop):
    from .ops_metrics import SAMPLE_SECONDS, MetricsSampler

    failures = 0
    incidents_started = False
    incidents_failed = False
    project = core.project.get("id")
    next_sample = 0
    metrics = MetricsSampler()
    while not stop.is_set():
        state = "unavailable"
        if not incidents_started:
            try:
                core.history.start_incidents(project)
                incidents_started = True
            except Exception as exc:
                if not incidents_failed:
                    _failure("incident_startup", exc)
                incidents_failed = True
        try:
            state = core.history.sync(core.journal)
            core.history_error = state if state != "observed" else None
            failures = 0
        except Exception as exc:
            failures = min(7, failures + 1)
            core.history_error = "unavailable"
            if failures in (1, 4, 6):
                _failure("history", exc)
        if (
            incidents_started
            and state in {"observed", "catching_up"}
            and not stop.is_set()
        ):
            try:
                core.history.observe_incidents(project)
                incidents_failed = False
            except Exception as exc:
                if not incidents_failed:
                    _failure("incident_observation", exc)
                incidents_failed = True
        if not failures and not stop.is_set() and time.monotonic() >= next_sample:
            # Sample existing local projections only. Never trigger a provider or workflow.
            next_sample = time.monotonic() + SAMPLE_SECONDS
            try:
                core.history.sample_health(core.health(), project=project)
            except Exception as exc:
                _failure("health_observation", exc)
            if not stop.is_set():
                try:
                    core.history.sample_metrics(metrics.sample(core))
                except Exception as exc:  # noqa: BLE001 - Metrics cannot stop the observer.
                    metrics.reset()
                    _failure("telemetry_observation", exc)
        stop.wait(0.5 * 2**failures)


def run(
    directory,
    journal,
    project,
    revision,
    assets,
    port,
    origins,
    stop,
    *,
    grants=None,
    remote_path=None,
    standby=False,
    assistant_root=None,
    monitor_only=False,
    enrollments=(),
    target=None,
):
    from .ops_core import Core
    from .ops_history import History
    from .ops_sources import Sources

    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    private(directory)
    core = Core(
        journal,
        revision,
        project,
        History(directory / "history"),
        None,
        grants if grants is not None else Sources(),
        None,
        standby=standby,
        enrollments=enrollments,
    )
    if getattr(grants, "loaded_local", None) and not monitor_only and target is not None and not standby:
        from .ops_applicability import bind

        bind(core, target, stop)
    if monitor_only:
        from .ops_auth import ADMIN_OPERATIONS

        disabled = (ADMIN_OPERATIONS - {"get_configuration_summary"}) | {"ask"}
        core.specs = {
            name: spec for name, spec in core.specs.items() if name not in disabled
        }
    core.history_error = "starting"
    watcher = Thread(
        target=observe, args=(core, stop), name="operations-history", daemon=True
    )
    watcher.start()
    remote = None
    try:
        if assets is not None and not stop.is_set():
            try:
                from .ops_auth import Auth
                from .ops_chat import Chat
                from .ops_controls import Controls
                from .ops_http import create_app, serve

                if not monitor_only:
                    core.controls = Controls(directory / "receipts")
                    core.chat = Chat()
                if not monitor_only and not standby and assistant_root is not None:
                    from .ops_inference import configure

                    configure(core, assistant_root, stop)
                app = create_app(core, Auth(directory / "auth"), assets, origins)
                if remote_path is not None and remote_path.exists():
                    remote = Thread(
                        target=_remote,
                        args=(core, remote_path, port, stop, monitor_only),
                        kwargs={"target": target},
                        name="operations-remote",
                        daemon=True,
                    )
                    remote.start()
                serve(app, port, stop)
            except (Exception, SystemExit) as exc:
                _failure("operations_http", exc)
        # The coordinator owns shutdown. HTTP failures do not close the observer.
        stop.wait()
    finally:
        stop.set()
        watcher.join(1)
        if remote and remote.is_alive():
            remote.join(7)
            if remote.is_alive():
                _failure("remote_shutdown", TimeoutError())


def _launch(config_path, root, revision, project, stop, standby, monitor_only=False, *,
            enrollments=(), target=None):
    try:
        from .ops_bundle import verify

        config = options(config_path, revision)
        require(sys.dont_write_bytecode)
        if stop.is_set():
            return
        bundle = Path.home() / ".local/lib/uif-operations" / revision
        try:
            dependencies, assets = verify(bundle, revision, config["manifest"])
        except (OSError, ValueError, RuntimeError) as exc:
            _failure("operations_bundle", exc)
            return run(
                root.parent / "uif-operations",
                root / "state.db",
                project,
                revision,
                None,
                config["port"],
                config["origins"],
                stop,
                standby=standby,
                monitor_only=monitor_only,
                enrollments=enrollments,
            )
        # The zip application and standard library retain priority. Never process .pth files.
        site_paths = set(site.getsitepackages())
        index = next(
            (i for i, path in enumerate(sys.path) if path in site_paths), len(sys.path)
        )
        if "_cffi_backend" in sys.modules:
            # The App client has already imported distribution cryptography.
            import cffi

            cffi.FFI()
        sys.path.insert(index, str(dependencies))
        from .ops_adapters import ReadGrants

        grants = None if standby else ReadGrants(config_path.parent, revision, project)
        if grants is not None:
            grants.loaded_local = config
        run(
            root.parent / "uif-operations",
            root / "state.db",
            project,
            revision,
            assets,
            config["port"],
            config["origins"],
            stop,
            grants=grants,
            standby=standby,
            remote_path=config_path.parent / "operations-remote.json",
            assistant_root=None if standby else config_path.parent,
            monitor_only=monitor_only,
            enrollments=enrollments,
            target=target,
        )
    except (Exception, SystemExit) as exc:
        _failure("operations", exc)


class Listener:
    def __init__(self):
        self.stop = Event()
        self.thread = None

    def start(self, config_path, root, revision, binding, repository, *, standby=False,
              monitor_only=False, enrollments=(), target=None):
        try:
            if not config_path.exists() or self.thread is not None:
                return
            project = dict(
                id=binding["project_id"],
                name=binding["project_name"],
                enrolled=True,
                state="enrolled",
                repository=repository,
            )
            self.thread = Thread(
                target=_launch,
                args=(config_path, root, revision, project, self.stop, standby, monitor_only),
                kwargs={"enrollments": enrollments, "target": target},
                daemon=True,
                name="operations-http",
            )
            self.thread.start()
        except Exception as exc:
            _failure("operations", exc)

    def close(self):
        self.stop.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(14)
            if self.thread.is_alive():
                _failure("listener_shutdown", TimeoutError())
