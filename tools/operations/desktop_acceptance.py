"""Qualify the two local app-server hosts against a disposable Operations journal."""

import argparse
import asyncio
import json
import os
import re
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError

from qualify import PRIVATE_MARKER, isolated

from uif.ops_cli import Client

HOSTS = {
    "bundled": "/usr/lib/chatgpt/resources/codex",
    "standalone": "/bin/codex",
}
DENIED = ("get_history", "restart_uif", "confirm_action")
SCOPES = {
    "get_system_status",
    "get_health_report",
    "list_operations",
    "get_issue_status",
    "get_operation_timeline",
}


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


class Host:
    """Use app-server's stdio API without starting a model turn."""

    def __init__(self, process):
        self.process = process
        self.sequence = 0

    async def request(self, method, **params):
        self.sequence += 1
        message = {"method": method, "params": params}
        if method != "initialized":
            message["id"] = self.sequence
        async with asyncio.timeout(30):
            self.process.stdin.write(json.dumps(message).encode() + b"\n")
            await self.process.stdin.drain()
            if "id" not in message:
                return
            while True:
                line = await self.process.stdout.readline()
                check(line, "App-server closed before replying")
                response = json.loads(line)
                if response.get("id") == self.sequence:
                    return response

    async def start(self, home, scopes=SCOPES):
        response = await self.request(
            "initialize",
            clientInfo={"name": "ops_check", "title": "Operations", "version": "1"},
            capabilities={"experimentalApi": True},
        )
        check("result" in response, "App-server initialization failed")
        await self.request("initialized")
        response = await self.request(
            "thread/start",
            ephemeral=True,
            cwd=str(home),
            sandbox="read-only",
            approvalPolicy="never",
        )
        self.thread = response["result"]["thread"]["id"]
        listing = await self.request(
            "mcpServerStatus/list", threadId=self.thread, serverName="operations"
        )
        servers = [s for s in listing["result"]["data"] if s["name"] == "operations"]
        check(
            len(servers) == 1 and set(servers[0]["tools"]) == scopes,
            "Unexpected Operations tool scope",
        )

    async def call(self, name, **args):
        response = await self.request(
            "mcpServer/tool/call",
            threadId=self.thread,
            server="operations",
            tool=name,
            arguments=args,
        )
        check(
            PRIVATE_MARKER not in json.dumps(response), "Private fixture field returned"
        )
        return response

    async def read(self, name, **args):
        reply = await self.call(name, **args)
        check(
            "result" in reply and not reply["result"].get("isError"), f"{name} failed"
        )
        result = reply["result"]
        return result.get("structuredContent") or json.loads(
            result["content"][0]["text"]
        )


@asynccontextmanager
async def connect(executable, port, token, *, scopes=SCOPES):
    with TemporaryDirectory(prefix="uif-host-") as temporary:
        home = Path(temporary)
        config = home / ".codex"
        config.mkdir(mode=0o700)
        (config / "config.toml").write_text(
            f'[mcp_servers.operations]\nurl="http://127.0.0.1:{port}/mcp"\n'
            'bearer_token_env_var="UIF_QUALIFICATION"\n'
        )
        env = {
            "HOME": temporary,
            "CODEX_HOME": str(config),
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "UIF_QUALIFICATION": token,
        }
        version = (
            await asyncio.to_thread(
                subprocess.check_output,
                [executable, "--version"],
                cwd=home,
                env=env,
                timeout=10,
                stderr=subprocess.DEVNULL,
                text=True,
            )
        ).strip()
        process = await asyncio.create_subprocess_exec(
            executable,
            "app-server",
            cwd=home,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            limit=8 * 1024**2,
        )
        try:
            host = Host(process)
            await host.start(home, scopes)
            yield host, version
        finally:
            process.stdin.close()
            try:
                await asyncio.wait_for(process.wait(), timeout=5)
            except TimeoutError:
                process.kill()
                await process.wait()
                raise RuntimeError("Fixture app-server failed to stop") from None


async def verify_reads(host, client, journal, revision):
    scans, sync = journal.db.execute(
        "select scans,last_sync from activation"
    ).fetchone()
    status = await host.read("get_system_status")
    check(
        (status["release"], status["scans"], status["last_sync"])
        == (revision, scans, sync),
        "Journal status mismatch",
    )

    def api(name, **args):
        return client.request("/api/v1/" + name, args)

    def intake(report):
        return next(item for item in report["items"] if item["component"] == "Intake")

    reference = api("get_health_report")
    expected = intake(reference)
    report = await host.read("get_health_report", finding=expected["id"])
    item = intake(report)
    check(
        item["observed_at"] == sync
        and item["release"] == revision
        and item["link"] == "#health/" + expected["id"]
        and report["comparison"] == "same_condition"
        and report["baseline"]["id"] == expected["id"]
        and all(item[key] == val for key, val in expected.items() if key != "reading"),
        "Health finding differs from the sampled journal or HTTP response",
    )

    (op,) = journal.active()
    if op.get("error"):
        (delivery,) = (r for r in report["items"] if r["component"] == "Delivery")
        (expected_delivery,) = (
            r for r in reference["items"] if r["component"] == "Delivery"
        )
        check(
            delivery["id"] == expected_delivery["id"]
            and delivery["state"] == "attention"
            and delivery["operation"] == op["op"]
            and delivery["issue"] == op["id"]
            and delivery["reference"] == "get_operation_timeline",
            "Delivery finding lost the original operation or issue",
        )
    projected = {
        "issue": op["id"],
        "operation": op["op"],
        "stage": op["stage"],
        "attempt": op["attempt"],
        "error": "Other" if op.get("error") else None,
        "retry_at": op["retry_at"],
        "created": op["created"],
    }
    operations = await host.read("list_operations")
    check(
        operations
        == api("list_operations")
        == {"items": [projected], "truncated": False},
        "Operation projection mismatch",
    )
    lookup = await host.read("get_issue_status", issue=op["id"])
    check(
        lookup == api("get_issue_status", issue=op["id"])
        and lookup
        == dict(
            projected, linear={"state": "unavailable", "reason": "adapter_disabled"}
        ),
        "Local issue identity or disabled adapter mismatch",
    )
    timeline = await host.read("get_operation_timeline", operation=op["op"])
    check(
        timeline == api("get_operation_timeline", operation=op["op"])
        and not timeline["gaps"]
        and len(timeline["items"]) == 1,
        "Unexpected timeline",
    )
    event = timeline["items"][0]
    check(
        (event["operation"], event["stage"], event["attempt"], event["outcome"])
        == (op["op"], op["stage"], op["attempt"], "success"),
        "Journal event mismatch",
    )

    for name in DENIED:
        denied = (await host.call(name))["result"]
        check(
            denied.get("isError") is True
            and not denied.get("structuredContent")
            and denied["content"]
            == [
                {
                    "type": "text",
                    "text": "Operation is outside the machine token's scope",
                }
            ],
            f"{name} was not denied by the machine scope",
        )
    return item["id"]


async def verify_revocation(host, client, auth, token):
    check(auth.revoke_token(token), "Failed to revoke the fixture grant")
    response = await host.call("get_system_status")
    denied = response["result"]
    check(
        denied.get("isError") is True
        and denied.get("content")
        == [{"type": "text", "text": "Authentication required"}]
        and not denied.get("structuredContent"),
        "Expected the connected host to require authentication after revocation",
    )
    try:
        client.request("/api/v1/get_system_status", {})
    except HTTPError as exc:
        with exc:
            check(exc.code == 401, "HTTP revocation was not an authentication denial")
    else:
        raise RuntimeError("Revoked fixture grant still accepted")


async def qualify(name, assets, revision):
    with isolated(assets, revision) as (origin, port, _, _, journal, auth):
        token = auth.issue_token("desktop-qualification", SCOPES)
        client = Client(origin, token)
        async with connect(HOSTS[name], port, token) as (first, version):
            finding = await verify_reads(first, client, journal, revision)
        # Change only the fixture. The new error must be classified without its text.
        with journal.db:
            journal.db.execute("update activation set scans=scans+1")
            journal.db.execute(
                "update operations set body=json_set(body, '$.error', ?)",
                (PRIVATE_MARKER,),
            )
        async with connect(HOSTS[name], port, token) as (second, current):
            check(current == version, "Host version changed on reconnect")
            check(
                await verify_reads(second, client, journal, revision) == finding,
                "Finding identity changed on reconnect",
            )
            await verify_revocation(second, client, auth, token)
    return {
        "host": name,
        "version": version,
        "connections": 2,
        "tools": sorted(SCOPES),
        "projection": True,
        "finding": True,
        "denied": DENIED,
        "revoked": True,
    }


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assets", type=Path)
    args = parser.parse_args()
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[2], text=True
    ).strip()
    check(re.fullmatch("[a-f0-9]{40}", revision), "Expected a committed checkout")
    for name in HOSTS:
        result = asyncio.run(qualify(name, args.assets.resolve(strict=True), revision))
        print(json.dumps(dict(fixture=True, revision=revision, **result)), flush=True)


if __name__ == "__main__":
    main()
