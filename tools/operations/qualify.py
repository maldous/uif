"""Local fixture only. Exercise the complete opt-in application without service credentials."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time

from desktop import qualify

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
from test_ops_core import PRIVATE_MARKER, fixture
from uif.ops_runtime import run
from uif.ops_auth import Auth
from uif.ops_cli import Client


@contextmanager
def isolated(assets, release):
    with TemporaryDirectory() as temp:
        root = Path(temp)
        journal, op = fixture(root)
        # The coordinator stores scheduled retries as epoch seconds.
        with journal.db:
            journal.db.execute(
                "update operations set body=? where id=?",
                (json.dumps(dict(op, retry_at=1798512900.25)), op["id"]),
            )
        directory = root / "observations"
        directory.mkdir(mode=0o700)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        stop = Event()
        auth = Auth(directory / "auth")
        secret = secrets.token_urlsafe(40)
        auth.set_secret("admin", secret)
        token = auth.issue_token("qualification", ["get_system_status"])
        project = dict(
            id=op["id"],
            name="Test portfolio",
            state="enrolled",
            enrolled=True,
            repository="example/fixture",
        )
        server = Thread(
            target=run,
            args=(
                directory,
                root / "state.db",
                project,
                release,
                assets,
                port,
                [origin],
                stop,
            ),
        )
        server.start()
        try:
            client = Client(origin, token)
            for _ in range(100):
                if not server.is_alive():
                    raise RuntimeError("Listener startup failed")
                try:
                    status = client.request("/api/v1/get_system_status", {})
                    break
                except OSError:
                    time.sleep(0.1)
            else:
                raise TimeoutError("Listener did not start")
            if (
                status["scans"] != 7
                or status["active"] != 1
                or status["release"] != release
            ):
                raise RuntimeError("Source mismatch")
            yield origin, port, token, secret, journal, auth
        finally:
            stop.set()
            server.join(8)
            journal.close()
            if server.is_alive():
                raise TimeoutError("Listener shutdown incomplete")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assets", type=Path)
    parser.add_argument("release")
    parser.add_argument("host", nargs="*")
    parser.add_argument("--browser", type=Path)
    args = parser.parse_args()
    with isolated(args.assets, args.release) as (
        url,
        port,
        token,
        secret,
        journal,
        auth,
    ):
        print(
            json.dumps(
                {
                    "fixture": True,
                    "source_api_cli": True,
                    "pid": os.getpid(),
                    "revision": args.release,
                }
            ),
            flush=True,
        )
        if args.browser:
            operator = secrets.token_urlsafe(40)
            auth.set_secret("operator", operator)
            args.browser.mkdir(mode=0o700, parents=True, exist_ok=True)
            subprocess.run(
                ["node", str(Path(__file__).with_name("browser.cjs"))],
                input=json.dumps(
                    dict(
                        origin=url,
                        secret=secret,
                        operator=operator,
                        output=str(args.browser),
                        marker=PRIVATE_MARKER,
                        issue=journal.db.execute(
                            "select id from operations"
                        ).fetchone()[0],
                    )
                ),
                text=True,
                check=True,
            )
        for host in args.host:
            for run_number in range(2):
                print(
                    json.dumps(
                        qualify(host, port, token, args.release)
                        | dict(connection=run_number + 1)
                    ),
                    flush=True,
                )
