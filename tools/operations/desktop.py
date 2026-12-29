"""Run an offline MCP round trip with an installed Codex host and a fixture token."""

import json
import os
from pathlib import Path
import select
import subprocess
from tempfile import TemporaryDirectory
import time


def qualify(host, port, token, release):
    with TemporaryDirectory() as temporary:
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
            "UIF_QUALIFICATION": token,
            "LANG": "C.UTF-8",
        }
        version = subprocess.check_output(
            [host, "--version"], cwd=home, env=env, text=True
        ).strip()
        with subprocess.Popen(
            [host, "app-server"],
            cwd=home,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
        ) as client:
            pending = bytearray()

            def request(method, params, number=None):
                data = dict(method=method, params=params)
                if number is not None:
                    data["id"] = number
                client.stdin.write(json.dumps(data).encode() + b"\n")
                if number is None:
                    return
                end = time.monotonic() + 35
                while time.monotonic() < end:
                    if b"\n" not in pending:
                        if not select.select([client.stdout], [], [], 1)[0]:
                            continue
                        part = os.read(client.stdout.fileno(), 65536)
                        if not part or len(pending) > 8000000:
                            raise RuntimeError("Host ended or exceeded reply bound")
                        pending.extend(part)
                        continue
                    line, _, tail = pending.partition(b"\n")
                    pending[:] = tail
                    response = json.loads(line)
                    if response.get("id") == number:
                        if "error" in response:
                            raise RuntimeError((method, response["error"].get("code")))
                        return response["result"]
                raise TimeoutError(method)

            try:
                request(
                    "initialize",
                    dict(
                        clientInfo=dict(
                            name="ops_check", title="Operations", version="1"
                        ),
                        capabilities=dict(experimentalApi=True),
                    ),
                    1,
                )
                request("initialized", {})
                thread = request(
                    "thread/start",
                    dict(
                        ephemeral=True,
                        cwd=temporary,
                        sandbox="read-only",
                        approvalPolicy="never",
                    ),
                    2,
                )["thread"]["id"]
                listing = request(
                    "mcpServerStatus/list",
                    dict(threadId=thread, serverName="operations"),
                    3,
                )
                tools = next(
                    (s["tools"] for s in listing["data"] if s["name"] == "operations"),
                    {},
                )
                if set(tools) != {"get_system_status"}:
                    raise RuntimeError(("Unexpected tool scope", list(tools)))

                def call(name, n):
                    return request(
                        "mcpServer/tool/call",
                        dict(
                            threadId=thread,
                            server="operations",
                            tool=name,
                            arguments={},
                        ),
                        n,
                    )

                response = call("get_system_status", 4)
                if response.get("isError"):
                    raise RuntimeError("Read failed")
                result = response.get("structuredContent") or json.loads(
                    response["content"][0]["text"]
                )
                if result.get("release") != release or result.get("scans") != 7:
                    raise RuntimeError("Host result differs from source")
                denied = call("restart_uif", 5)
                if not denied.get("isError") or "outside the machine token" not in str(
                    denied.get("content")
                ):
                    raise RuntimeError("Privileged command reachable")
                return dict(host=version, tools=list(tools), fidelity=True, denied=True)
            finally:
                client.stdin.close()
                try:
                    client.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    client.kill()
