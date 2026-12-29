"""Measure local journal writes and stream latency with concurrent private readers."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import StringIO
from itertools import chain
from pathlib import Path
from queue import SimpleQueue
from threading import Barrier, BrokenBarrierError, Event
from urllib.request import ProxyHandler, Request, build_opener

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


def concurrent_observations(journal, url, token):
    ready = Barrier(5, timeout=10)
    halfway = Event()
    sampled = Barrier(5, timeout=10)
    release = Event()

    failures = SimpleQueue()

    def read():
        try:
            return sample()
        except Exception as exc:
            # Record before waking peers so a secondary BrokenBarrierError
            # cannot hide the original HTTP, client or assertion failure.
            failures.put(exc)
            ready.abort()
            sampled.abort()
            raise

    def sample():
        client = Client(url, token)

        durations = []
        stale = []

        def scan():
            started = time.perf_counter()
            result = client.request("/api/v1/get_system_status", {})
            count = result["scans"]
            if result.get("observation") == "journal_busy":
                assert result["state"] == "stale"
                stale.append(len(durations))
            durations.append(1000 * (time.perf_counter() - started))
            return count

        first = scan()
        ready.wait()
        middle = [scan() for _ in range(12)]
        assert halfway.wait(10)
        midpoint = scan()
        sampled.wait()
        values = [first, *middle, midpoint, *(scan() for _ in range(11))]
        assert 0 not in stale and 13 not in stale
        return values, durations, len(stale)

    def synchronise():
        halfway.set()
        sampled.wait()

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = [pool.submit(read) for _ in range(4)]
        simulated_work = pool.submit(release.wait, 15)
        try:
            ready.wait()
            loaded = timed_writes(journal, synchronise)
            scans, timings, stale_counts = zip(*(f.result() for f in futures))
            assert all(
                values == sorted(values) and values[0] == 107 and values[13] == 157
                for values in scans
            )
            final = Client(url, token).request("/api/v1/get_system_status", {})
            assert final["scans"] == 207 and final.get("observation") != "journal_busy"
            during = not simulated_work.done()
            assert during
        except BrokenBarrierError:
            if not failures.empty():
                raise failures.get() from None
            raise
        finally:
            release.set()
            halfway.set()
            ready.abort()
            sampled.abort()
    return loaded, during, sum(stale_counts), sorted(chain.from_iterable(timings))


def measure():
    from qualify import isolated

    with isolated(Path("web/dist"), "b" * 40) as (url, _, token, _, journal, auth):
        before = timed_writes(journal)

        loaded, during, stale_reads, timings = concurrent_observations(
            journal, url, token
        )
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
        return {
            "write_p95_ms": before,
            "loaded_write_p95_ms": loaded,
            "concurrent_reads": len(timings),
            "stale_reads": stale_reads,
            "read_p95_ms": round(timings[94], 3),
            "slowest_read_ms": round(timings[-1], 3),
            "reads_during_simulated_wait": during,
            "stream_resume_ms": latency,
        }


if __name__ == "__main__":
    print(json.dumps(measure()))
