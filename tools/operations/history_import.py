"""Import supplied journalctl JSONL data without launching journalctl."""

import argparse
import json
import sys
from pathlib import Path

from uif.ops_history import History


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history_directory", type=Path)
    args = parser.parse_args()
    history = History(args.history_directory)
    imported = ignored = 0
    try:
        while True:
            page = history.import_journalctl(sys.stdin.buffer)
            imported += page["imported"]
            ignored += page["ignored"]
            if not page["more"]:
                break
    except RuntimeError:
        parser.exit(
            2, "History storage reserve unavailable. Earlier pages remain committed.\n"
        )
    except ValueError:
        parser.exit(
            2,
            "Stopped at an oversized journalctl record. Earlier pages remain committed.\n",
        )
    print(json.dumps({"imported": imported, "ignored": ignored}))


if __name__ == "__main__":
    main()
