"""Entrypoint for the installed zip application. No implicit activation."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import resource
import signal
import socket
import sqlite3
import subprocess
import sys
from threading import Event
import time
from uuid import UUID

from .build import Build, resources
from .capacity import SLOTS
from .parallel import DeliveryPool
from .observability import configured
from .rollout import Rollout
from .engine import (
    Engine, Hold, Journal, MonitoredWindow, continues_window, require, require_writer,
    separate_writer, stamp, private, moment,
)
from .publisher import GitHubPublisher, PublisherPolicy, TrustedCheck
from .tracker import LinearClient
from .worker import OpenRouter, ProviderPool


HOME = Path.home()
ROOT = HOME / ".local/state/uif"
CONFIG = HOME / ".config/uif"
STATES = dict(
    triage="Triage",
    backlog="Backlog",
    todo="Todo",
    started="In Progress",
    review="In Review",
    done="Done",
    canceled="Canceled",
    duplicate="Duplicate",
)


def read(path):
    private(path)
    require(
        path.is_file() and path.stat().st_nlink == 1 and 0 < path.stat().st_size < 65536
    )
    return path.read_text().strip()


def credential(name):
    if "CREDENTIALS_DIRECTORY" in os.environ:
        return read(Path(os.environ["CREDENTIALS_DIRECTORY"]) / name)
    if name == "openrouter":
        return read(HOME / ".local/state/uif-openrouter/openrouter.key")
    return read(CONFIG / name)


def billing_hold_active(root):
    marker = root / "openrouter-billing-hold"
    try:
        marker.lstat()
    except FileNotFoundError:
        return False
    private(root)
    private(marker)
    require(marker.is_file() and marker.stat().st_nlink == 1)
    return True


def hold_billing(root):
    # A dedicated stop in the existing state directory works before activation
    # and across the coordinator and one-shot preflight processes.
    root.mkdir(mode=0o700, exist_ok=True)
    private(root)
    marker = root / "openrouter-billing-hold"
    try:
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        require(billing_hold_active(root))
        return
    with os.fdopen(fd, "w") as receipt:
        receipt.write(stamp() + "\n")
        receipt.flush()
        os.fsync(receipt.fileno())
    for directory in (root, root.parent):
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def openrouter(record, *, deferred):
    return OpenRouter(
        credential("openrouter"), record, deferred=deferred,
        on_billing_hold=lambda: hold_billing(ROOT),
        billing_hold_active=lambda: billing_hold_active(ROOT),
    )


def status(root):
    path = root / "state.db"
    private(root)
    private(path)
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        activation = db.execute(
            "select generation,cutoff,cursor,last_sync,scans from activation"
        ).fetchone()
        active = [
            json.loads(row[0])
            for row in db.execute(
                "select body from operations where state not in ('done','excluded','canceled')"
            )
        ]
        latest = [
            json.loads(row[0])
            for row in db.execute("select data from events order by seq desc limit 100")
        ]
        return dict(
            activation=activation,
            billing_hold=billing_hold_active(root),
            active=[
                {key: op.get(key) for key in ("op", "id", "stage", "error", "retry_at")}
                for op in active
            ],
            provider=next((e for e in latest if e.get("model")), None),
            errors=[e for e in latest if "action" in e][:5],
            last_event=latest[0] if latest else None,
        )
    finally:
        db.close()


def release():
    from .revision import SOURCE

    app = Path(sys.argv[0]).resolve(strict=True)
    meta = json.loads((app.parent / "release.json").read_text())
    require(all(meta[k] == v for k, v in SOURCE.items()))
    for name in ("uif.pyz", "uif.service"):
        require(sha256((app.parent / name).read_bytes()).hexdigest() == meta[name])
    require(app.parent.name == meta["commit"] and app.name == "uif.pyz")
    return meta


def exclusive():
    result = subprocess.check_output(
        [
            "/usr/bin/systemctl",
            "--user",
            "list-units",
            "--no-legend",
            "--plain",
            "--state=active,activating,deactivating,reloading",
            "uif*",
            "itervox*",
        ],
        text=True,
        timeout=15,
    )
    require(
        all(
            line.split()[0] == "uif.service"
            for line in result.splitlines()
            if line.strip()
        )
    )


def configuration():
    private(CONFIG)
    settings = json.loads(read(CONFIG / "delivery.json"))
    require(settings["hosted_public_scope"] is True)
    for name in ("hold_labels", "deferred"):
        items = settings[name]
        require(isinstance(items, list) and all(
            isinstance(item, str) and bool(item.strip()) for item in items
        ))
    for flag in ("debug", "exclusive_custody", "service_release", "intake_enabled", "startup_fence"):
        require(type(settings.get(flag, False)) is bool)
    policy = settings["publisher"].copy()
    policy["checks"] = tuple(TrustedCheck(**v) for v in policy["checks"])
    from .publisher import RulesetWitness

    policy["ruleset_witnesses"] = tuple(
        RulesetWitness(**v) for v in policy.get("ruleset_witnesses", ())
    )
    policy = PublisherPolicy(**policy)
    require(policy.base_branch == "develop")
    require(
        any(
            c.context == "engineering-qualification" and c.workflow_id
            for c in policy.checks
        )
    )
    require(
        any(
            c.context == "GitGuardian Security Checks" and not c.workflow_id
            for c in policy.checks
        )
    )
    return settings, policy


def monitored_window(config, source, policy, generation, invocation, *, started, now):
    """A private owner release must match this invocation and a current witness."""
    require(len(invocation) == 32 and all(c in "0123456789abcdef" for c in invocation))
    approval = json.loads(read(config / "operations-window.json"))
    expected = dict(
        repository=policy.repository, branch=policy.base_branch,
        revision=source["commit"], artifact=source["uif.pyz"],
        deployment="foo-" + sha256(invocation.encode()).hexdigest(),
    )
    require(approval["generation"] == generation and approval["target"] == expected)
    witness = json.loads(read(config / "operations-destination.json"))
    require(witness["target"] == expected)
    observed = moment(witness["observed_at"])
    require(started <= observed and 0 <= (now - observed).total_seconds() <= 60)
    start, end = moment(approval["opens_at"]), moment(approval["expires_at"])
    require(started <= start <= now < end)
    attestation = approval["readback"]
    require(attestation["target"] == expected)
    first = moment(attestation["first_witness_at"])
    second = moment(attestation["second_witness_at"])
    health = moment(attestation["health_at"])
    signed_in = moment(attestation["signed_in_at"])
    require(started <= first < second <= health <= start
            and second <= signed_in <= start and second <= observed
            and (start - second).total_seconds() <= 60
            and (start - health).total_seconds() <= 65)
    ids = approval["issues"]
    if "continuations" in approval:
        records = approval["continuations"]
        require(ids == [] and isinstance(records, list) and 1 <= len(records) <= 3)
        for record in records:
            require(isinstance(record, dict) and set(record) == {"issue", "operation"}
                    and all(isinstance(uid, str) and str(UUID(uid)) == uid
                            for uid in record.values()))
        pairs = frozenset((r["issue"], r["operation"]) for r in records)
        require(len({i for i, _ in pairs}) == len({o for _, o in pairs}) == len(records))
        return MonitoredWindow(start, end, frozenset(), pairs, first)
    require(isinstance(ids, list) and 1 <= len(ids) <= 3
            and all(isinstance(uid, str) and str(UUID(uid)) == uid for uid in ids)
            and len(ids) == len(set(ids)))
    return MonitoredWindow(start, end, frozenset(ids), first_witness=first)


def select_window(previous, current, pool):
    if not continues_window(previous, current):
        # A separately witnessed interval can replace an expired one on
        # this invocation. Captured workers still reject the replacement.
        require(current.first_witness is not None and previous.end <= current.first_witness)
        pool.revoke()
    return current


def service_invocation():
    output = subprocess.check_output(
        ["/usr/bin/systemctl", "--user", "show", "uif.service", "-p", "MainPID,InvocationID"],
        text=True, timeout=3,
    )
    props = dict(row.split("=", 1) for row in output.splitlines())
    require(props["MainPID"] == str(os.getpid()))
    invocation = props["InvocationID"]
    require(len(invocation) == 32 and all(c in "0123456789abcdef" for c in invocation)
            and invocation != "0" * 32 and os.environ.get("INVOCATION_ID", invocation) == invocation)
    return invocation


def notify(message=b"READY=1\nSTATUS=Initial authenticated intake complete"):
    address = os.environ["NOTIFY_SOCKET"]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.connect("\0" + address[1:] if address.startswith("@") else address)
        sock.sendall(message)


def enrollment(settings):
    binding = json.loads(read(CONFIG / "binding.json"))
    require(all(binding[k] == v for k, v in settings["selectors"].items()))
    settings["binding"] = binding
    return binding


def linear_tracker(value, binding):
    """A staged app marker selects one verified grant. Never fall back on errors."""
    if not value.startswith("{"):
        return LinearClient(value)
    from .linear_grant import AppGrant

    return LinearClient(AppGrant(ROOT, json.loads(value), binding), oauth=True)


def serve_standby(settings, policy, source):
    """Keep the owner lock and observer endpoints with delivery disconnected."""
    from .ops_runtime import Listener

    require(settings["exclusive_custody"] is True)
    exclusive()
    binding = enrollment(settings)
    journal = Journal(ROOT, settings)
    listener = Listener()
    stop = Event()

    def shutdown(*_):
        stop.set()

    try:
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, shutdown)
        journal.event(
            {}, stage="startup", outcome="standby", source=source, pid=os.getpid(),
            invocation=service_invocation(),
        )
        listener.start(
            CONFIG / "operations.json", ROOT, source["commit"], binding,
            policy.repository, standby=True,
        )
        notify(b"READY=1\nSTATUS=Standby, Linear intake and delivery disabled")
        stop.wait()
    finally:
        listener.close()
        journal.close()


def reconfigure(settings):
    require(settings["exclusive_custody"] is True)
    exclusive()
    binding = enrollment(settings)
    previous = json.loads(read(CONFIG / "delivery.previous.json"))
    previous["binding"] = binding
    journal = Journal(ROOT, previous)
    try:
        journal.reconfigure(previous, settings)
        return dict(generation=journal.generation, configuration=journal.key)
    finally:
        journal.close()


def run(command):
    os.umask(0o077)
    require(sys.version_info[:2] == (3, 12) and os.getuid() != 0)
    source = release()
    if command == "version":
        return source
    if command == "status":
        return status(ROOT)
    if command == "probe":
        openrouter(
            lambda e: print(json.dumps(e)),
            deferred=json.loads(read(CONFIG / "delivery.json"))["deferred"],
        ).probe()
        return dict(provider="verified public tool response")
    settings, policy = configuration()
    intake_enabled = settings.get("intake_enabled", False)
    if command == "reconfigure" and not intake_enabled:
        return reconfigure(settings)
    if not intake_enabled:
        if command == "serve":
            return serve_standby(settings, policy, source)
        if command == "check":
            require(settings["exclusive_custody"] is True)
            exclusive()
            enrollment(settings)
            journal = Journal(ROOT, settings)
            try:
                return dict(mode="standby", generation=journal.generation, source=source)
            finally:
                journal.close()
        # Enrollment and activation can reach the tracker. Require explicit
        # authorization even when called independently of the service.
        require(command == "github")
    if command in ("github", "check", "activate", "serve", "reconfigure"):
        from .github_app import GitHubApp

        app = GitHubApp(
            json.loads(read(CONFIG / "github-app.json")),
            credential("github").encode(),
            policy,
        )
        publisher = GitHubPublisher(
            policy, gh="/usr/bin/gh", git="/usr/bin/git", token=app
        )
        if command == "github":
            publisher._repository(write=True)
            return dict(
                repository=policy.repository,
                tip=publisher.base_tip(policy.repository, policy.base_branch),
            )
    linear = credential("linear")
    if command == "enroll":
        require(not linear.startswith("{"))
        tracker = LinearClient(linear)
        binding = tracker.enroll(state_names=STATES, **settings["selectors"])
        with (CONFIG / "binding.json").open("x") as out:
            json.dump(binding, out)
            out.flush()
            os.fsync(out.fileno())
        return dict(enrolled=True)
    binding = enrollment(settings)
    tracker = linear_tracker(linear, binding)

    if command in ("check", "activate") or not settings.get("startup_fence"):
        require_writer(binding)

    def provider(record):
        return ProviderPool(
            [openrouter(record, deferred=settings["deferred"])],
            record,
        )

    if command == "reconfigure":
        tracker.validate(binding)
        publisher._repository(write=True)
        publisher._rules()
        return reconfigure(settings)
    if command in ("check", "activate"):
        tracker.validate(binding)
        publisher._repository(write=True)
        publisher._rules()
        tip = publisher.base_tip(policy.repository, policy.base_branch)
        require(tip == source["commit"])
        provider(lambda e: print(json.dumps(e))).probe()
        if command == "check":
            return dict(verified_reads=True, source=source)
    require(settings["exclusive_custody"] is True)
    exclusive()
    if command == "activate":
        resources(ROOT.parent)
        snapshot = tracker.snapshot(binding)
        journal = Journal(ROOT, settings, bootstrap=True)
        try:
            journal.activate(snapshot)
            journal.event({}, stage="activation", outcome="baseline", source=source)
            return dict(
                generation=journal.generation, excluded=len(snapshot["existing_ids"])
            )
        finally:
            journal.close()
    from .ops_adapters import ReadGrants
    from .ops_runtime import Listener, _failure
    from .portfolio import ScanObserver

    listener = Listener()
    stop = Event()
    journal = Journal(ROOT, settings)
    portfolio_reads = ReadGrants(CONFIG, source["commit"], {"repository": policy.repository})
    portfolio = ScanObserver(
        journal, lambda: portfolio_reads.portfolio_inventory(binding["workspace_id"]),
        lambda error: _failure("portfolio_scan", error),
    )
    credentials = os.environ.get("CREDENTIALS_DIRECTORY")
    if credentials:
        journal.reporter = configured(read, Path(credentials), source["commit"])
    executor = ThreadPoolExecutor(max_workers=SLOTS, thread_name_prefix="build")
    build = Build(journal, publisher, provider)
    engine = Engine(
        journal,
        settings,
        tracker,
        publisher,
        build,
        Rollout(journal, source, publisher, settings.get("service_release")),
        executor=executor,
        cleared_review=build.cleared_review,
    )

    engine.stopping = tracker.stopping = publisher.stopping = stop
    pool = DeliveryPool(engine)

    def shutdown(*_):
        stop.set()
        pool.revoke()

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, shutdown)
    try:
        fenced = settings.get("startup_fence", False)
        started = datetime.now(UTC)
        engine.invocation = service_invocation()
        journal.event(
            {}, stage="startup", outcome="running", source=source, pid=os.getpid(),
            invocation=engine.invocation,
            **({"admission": "fenced"} if fenced else {}),
        )
        ready = False
        failures = 0
        if fenced:
            # A closed invocation can expose scoped reads while the tracker or
            # publisher is unavailable. Only successful checks signal readiness.
            listener.start(
                CONFIG / "operations.json", ROOT, source["commit"], binding,
                policy.repository, monitor_only=True,
            )

        def scanned():
            nonlocal ready
            if not ready:
                notify()
                ready = True
                listener.start(
                    CONFIG / "operations.json", ROOT, source["commit"], binding,
                    policy.repository,
                )
            if not stop.is_set():
                portfolio.scanned()

        while not stop.is_set():
            start = time.monotonic()
            cycle = "fenced_preflight" if fenced else "poll"
            try:
                if not ready:
                    notify(
                        b"EXTEND_TIMEOUT_USEC=900000000\nSTATUS=Verifying enrollment"
                    )
                exclusive()
                require(
                    configuration()[0]
                    == {k: v for k, v in settings.items() if k != "binding"}
                )
                require(json.loads(read(CONFIG / "binding.json")) == binding)
                if not ready:
                    publisher._repository(write=True)
                    publisher._rules()
                    if fenced:
                        tracker.validate(binding)
                        notify(b"READY=1\nSTATUS=Awaiting authorized monitored intake"
                               if separate_writer(binding) else
                               b"READY=1\nSTATUS=Observation only, Linear transition writer unavailable")
                        ready = True
                if fenced:
                    if tracker.grant is not None:
                        tracker.grant.keep_current()
                    try:
                        require_writer(binding)
                        invocation = service_invocation()
                        require(invocation == engine.invocation)

                        def read_window(invocation=invocation):
                            return monitored_window(
                                CONFIG, source, policy, journal.generation,
                                invocation, started=started, now=datetime.now(UTC),
                            )

                        window = select_window(engine.accepted_window, read_window(), pool)
                    except (Hold, OSError, ValueError, KeyError, TypeError, AttributeError,
                            subprocess.SubprocessError):
                        pool.revoke()
                        stop.wait(5)
                        continue
                    engine.window = window
                    cycle = "continuation" if window.continuations else "poll"

                    def window_current(window=window, read_window=read_window):
                        try:
                            return continues_window(window, read_window())
                        except (Hold, OSError, ValueError, KeyError, TypeError, AttributeError):
                            return False

                    engine.window_current = window_current
                pool.tick(scanned)
                failures = 0
                journal.event(
                    {},
                    stage=cycle,
                    outcome="success",
                    seconds=round(time.monotonic() - start, 3),
                    peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                    cpu_seconds=round(time.process_time(), 3),
                    source=source,
                    pid=os.getpid(),
                )
            except Exception as error:
                pool.revoke()
                failures += 1
                if cycle == "fenced_preflight":
                    # There has been no scan. Keep the closed startup as the sole
                    # journal suffix for pre-effect reversal. systemd retains the
                    # failure against this invocation even if enrollment is down.
                    print(json.dumps(dict(at=stamp(), stage="fenced_preflight",
                                          outcome=type(error).__name__, action="bounded_backoff",
                                          invocation=engine.invocation)), file=sys.stderr, flush=True)
                else:
                    journal.event(
                        {},
                        stage=cycle,
                        outcome=type(error).__name__,
                        action="bounded_backoff",
                    )
            stop.wait(min(600, 25 * 2 ** min(failures, 5)))
    finally:
        pool.revoke()
        portfolio.close()
        listener.close()
        pool.close()
        executor.shutdown(wait=True, cancel_futures=True)
        journal.close()
        if pool.exit is not None:
            raise pool.exit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=(
            "version",
            "status",
            "probe",
            "github",
            "enroll",
            "check",
            "activate",
            "reconfigure",
            "serve",
        ),
    )
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.command)))
    except Exception as exc:
        print(
            json.dumps(dict(at=stamp(), stage=args.command, error=type(exc).__name__)),
            file=sys.stderr,
        )
        sys.exit(1)
