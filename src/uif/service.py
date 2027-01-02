"""Entrypoint for the installed zip application. No implicit activation."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import resource
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
from threading import Event
import time
from uuid import UUID

from .build import Build, resources, verify_route_inputs
from .capacity import SLOTS
from .parallel import DeliveryPool
from .observability import configured
from .rollout import Rollout
from .engine import (
    Engine, Hold, Journal, MonitoredWindow, Route, continues_window, require, require_writer,
    separate_writer, stamp, private, moment, digest,
)
from .publisher import GitHubPublisher, PublisherPolicy, TrustedCheck
from .tracker import LinearClient
from .worker import CapacityError, OpenRouter, ProviderPool, _LEGACY_ROUTES, _approved_routes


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


def read(path, *, raw=False):
    private(path)
    require(
        path.is_file() and path.stat().st_nlink == 1 and 0 < path.stat().st_size < 65536
    )
    return path.read_bytes() if raw else path.read_text().strip()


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


def openrouter(record, *, deferred, route_allowlist=_LEGACY_ROUTES):
    return OpenRouter(
        credential("openrouter"), record, deferred=deferred, route_allowlist=route_allowlist,
        on_billing_hold=lambda: hold_billing(ROOT),
        billing_hold_active=lambda: billing_hold_active(ROOT),
    )


def expired_recovery_wait(op):
    """Only defer here. The build still verifies the full policy before use."""
    from .worker import _unique

    path = CONFIG / ("recovery-" + digest(op["op"]) + ".json")
    try:
        path.lstat()
        policy = json.loads(read(path, raw=True), object_pairs_hook=_unique)
        if moment(policy["valid_from"]) <= datetime.now(UTC) < moment(policy["expires"]):
            return None
    except FileNotFoundError:
        # Optional policy. The build checks again before inference.
        return None
    except (LookupError, OSError, ValueError, TypeError, RuntimeError, OverflowError):
        # Keep a replaceable wait even for incomplete or unreadable policies.
        pass
    # Preserve the path binding from a previous build when available.
    wait = op.get("recovery_wait")
    return dict(wait, grant=None) if wait else dict(grant=None, paths=None)


def recovery_changed(journal, source, settings, route, op):
    """Reconsider only a valid replacement for the exact waiting build. Local reads only."""
    from .recovery import plan
    from .worker import _unique

    wait = op["recovery_wait"]
    if (settings.get("startup_fence") or not settings.get("intake_enabled")
            or settings.get("hosted_public_scope") is not True
            or journal.generation != op["owner"] or journal.key != digest(settings)
            or route["binding"]["project_id"] != op.get("origin_project")
            or route["publisher"]["repository_id"] != op.get("repository_id")):
        return False
    specific = CONFIG / ("recovery-" + digest(op["op"]) + ".json")
    path = specific
    try:
        specific.lstat()
    except FileNotFoundError:
        if route is not settings or "created" not in op or not wait.get("members"):
            return False
        path = CONFIG / "public-project-recovery.json"
    raw = read(path, raw=True)
    policy = json.loads(raw, object_pairs_hook=_unique)
    paths = policy["identity"]["paths"]
    if path != specific:
        members = set(wait["members"])
        paths = sorted(p for p in paths if digest(p) in members)
    # Unknown checkout paths can wake the scheduler but never authorize a request.
    if wait["paths"] is not None and digest(paths) != wait["paths"]:
        return False
    identity = dict(
        release=source, configuration=journal.key, generation=journal.generation,
        project=op["origin_project"], repository=route["publisher"]["repository"],
        repository_id=op["repository_id"], issue=op["id"], operation=op["op"],
        scope=op["scope"], request=op["request_key"], paths=paths,
    )
    grant = raw if path == specific else project_recovery(raw, identity, op["created"])
    if grant is None or recovery_key(raw, grant) == wait["grant"]:
        return False
    approved = plan(lambda: grant, identity, OpenRouter, _approved_routes(settings["inference_routes"]))
    if approved is None:
        return False
    live, _ = configuration()
    enrollment(live)
    return live == settings and read(path, raw=True) == raw


def recovery_wait(grant, paths):
    wait = dict(grant=grant, paths=digest(sorted(paths)))
    if len(paths) <= 64:
        wait["members"] = sorted(digest(p) for p in paths)
    return wait


class DeliveryProviders(ProviderPool):
    """Keep the failed attempt's policy identity even if it changes before collection."""

    def __init__(self, client, record, grant, paths):
        super().__init__([client], record)
        self.wait = recovery_wait(grant, paths)

    def ask(self, *args, **kwargs):
        try:
            return super().ask(*args, **kwargs)
        except CapacityError as exc:
            if exc.allow_fallback:
                exc.recovery_wait = self.wait
            raise


def recovery_key(raw, grant):
    if raw == grant:
        return digest(json.loads(grant))
    return digest([sha256(raw).hexdigest(), sha256(grant).hexdigest()])


def project_recovery(raw, identity, created):
    """Narrow an owner-selected public file set to this new operation only."""
    from .worker import _unique

    policy = json.loads(raw, object_pairs_hook=_unique)
    require(isinstance(policy, dict) and policy.get("recovery_only"))
    selected = policy["identity"]
    require(isinstance(selected, dict))
    allowed = selected["paths"]
    require(type(allowed) is list and 0 < len(allowed) <= 64
            and all(type(p) is str for p in allowed) and len(set(allowed)) == len(allowed))
    expected = {k: identity[k] for k in (
        "release", "configuration", "generation", "project", "repository", "repository_id"
    )}
    if (selected != dict(expected, paths=allowed) or not identity["paths"]
            or not set(identity["paths"]) <= set(allowed)
            or not moment(policy["valid_from"]) <= moment(created) <= datetime.now(UTC) < moment(policy["expires"])):
        return None
    policy["identity"] = identity
    return json.dumps(policy, sort_keys=True, allow_nan=False).encode()


def restrict_delivery(client, journal, source, settings, route, op, repo, paths):
    """Consult an optional owner restriction only for the exact ordinary build."""
    from .recovery import plan, resume

    if settings.get("startup_fence") or not settings.get("intake_enabled"):
        return
    # A fixed-length digest keeps issue-provided strings out of the filesystem path.
    specific = CONFIG / ("recovery-" + digest(op["op"]) + ".json")
    path = specific
    try:
        path.lstat()
    except FileNotFoundError:
        if (route is not settings or not op.get("created")
                or op.get("origin_project") != route["binding"]["project_id"]
                or op.get("repository_id") != route["publisher"]["repository_id"]):
            return
        path = CONFIG / "public-project-recovery.json"
        try:
            path.lstat()
        except FileNotFoundError:
            return
    project = route["binding"]["project_id"]
    publisher = route["publisher"]
    require(settings["hosted_public_scope"] is True and op["stage"] == "build")
    require(op["owner"] == journal.generation and op["origin_project"] == project)
    require(op["repository_id"] == publisher["repository_id"] and publisher["repository"] == repo)
    identity = dict(
        release=source, configuration=journal.key, generation=journal.generation,
        project=project, repository=repo, repository_id=op["repository_id"],
        issue=op["id"], operation=op["op"], scope=op["scope"],
        request=op["request_key"], paths=sorted(paths),
    )

    raw = read(path, raw=True)
    grant = raw if path == specific else project_recovery(raw, identity, op["created"])
    if grant is None:
        return

    def current():
        live, _ = configuration()
        enrollment(live)
        require(live == settings and digest(live) == journal.key)
        require(read(path, raw=True) == raw)
        if path != specific:
            try:
                specific.lstat()
            except FileNotFoundError:
                pass
            else:
                raise Hold("Operation policy supersedes project recovery")
        return grant.decode("utf-8")

    fingerprint = sha256(grant).hexdigest() if path == specific else recovery_key(raw, grant)
    try:
        approved = plan(current, identity, client, _approved_routes(settings["inference_routes"]))
        require(approved is not None)
    except Hold as exc:
        # No usable policy at failure. A future start time can make the
        # same bytes valid, but only after the entire plan validates.
        exc.recovery_wait = recovery_wait(None, paths)
        raise
    ordinary, validate, recovery = approved
    evidence = {}
    ordinary, recovery, prior = resume(
        journal, op, grant, fingerprint, ordinary, recovery, evidence=evidence
    )
    client.restrict_routes(ordinary, validate, recovery, prior_throttle=prior)
    client.stage_evidence = evidence
    record = client.record

    def bound_record(event):
        # Decorate both halves without another journal write or another request.
        record(dict(event, grant_sha256=fingerprint))

    client.record = bound_record
    return recovery_key(raw, grant)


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


def publisher_policy(value, *, supplemental=False):
    from .publisher import RulesetWitness

    policy = value.copy()
    project_rules = "project_rules_sha256" in policy
    if project_rules:
        require(supplemental and type(policy["project_rules_sha256"]) is str
                and re.fullmatch("[0-9a-f]{64}", policy["project_rules_sha256"]))
    policy["checks"] = tuple(TrustedCheck(**v) for v in policy["checks"])
    policy["ruleset_witnesses"] = tuple(
        RulesetWitness(**v) for v in policy.get("ruleset_witnesses", ())
    )
    policy = PublisherPolicy(**policy)
    require(policy.base_branch == "develop")
    if project_rules:
        # Only the additional project's own reviewed workflows can satisfy
        # this profile. PublisherPolicy validates the two distinct purposes.
        require(all(c.workflow_id for c in policy.checks))
        return policy
    require(any(c.context == "engineering-qualification" and c.workflow_id for c in policy.checks))
    require(any(c.context == "GitGuardian Security Checks" and not c.workflow_id for c in policy.checks))
    return policy


def configuration():
    private(CONFIG)
    settings = json.loads(read(CONFIG / "delivery.json"))
    if "inference_routes" in settings:
        _approved_routes(settings["inference_routes"])
    require(settings["hosted_public_scope"] is True)
    for name in ("hold_labels", "deferred"):
        items = settings[name]
        require(isinstance(items, list) and all(
            isinstance(item, str) and bool(item.strip()) for item in items
        ))
    for flag in ("debug", "exclusive_custody", "service_release", "intake_enabled", "startup_fence"):
        require(type(settings.get(flag, False)) is bool)
    if ((settings.get("routes") or settings.get("inference_routes"))
            and settings.get("intake_enabled") and not settings.get("startup_fence")):
        require("ordinary_after" in settings)
        moment(settings["ordinary_after"])
    else:
        require("ordinary_after" not in settings)
    return settings, publisher_policy(settings["publisher"])


def deployment_target(source, policy, invocation):
    """Derive one exact target from the verified archive and manager identity."""
    require(len(invocation) == 32 and all(c in "0123456789abcdef" for c in invocation))
    return dict(
        repository=policy.repository, branch=policy.base_branch,
        revision=source["commit"], artifact=source["uif.pyz"],
        deployment="foo-" + sha256(invocation.encode()).hexdigest(),
    )


def opening_health(config, witness, now):
    """A fresh target and its same-cycle health must agree before monitored intake."""
    fd = os.open(config / "operations-health.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600
                and info.st_uid == os.getuid() and info.st_nlink == 1 and 0 < info.st_size < 65536)
        data = os.read(fd, 65536)
        require(len(data) == info.st_size and os.getxattr(fd, "user.uif.foo.observation")
                == sha256(data).hexdigest().encode())
    finally:
        os.close(fd)
    health = json.loads(data)
    # The observer and its OnSuccess sampler publish separate files. A split
    # observation is retried on the next closed cycle, never pieced together.
    require(json.loads(read(config / "operations-destination.json")) == witness)
    require(health["release"] == witness["target"]["revision"])
    observed = moment(witness["observed_at"])
    require(0 <= (now - observed).total_seconds() <= 60)
    items = health["items"]
    states = {"foo": "available", "systemd": "current", "deployment": "current"}
    require(type(items) is list and len(items) == len(states)
            and {item["kind"]: item["state"] for item in items} == states)
    for item in items:
        until = moment(item["valid_until"])
        require(moment(item["observed_at"]) == observed and now < until
                and (until - observed).total_seconds() == 65)


def monitored_window(config, source, policy, generation, invocation, *, started, now,
                     enrollment=None, previous=None):
    """A private owner release must match this invocation and a current witness."""
    expected = deployment_target(source, policy, invocation)
    approval = json.loads(read(config / "operations-window.json"))
    require(approval["generation"] == generation and approval["target"] == expected)
    if enrollment:
        require(approval.get("configuration") == enrollment[0])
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
    readback = digest(attestation)
    if previous is None or previous[:2] != (start, end) or previous.readback != readback:
        opening_health(config, witness, now)
    ids = approval["issues"]
    if "continuations" in approval:
        records = approval["continuations"]
        require("repositories" not in approval)
        require(ids == [] and isinstance(records, list) and 1 <= len(records) <= 3)
        for record in records:
            require(isinstance(record, dict) and set(record) == {"issue", "operation"}
                    and all(isinstance(uid, str) and str(UUID(uid)) == uid
                            for uid in record.values()))
        pairs = frozenset((r["issue"], r["operation"]) for r in records)
        require(len({i for i, _ in pairs}) == len({o for _, o in pairs}) == len(records))
        return MonitoredWindow(start, end, frozenset(), pairs, first, readback=readback)
    require(isinstance(ids, list) and 1 <= len(ids) <= 3
            and all(isinstance(uid, str) and str(UUID(uid)) == uid for uid in ids)
            and len(ids) == len(set(ids)))
    repositories = approval.get("repositories", {})
    if enrollment:
        require(isinstance(repositories, dict) and set(repositories) == set(ids)
                and all(type(value) is int and value in enrollment[1] for value in repositories.values()))
    else:
        require(not repositories)
    return MonitoredWindow(start, end, frozenset(ids), first_witness=first,
                           repositories=frozenset(repositories.items()), readback=readback)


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


def additional_routes(settings):
    """Derive only the reviewed project and repository variations on this enrollment."""
    if "routes" not in settings:
        return ()
    from .build import validate_paths, validate_qualification

    entries = settings["routes"]
    require(type(entries) is list and 1 <= len(entries) < 128)
    binding, primary = settings["binding"], settings["publisher"]
    require_writer(binding)
    ids = {primary["repository_id"]}
    names = {primary["repository"].casefold()}
    projects = {binding["project_id"]: binding["project_name"]}
    app_ids = {c.context: c.app_id for c in publisher_policy(primary).checks}
    routes = []
    for row in entries:
        require(type(row) is dict and row.keys() == {
            "project_id", "project_name", "creator_ids", "admit_after",
            "publisher", "qualification", "paths", "check_inputs",
        })
        uid, name, creators = row["project_id"], row["project_name"], row["creator_ids"]
        require(str(UUID(uid)) == uid and isinstance(name, str) and name and name.strip() == name)
        require(projects.setdefault(uid, name) == name
                and len({v.casefold() for v in projects.values()}) == len(projects))
        require(type(creators) is list and creators and creators == sorted(set(creators))
                and set(creators) <= set(binding["creator_ids"]))
        moment(row["admit_after"])
        validate_qualification(row["qualification"])
        validate_paths(row["paths"])
        require(isinstance(row["check_inputs"], str)
                and re.fullmatch("[0-9a-f]{64}", row["check_inputs"]))
        policy = publisher_policy(row["publisher"], supplemental=True)
        if "project_rules_sha256" in row["publisher"]:
            require(all(c.app_id == app_ids["engineering-qualification"] for c in policy.checks))
        else:
            require(all(c.app_id == app_ids[c.context] for c in policy.checks
                        if c.context in ("GitGuardian Security Checks", "engineering-qualification")))
        require(policy.actor == primary["actor"] and policy.repository_id not in ids
                and policy.repository.casefold() not in names
                and policy.repository.split("/")[0] == primary["repository"].split("/")[0])
        ids.add(policy.repository_id)
        names.add(policy.repository.casefold())
        routes.append(dict(row, binding=dict(binding, project_id=uid, project_name=name,
                                              creator_ids=creators),
                           hold_labels=settings["hold_labels"], service_release=False))
    return tuple(routes)


def observer_options(routes):
    if not routes:
        return {}
    return dict(enrollments=tuple(
        dict(id=r["project_id"], name=r["project_name"], repository=r["publisher"]["repository"])
        for r in routes
    ))


def project_publishers(routes, metadata, pem):
    """One private App and selected installation. Every token stays single-repository."""
    from .github_app import GitHubApp

    publishers = []
    for route in routes:
        policy = publisher_policy(route["publisher"], supplemental=True)
        app = GitHubApp(dict(metadata, repository=policy.repository,
                             repository_id=policy.repository_id), pem, policy)
        publishers.append(GitHubPublisher(policy, gh="/usr/bin/gh", git="/usr/bin/git", token=app))
    return publishers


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
    routes = additional_routes(settings)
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
            policy.repository, standby=True, **observer_options(routes),
        )
        notify(b"READY=1\nSTATUS=Standby, Linear intake and delivery disabled")
        stop.wait()
    finally:
        listener.close()
        journal.close()


def reconfigure(settings, *, route_clock=None):
    require(settings["exclusive_custody"] is True)
    exclusive()
    binding = enrollment(settings)
    previous = json.loads(read(CONFIG / "delivery.previous.json"))
    previous["binding"] = binding
    journal = Journal(ROOT, previous)
    try:
        guard = None
        if route_clock is not None:
            from .route_change import _closed, _stopped
            from .writer_handover import _journal_custody

            custody = _journal_custody(journal)

            def guard():
                _stopped()
                require(_journal_custody(journal) == custody)
                require(json.loads(read(CONFIG / "binding.json")) == binding)
                require(configuration()[0] == {k: v for k, v in settings.items() if k != "binding"})
                _closed(CONFIG / "operations-window.json")

        journal.reconfigure(previous, settings, route_clock=route_clock, before_commit=guard)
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
        settings = json.loads(read(CONFIG / "delivery.json"))
        _approved_routes(settings.get("inference_routes"))
        openrouter(
            lambda e: print(json.dumps(e)),
            deferred=settings["deferred"], route_allowlist=settings["inference_routes"],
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
    if command in ("github", "check", "activate", "serve", "reconfigure", "configure-routes"):
        from .github_app import GitHubApp

        metadata = json.loads(read(CONFIG / "github-app.json"))
        signing_key = credential("github").encode()
        app = GitHubApp(metadata, signing_key, policy)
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
    routes = additional_routes(settings)
    publishers = project_publishers(routes, metadata, signing_key)
    del signing_key
    if routes:
        require(tracker.grant is not None)

    def verify_projects():
        for route, target in zip(routes, publishers, strict=True):
            tracker.validate(route["binding"])
            target._repository(write=True)
            target._rules()
            verify_route_inputs(route, target)

    if command in ("check", "activate") or not settings.get("startup_fence"):
        require_writer(binding)
        require("inference_routes" in settings)

    def provider(record):
        return ProviderPool(
            [openrouter(record, deferred=settings["deferred"],
                        route_allowlist=settings.get("inference_routes"))],
            record,
        )

    if command == "reconfigure":
        if not settings.get("startup_fence"):
            from .route_change import _closed, _stopped

            _stopped()
            _closed(CONFIG / "operations-window.json")
        tracker.validate(binding)
        publisher._repository(write=True)
        publisher._rules()
        if not settings.get("startup_fence"):
            verify_projects()
            return reconfigure(settings, route_clock=tracker.server_time(binding))
        return reconfigure(settings)
    if command == "configure-routes":
        from .route_change import change

        require(tracker.grant is not None)
        exclusive()
        previous_text = read(CONFIG / "delivery.previous.json")
        previous = json.loads(previous_text)
        previous["binding"] = binding
        journal = Journal(ROOT, previous)
        try:
            def verify():
                tracker.validate(binding)
                publisher._repository(write=True)
                publisher._rules()
                verify_projects()
                return tracker.server_time(binding)

            def startup_receipt():
                try:
                    receipt = json.loads(read(CONFIG / "route-startup.json"))
                except FileNotFoundError:
                    return None
                require(isinstance(receipt, dict))
                return receipt

            startup = startup_receipt()

            def recheck():
                # Re-read local inputs under the stopped journal transaction.
                # No remote calls belong inside that transaction.
                require(release() == source)
                require(read(CONFIG / "delivery.previous.json") == previous_text)
                latest, _ = configuration()
                require(enrollment(latest) == binding and digest(latest) == digest(settings))
                require(digest(json.loads(read(CONFIG / "github-app.json"))) == digest(metadata))
                require(digest(startup_receipt()) == digest(startup))

            return change(journal, previous, settings, CONFIG / "operations-window.json", verify,
                          release=source, before_commit=recheck, startup=startup)
        finally:
            journal.close()
    if command in ("check", "activate"):
        tracker.validate(binding)
        publisher._repository(write=True)
        publisher._rules()
        verify_projects()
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
    def scoped_provider(route):
        def scoped(record, op, repo, paths):
            client = openrouter(record, deferred=settings["deferred"],
                                route_allowlist=settings.get("inference_routes"))
            grant = restrict_delivery(client, journal, source, settings, route, op, repo, paths)
            return DeliveryProviders(client, record, grant, paths)
        return scoped

    build = Build(journal, publisher, provider, recovery=scoped_provider(settings))
    deliveries = tuple(
        Route(route, target, Build(journal, target, provider, qualification=route["qualification"],
                                   paths=route["paths"], inputs=route["check_inputs"],
                                   recovery=scoped_provider(route)))
        for route, target in zip(routes, publishers, strict=True)
    )
    engine = Engine(
        journal,
        settings,
        tracker,
        publisher,
        build,
        Rollout(journal, source, publisher, settings.get("service_release")),
        executor=executor,
        cleared_review=build.cleared_review,
        routes=deliveries,
    )

    if settings.get("intake_enabled") and not settings.get("startup_fence"):
        engine.expired_recovery_wait = expired_recovery_wait
    engine.recovery_changed = lambda route, op: recovery_changed(journal, source, settings, route, op)
    engine.stopping = tracker.stopping = publisher.stopping = stop
    portfolio_enrollment = None
    if routes:
        portfolio_enrollment = (journal.key, {policy.repository_id, *engine.route_locks})
    for target in publishers:
        target.stopping = stop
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
                target=deployment_target(source, policy, engine.invocation),
                **observer_options(routes),
            )
        else:
            from .route_change import _closed

            def ordinary_current():
                # Scans and in-flight lanes share the same authority checks.
                # Never let an ordinary pass consume a monitored window.
                try:
                    _closed(CONFIG / "operations-window.json")
                except (Hold, OSError):
                    return False
                return True

            engine.window_current = ordinary_current

        def scanned():
            nonlocal ready
            if not ready:
                notify()
                ready = True
                listener.start(
                    CONFIG / "operations.json", ROOT, source["commit"], binding,
                    policy.repository, target=deployment_target(source, policy, engine.invocation),
                    **observer_options(routes),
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
                if not fenced:
                    require(ordinary_current())
                if not ready:
                    if not routes:
                        publisher._repository(write=True)
                        publisher._rules()
                    if fenced:
                        if routes:
                            tracker.validate_team(binding)
                        else:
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

                        def read_window(previous, invocation=invocation):
                            release_window = monitored_window(
                                CONFIG, source, policy, journal.generation,
                                invocation, started=started, now=datetime.now(UTC),
                                enrollment=portfolio_enrollment, previous=previous,
                            )
                            require(release_window.continuations or "inference_routes" in settings)
                            return release_window

                        accepted = engine.accepted_window
                        window = select_window(accepted, read_window(accepted), pool)
                    except (Hold, OSError, ValueError, KeyError, TypeError, AttributeError,
                            subprocess.SubprocessError):
                        pool.revoke()
                        stop.wait(5)
                        continue
                    engine.window = window
                    cycle = "continuation" if window.continuations else "poll"

                    def window_current(window=window, read_window=read_window):
                        try:
                            return continues_window(window, read_window(window))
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
            "configure-routes",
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
