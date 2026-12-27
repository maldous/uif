"""Prepare the owner declaration for one exact replacement without editing files."""

import argparse
import hashlib
from pathlib import Path


def declaration(original: bytes, old: bytes, new: bytes) -> str:
    """Bind the full original and expected UTF-8 document. Empty new means delete."""
    for value in (original, old, new):
        value.decode("utf-8")
        if b"\0" in value:
            raise ValueError("NUL in document edit")
    offset = original.find(old)
    # bytes.count misses overlapping matches, e.g. 'aa' inside 'aaa'.
    if not old or offset < 0 or original.find(old, offset + 1) >= 0:
        raise ValueError("the original range must occur exactly once")
    expected = original[:offset] + new + original[offset + len(old):]
    if expected == original:
        raise ValueError("no change")
    before = hashlib.sha256(original).hexdigest()
    after = hashlib.sha256(expected).hexdigest()
    return f"Exact document v1: {before} {after}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path, help="verified base document")
    parser.add_argument("old", type=Path, help="unique range to replace")
    parser.add_argument("new", type=Path, help="replacement bytes without workflow instructions")
    args = parser.parse_args()
    try:
        print(declaration(args.original.read_bytes(), args.old.read_bytes(), args.new.read_bytes()))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
