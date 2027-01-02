"""Operations owner pre-step. Render pinned templates, never manufacture health."""
from contextlib import closing
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile

from .deployment import _release
from .engine import require, digest
from .ops_binding import render_sampler
from .paired import encode, store


def checksum(data):
    return sha256(data).hexdigest()


def render(template, sampler, seed, current):
    """The original templates remain immutable across any number of restarts."""
    require(checksum(template) == seed["observer"] and checksum(sampler) == seed["sampler"])
    if seed["target"] == current["target"]:
        require(all(seed[k] == current[k] for k in ("pid", "tree", "manifest", "startup", "poll")))
        return template, sampler
    previous, desired = seed["target"], current["target"]
    swaps = [(previous[k], desired[k]) for k in ("revision", "artifact")]
    swaps += [(seed[k], current[k]) for k in ("tree", "manifest")]
    swaps += [(previous["deployment"][4:], desired["deployment"][4:])]
    for prefix, field in (("pid==", "pid"), ("seq>=", "startup"), ("seq==", "startup"),
                          ("where seq=", "poll")):
        require(type(current[field]) is int and current[field] > 0)
        swaps.append((prefix + str(seed[field]), prefix + str(current[field])))
    observer = template
    for old, new in swaps:
        require(old.encode() in observer)
        if old[0].isdigit() or re.fullmatch("[0-9a-f]+", old):
            require(re.fullmatch("[0-9a-f]+", new) and len(old) == len(new))
        observer = observer.replace(old.encode(), new.encode())
    # Keep the real remote tracking ref if a later source merge has landed.
    # Read back the installed revision only after proving it is on that branch.
    observer = observer.replace(
        b"branch,revision=ref.split()",
        b"branch,tip=ref.split();revision=git('merge-base',tip,R)",
    )
    params = dict(expected_sha256=seed["sampler"], previous=previous, desired=desired,
                  previous_observer=template, desired_observer=observer, previous_pid=seed["pid"],
                  desired_pid=current["pid"], unit_sha256=seed["unit"])
    result = render_sampler(sampler, **params)
    require(render_sampler(result, expected_sha256=checksum(result), previous=desired, desired=previous,
                           previous_observer=observer, desired_observer=template, previous_pid=current["pid"],
                           desired_pid=seed["pid"], unit_sha256=seed["unit"]) == sampler)
    return observer, result


def manager():
    output = subprocess.check_output(["/usr/bin/systemctl", "--user", "show", "uif.service",
                                      "-p", "MainPID,InvocationID,ActiveState,NeedDaemonReload"],
                                     text=True, timeout=2)
    state = dict(line.split("=", 1) for line in output.splitlines())
    require(state["ActiveState"] == "active" and state["NeedDaemonReload"] == "no")
    return int(state["MainPID"]), state["InvocationID"]


def latest(db, grant, meta, pid, invocation):
    require(db.execute("select key,generation from activation").fetchall()
            == [(grant["configuration"], grant["generation"])])
    seq, body = db.execute("select seq,data from events where op is null and "
                           "json_extract(data,'$.stage')='startup' order by seq desc limit 1").fetchone()
    event = json.loads(body)
    require(event["source"] == meta and event["pid"] == pid and event["invocation"] == invocation
            and event["generation"] == grant["generation"] and "admission" not in event)
    poll, = db.execute("select min(seq) from events where seq>? and op is null and "
                       "json_extract(data,'$.stage')='poll' and json_extract(data,'$.outcome')='success'",
                       (seq,)).fetchone()
    require(poll is not None)
    return seq, poll


def refresh():
    from .service import CONFIG, ROOT, configuration, deployment_target, read
    from .route_change import _closed

    home = Path.home()
    share = home / ".local/share/uif"
    owner = share / "operations-destination"
    observer = owner / "observe.py"
    sample = share / "operations-local-health/sample.py"
    grant = json.loads(read(CONFIG / "paired-release.json"))
    require(grant["enabled"] is True)
    def authorized():
        _closed(CONFIG / "operations-window.json")
        _closed(CONFIG / "operations-retained.json")
        _closed(CONFIG / "paired-rollback.json")
        require(json.loads(read(CONFIG / "paired-release.json")) == grant)
        from .service import enrollment
        active, _ = configuration()
        enrollment(active)
        require(digest(active) == grant["configuration"])
        require(checksum(read(CONFIG / "mcp-connector.json", raw=True)) == grant["connector"])

    authorized()
    settings, policy = configuration()
    require(settings["intake_enabled"] and not settings.get("startup_fence"))
    pid, invocation = manager()
    core = home / ".local/lib/uif"
    directory, meta = _release(core / "current")
    require(directory == core / meta["commit"] and meta["uif.service"] == grant["unit"])
    target = deployment_target(meta, policy, invocation)
    state = owner / "binding.json"
    previous = json.loads(read(state))
    if previous["target"] == target and previous["pid"] == pid:
        return
    operations = json.loads(read(CONFIG / "operations.json"))
    require(operations["release"] == meta["commit"])
    require(checksum(read(CONFIG / "mcp-connector.json", raw=True)) == grant["connector"])
    source = CONFIG / "sources.json"
    raw = read(source, raw=True)
    sources = json.loads(raw)
    require(sources["release"] == meta["commit"])
    with closing(sqlite3.connect((ROOT / "state.db").as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("begin")
        seq, poll = latest(db, grant, meta, pid, invocation)
        if previous["target"]["revision"] != meta["commit"]:
            original, = [json.loads(row[0]) for row in db.execute(
                "select body from operations where state='destination' and json_extract(body,'$.rollout.automatic')=1")]
            receipt = original["rollout"]
            require(receipt["generation"] == original["owner"] == grant["generation"]
                    and receipt["operation"] == original["op"])
            if receipt["previous"] == meta:
                require(json.loads(read(CONFIG / "paired-inverse.json")) == dict(receipt=digest(receipt)))
                require(receipt["desired"]["commit"] == previous["target"]["revision"]
                        and receipt["previous_manifest"] == operations["manifest"])
            else:
                require(receipt["desired"] == meta and receipt["previous"]["commit"] == previous["target"]["revision"]
                        and receipt["manifest"] == operations["manifest"])
    current = dict(target=target, tree=meta["tree"], manifest=operations["manifest"],
                   pid=pid, startup=seq, poll=poll)
    seed = grant["seed"]
    templates = [read(owner / name, raw=True) for name in ("observer.template", "sampler.template")]
    new = render(*templates, seed, current)
    old = render(*templates, seed, previous)
    require(all(read(path, raw=True) in (a, b) for path, a, b in zip((observer, sample), old, new)))
    with tempfile.TemporaryDirectory(dir=owner) as tmp:
        candidate = Path(tmp) / "observe.py"
        candidate.write_bytes(new[0])
        observed = subprocess.check_output(
            ["/usr/bin/python3", "-I", "-B", "-c",
             "import json,runpy,sys;print(json.dumps(runpy.run_path(sys.argv[1])['observe']()))",
             str(candidate)], timeout=8)
        require(json.loads(observed) == target)
    lock = os.open(sample.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(manager() == (pid, invocation) and read(source, raw=True) == raw)
        authorized()
        health = CONFIG / "operations-health.json"
        if health.exists():
            data = read(health, raw=True)
            require(os.getxattr(health, "user.uif.foo.observation") == checksum(data).encode())
            if json.loads(data)["release"] != meta["commit"]:
                require(json.loads(data)["release"] == previous["target"]["revision"])
                os.rename(health, owner / ("health-" + checksum(data)))
        sources["acceptance"]["target"] = target
        for path, data in zip((observer, sample), new):
            authorized()
            store(path, data)
        authorized()
        store(source, encode(sources))
        store(state, encode(current))
    finally:
        os.close(lock)
