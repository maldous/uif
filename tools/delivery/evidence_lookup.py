"""Read exact receipt metadata from the operator's configured evidence scope."""
import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import re
import stat
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from uif.evidence_index import EvidenceIndex, Scope

LIMIT = 50


def lookup(keys):
    config = Path.home() / ".config/uif/evidence-lookup.json"
    fd = os.open(config, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, encoding="utf-8") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError
        settings = json.load(stream)
    roots = settings.pop("locator_roots", []) if isinstance(settings, dict) else None
    if (not isinstance(roots, list) or set(settings) != {"directory", "scope", "repository", "path_prefixes"}
            or not isinstance(settings["path_prefixes"], list)):
        raise ValueError
    scope = Scope(settings["scope"], settings["repository"], tuple(settings["path_prefixes"]), tuple(roots))
    index = EvidenceIndex(settings["directory"], (scope,))
    if "pr" in keys:
        number = keys.pop("pr")
        if len(scope.path_prefixes) != 1 or not re.fullmatch(r"[1-9][0-9]*", number):
            raise ValueError
        keys["receipt_key"] = f"{scope.path_prefixes[0]}/{number}.json"
    status, hits = index.lookup_with_status(scope.name, limit=LIMIT + 1, **keys)
    if status is None:
        raise ValueError
    state = "held" if status.state != "observed" else "hit" if hits else "miss"
    return dict(state=state, freshness=status.state, snapshot=status.snapshot,
                hits=[asdict(hit) for hit in hits[:LIMIT]], truncated=len(hits) > LIMIT)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Expected one or more distinct exact selectors. See --help.\n")


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    for key in ("issue", "issue-uuid", "sha256", "source-revision", "receipt-key", "original-locator"):
        parser.add_argument("--" + key, action="append")
    parser.add_argument("--pr", action="append", metavar="NUMBER",
                        help="publication receipt number in a single-prefix PR index")
    parser.add_argument("--run", dest="provenance", action="append", metavar="RUN_ID",
                        help="exact originating run in a scope that records run IDs as provenance")
    selectors = {k: v for k, v in vars(parser.parse_args()).items() if v}
    if "pr" in selectors and "receipt_key" in selectors:
        parser.error("conflicting receipt selectors")
    if not selectors or any(len(values) != 1 for values in selectors.values()):
        parser.error("invalid selectors")
    try:
        result = lookup({k: v[0] for k, v in selectors.items()})
    except (OSError, ValueError, TypeError, RecursionError):
        result = dict(state="unavailable", freshness=None, snapshot=None, hits=[], truncated=False)
    print(json.dumps(result, separators=(",", ":")))
    return 0 if result["state"] in ("hit", "miss") else 1


if __name__ == "__main__":
    sys.exit(main())
