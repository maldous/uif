"""Bridge an isolated Python launcher into the actual authority fixture."""
from dataclasses import asdict
import json
import sys

from uif.handoff_store import Hold
from uif.morgan_claim import launch_journaled_claim


def exchange(path, body):
    print(json.dumps({"path": path, "body": json.loads(body)}), flush=True)
    response = json.loads(sys.stdin.readline())
    if response.get("lost"):
        raise OSError("fixture lost the reply")
    return response["reply"]


try:
    result = launch_journaled_claim(sys.argv[1], first=len(sys.argv) == 3, exchange=exchange)
except Hold as exc:
    print(json.dumps({"held": str(exc)}), flush=True)
else:
    print(json.dumps({"receipt": asdict(result)}), flush=True)
