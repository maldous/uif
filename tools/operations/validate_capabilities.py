"""Exercise the private input checks through a temporary app-server and isolated UIF."""

import argparse
import asyncio
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import desktop_acceptance as desktop
from qualify import isolated

from uif.ops_auth import ADMIN_OPERATIONS
from uif.ops_validation import CHECKS, PLACEHOLDER


def example(schema):
    digest = "b" * 64
    uid = str(uuid4())
    values = {
        "release_revision": "a" * 40,
        "archive_sha256": digest,
        "artifact_sha256": digest,
        "snapshot_sha256": digest,
        "segment": f"1-10-{digest}.jsonl.gz",
        "confirmation": PLACEHOLDER,
        "issue": uid,
        "operation": uid,
        "project": "example",
        "number": 1,
        "baseline_release": "a" * 40,
        "candidate_release": digest[:40],
        "head": "a" * 40,
        "base": "b" * 40,
        "path": "README.md",
    }
    return {
        key: values.get(key, field.get("minimum", field.get("enum", ["sample"])[0]))
        for key, field in schema["properties"].items()
        if key in schema.get("required", [])
    }


async def exercise(executable):
    with TemporaryDirectory() as folder:
        assets = Path(folder)
        (assets / "assets").mkdir()
        (assets / "index.html").write_text("<title>Isolated validation</title>")
        with isolated(assets, "a" * 40) as (_, port, _, _, _, auth):
            scopes = set(CHECKS)
            token = auth.issue_token(
                "isolated-validation", scopes, role="admin", ttl_seconds=300
            )
            try:
                async with desktop.connect(executable, port, token, scopes=scopes) as (
                    host,
                    version,
                ):
                    result = await host.request(
                        "mcpServerStatus/list",
                        threadId=host.thread,
                        serverName="operations",
                    )
                    tools = next(
                        s["tools"]
                        for s in result["result"]["data"]
                        if s["name"] == "operations"
                    )
                    passed = []
                    for name in sorted(scopes):
                        descriptor = tools[name]
                        annotations = descriptor["annotations"]
                        desktop.check(
                            annotations["readOnlyHint"] is True
                            and annotations["destructiveHint"] is False
                            and annotations["openWorldHint"] is False,
                            name,
                        )
                        args = example(descriptor["inputSchema"])
                        check = await host.read(name, **args)
                        desktop.check(
                            check["inputs_valid"]
                            and check["capability"] == CHECKS[name]
                            and not any(
                                check[k]
                                for k in ("authorized", "executed", "target_verified")
                            ),
                            name,
                        )
                        invalid = await host.call(name, **args, unexpected="reject")
                        desktop.check(invalid["result"].get("isError") is True, name)
                        passed.append(name)
                    for raw in sorted(set(CHECKS.values()) | ADMIN_OPERATIONS):
                        denied = await host.call(raw)
                        desktop.check(denied["result"].get("isError") is True, raw)
                    desktop.check(auth.revoke_token(token), "revocation")
                    denied = await host.call("validate_restart_uif")
                    desktop.check(
                        "error" in denied or denied["result"].get("isError"), "revoked"
                    )
                    return {
                        "version": version,
                        "checks": passed,
                        "malformed_denied": len(passed),
                        "raw_calls_denied": len(
                            set(CHECKS.values()) | ADMIN_OPERATIONS
                        ),
                        "revoked": True,
                        "live_effects": False,
                    }
            finally:
                if auth.machine(token):
                    auth.revoke_token(token)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", choices=desktop.HOSTS)
    args = parser.parse_args()
    print(json.dumps(asyncio.run(exercise(desktop.HOSTS[args.host]))))
