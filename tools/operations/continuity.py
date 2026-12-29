"""Measure local journal writes and stream latency with concurrent private readers."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import time
from threading import Barrier, Event
from urllib.request import Request, build_opener, ProxyHandler

from qualify import isolated
from uif.ops_cli import Client


def timed_writes(journal, midpoint=None):
    durations = []
    for i in range(100):
        if i == 50 and midpoint:
            midpoint()
        start = time.perf_counter()
        with journal.db:
            journal.db.execute("update activation set scans=scans+1")
        durations.append(1000 * (time.perf_counter() - start))
    return round(sorted(durations)[94], 3)


def measure():
    with isolated(Path("web/dist"), "b" * 40) as (url, _, token, _, journal, auth):
        before = timed_writes(journal)

        ready = Barrier(5, timeout=10)
        halfway = Event()
        sampled = Barrier(5, timeout=10)
        release = Event()

        def read():
            client = Client(url, token)

            def scan():
                return client.request("/api/v1/get_system_status", {})["scans"]

            first = scan()
            ready.wait()
            middle = [scan() for _ in range(12)]
            assert halfway.wait(10)
            midpoint = scan()
            sampled.wait()
            return [first, *middle, midpoint, *(scan() for _ in range(11))]

        def synchronise():
            halfway.set()
            sampled.wait()

        with ThreadPoolExecutor(max_workers=5) as pool:
            futures = [pool.submit(read) for _ in range(4)]
            simulated_work = pool.submit(release.wait, 15)
            try:
                ready.wait()
                loaded = timed_writes(journal, synchronise)
                scans = [f.result() for f in futures]
                assert all(
                    values == sorted(values) and values[0] == 107 and values[13] == 157
                    for values in scans
                )
                assert (
                    Client(url, token).request("/api/v1/get_system_status", {})["scans"]
                    == 207
                )
                during = not simulated_work.done()
                assert during
            finally:
                release.set()
        client = build_opener(ProxyHandler({}))
        stream_token = auth.issue_token("stream", ["events"])

        def next_record(cursor):
            req = Request(
                url + "/api/v1/events",
                headers={
                    "Authorization": "Bearer " + stream_token,
                    "Last-Event-ID": str(cursor),
                },
            )
            with client.open(req, timeout=4) as response:
                for line in response:
                    if line.startswith(b"data: "):
                        return json.loads(line[6:])
            raise RuntimeError("Missing event")

        first = next_record(0)
        started = time.perf_counter()
        with redirect_stdout(StringIO()):
            journal.event({}, stage="poll", outcome="success")
        second = next_record(first["seq"])
        latency = round((time.perf_counter() - started) * 1000, 2)
        assert (
            second["seq"] == first["seq"] + 1
            and second["stage"] == "poll"
            and latency < 2000
        )
        return dict(
            write_p95_ms=before,
            loaded_write_p95_ms=loaded,
            concurrent_reads=100,
            reads_during_simulated_wait=during,
            stream_resume_ms=latency,
        )


if __name__ == "__main__":
    print(json.dumps(measure()))
