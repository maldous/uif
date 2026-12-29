"""Measure actual indexed history calls with a deterministic SQLite source fixture."""

import json
import math
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import UUID

from uif.ops_history import History

_COUNT = 120_000
_SAMPLES = 200
_NOW = datetime(2026, 12, 29, tzinfo=UTC)
_OPERATIONS = [str(UUID(int=i + 1000)) for i in range(1000)]


def fixture(path):
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript("""
            create table activation(generation text);
            create table events(seq integer primary key, at text, op text, data text);
        """)
        conn.execute("insert into activation values(?)", (str(UUID(int=1)),))
        conn.executemany(
            "insert into events values(?,?,?,?)",
            (
                (
                    seq,
                    (_NOW - timedelta(seconds=_COUNT - seq)).isoformat(),
                    _OPERATIONS[seq % len(_OPERATIONS)],
                    json.dumps(
                        {
                            "stage": ("build", "merge", "review")[seq % 3],
                            "outcome": "WorkerError" if seq % 10 == 0 else "confirmed",
                            "attempt": seq % 5,
                        }
                    ),
                )
                for seq in range(1, _COUNT + 1)
            ),
        )


def measure(fn):
    samples = []
    for count in range(_SAMPLES):
        before = perf_counter()
        result = fn(count)
        elapsed = (perf_counter() - before) * 1000
        if not result:
            raise RuntimeError("empty benchmark result")
        samples.append(elapsed)
    return {
        "samples": _SAMPLES,
        "p50_ms": round(median(samples), 3),
        "p95_ms": round(sorted(samples)[math.ceil(0.95 * len(samples)) - 1], 3),
    }


def benchmark(root):
    source = root / "fixture.db"
    fixture(source)
    history = History(root / "history", clock=lambda: _NOW)
    before = perf_counter()
    pages = 1
    while history.sync(source) == "catching_up":
        pages += 1
    projected = perf_counter() - before
    summary = history.summary()
    if summary["latest"] != _COUNT or summary["gaps"]:
        raise RuntimeError("benchmark projection incomplete")
    return {
        "events": _COUNT,
        "indexed_pages": pages,
        "index_seconds": round(projected, 3),
        "fts_common": measure(
            lambda i: history.search("build confirmed", after=i * 401)["items"]
        ),
        "fts_errors": measure(
            lambda i: history.search("WorkerError", level="error", after=i * 401)[
                "items"
            ]
        ),
        "operation": measure(
            lambda i: history.search(operation=_OPERATIONS[i])["items"]
        ),
        "replay": measure(lambda i: history.events(i * 401)),
        "trend_incidents": measure(lambda _: history.summary()["trends"]),
    }


if __name__ == "__main__":
    with TemporaryDirectory(prefix="uif-history-benchmark-") as temp:
        print(json.dumps(benchmark(Path(temp)), indent=2))
