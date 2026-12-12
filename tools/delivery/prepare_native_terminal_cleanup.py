"""Prepare the pinned upstream cleanup behavior port; no install or execution."""
import argparse
import ast
from hashlib import sha256
import json
from pathlib import Path
import re

ROOT = Path(__file__).parent
LIMIT = 1024 * 1024


def digest(raw):
    return sha256(raw).hexdigest()


def prepare(sources):
    manifest = json.loads((ROOT / 'stokowski-terminal-cleanup.json').read_bytes())
    patch = (ROOT / 'stokowski-terminal-cleanup.patch').read_bytes()
    if digest(patch) != manifest['patch_sha256'] or set(sources) != set(manifest['files']):
        raise ValueError('Pinned cleanup closure differs')
    for name, raw in sources.items():
        if (type(raw) is not bytes or len(raw) > LIMIT
                or digest(raw) != manifest['files'][name]['before_sha256']):
            raise ValueError('Exact original Core source required: ' + name)
    lines = patch.decode().splitlines(keepends=True)
    outputs, position = {}, 0
    while position < len(lines):
        header = lines[position]
        match = re.fullmatch(r'--- a/stokowski/([a-z_]+\.py)\n', header)
        if match is None:
            raise ValueError('Unknown cleanup patch target')
        name = match[1]
        if name not in sources or name in outputs or lines[position + 1] != '+++ b/stokowski/' + name + '\n':
            raise ValueError('Duplicate or unbounded cleanup patch target')
        position += 2
        original = sources[name].decode().splitlines(keepends=True)
        cursor, result = 0, []
        while position < len(lines) and lines[position].startswith('@@ '):
            hunk = re.fullmatch(r'@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@.*\n', lines[position])
            if hunk is None:
                raise ValueError('Malformed cleanup hunk')
            start = int(hunk[1]) - 1
            if start < cursor:
                raise ValueError('Overlapping cleanup hunk')
            position += 1
            old, new = [], []
            while position < len(lines) and not lines[position].startswith(('@@ ', '--- ')):
                # Unified diffs may omit the space on blank context lines.
                row = ' \n' if lines[position] == '\n' else lines[position]
                if row[:1] not in (' ', '+', '-'):
                    raise ValueError('Unknown cleanup hunk content')
                if row[0] in (' ', '-'):
                    old.append(row[1:])
                if row[0] in (' ', '+'):
                    new.append(row[1:])
                position += 1
            if (len(old) != int(hunk[2] or 1) or len(new) != int(hunk[4] or 1)
                    or original[start:start + len(old)] != old):
                raise ValueError('Cleanup hunk preimage differs')
            result.extend(original[cursor:start]); result.extend(new)
            cursor = start + len(old)
        result.extend(original[cursor:])
        output = ''.join(result).encode()
        if len(output) > LIMIT or digest(output) != manifest['files'][name]['after_sha256']:
            raise ValueError('Cleanup postimage differs')
        ast.parse(output)
        outputs[name] = output
    if set(outputs) != set(sources):
        raise ValueError('Incomplete cleanup closure')
    return outputs, manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-directory', type=Path, required=True)
    parser.add_argument('--output-directory', type=Path)
    args = parser.parse_args()
    names = ('orchestrator.py', 'workspace.py', 'runner.py')
    before = {}
    for name in names:
        path = args.source_directory / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > LIMIT:
            raise ValueError('Bounded regular original source required')
        before[name] = path.read_bytes()
    after, manifest = prepare(before)
    if args.output_directory is not None:
        if (args.output_directory.resolve().is_relative_to(args.source_directory.resolve())
                or args.output_directory.exists()):
            raise ValueError('Separate new output directory required')
        args.output_directory.mkdir(mode=0o700, parents=True)
        for name, raw in after.items():
            with (args.output_directory / name).open('xb') as stream:
                stream.write(raw)
    print(json.dumps({'source_prepared': True, 'installed': False,
        'runtime_verified': False, 'files': manifest['files']}, sort_keys=True))


if __name__ == '__main__':
    main()
