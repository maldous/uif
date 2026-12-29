"""Check source-relative links in the tracked instructions and documentation."""

import argparse
from pathlib import Path
import re
import subprocess
from urllib.parse import unquote, urlsplit


LINK = re.compile(r"\]\((?P<target><[^>]+>|[^\s)]+)")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")


def markdown_lines(path):
    fence = None
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        marker = FENCE.match(line)
        if marker:
            delimiter = marker.group(1)
            if fence is None:
                fence = delimiter
            elif delimiter.startswith(fence) and not line[marker.end():].strip():
                fence = None
        elif fence is None:
            yield number, line


def anchors(path):
    used = set()
    for _, line in markdown_lines(path):
        heading = HEADING.match(line)
        if heading:
            label = heading.group(1)
            slug = re.sub(r"[^\w\s-]", "", label.lower()).replace(" ", "-")
            distinct = slug
            index = 1
            while distinct in used:
                distinct = f"{slug}-{index}"
                index += 1
            used.add(distinct)
        used.update(re.findall(r"""\b(?:id|name)=["']([^"']+)["']""", line))
    return used


def check(root):
    tracked = subprocess.check_output(
        ["git", "-C", str(root), "ls-files", "-z"], text=True
    ).rstrip("\0").split("\0")
    tracked = {root / name for name in tracked}
    broken = []
    for source in sorted(tracked):
        name = source.relative_to(root).as_posix()
        if source.suffix != ".md" or not source.is_file() or not (
            name in {"AGENTS.md", "README.md"}
            or name.startswith(("docs/", ".agents/", "tools/agents/docs/"))
        ):
            continue
        for number, line in markdown_lines(source):
            for link in LINK.finditer(line):
                raw = link.group("target").removeprefix("<").removesuffix(">")
                url = urlsplit(raw)
                if url.scheme or url.netloc:
                    continue
                target = (source.parent / unquote(url.path)).resolve() if url.path else source
                valid = target in tracked and target.is_file()
                if target.is_dir():
                    valid = any(path.is_relative_to(target) for path in tracked)
                if valid and url.fragment and target.suffix == ".md":
                    valid = unquote(url.fragment) in anchors(target)
                if not valid:
                    broken.append(f"{name}:{number}: broken local link {raw}")
    return broken


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    args = parser.parse_args()
    broken = check(args.checkout.resolve())
    if broken:
        raise SystemExit("\n".join(broken))


if __name__ == "__main__":
    main()
