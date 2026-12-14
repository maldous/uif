"""Build a single repository's instruction map. Never traverse sibling projects."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

UIF = Path(__file__).resolve().parents[3]
CONFIG = 'docs/agents/catalog.json'
MAP = 'docs/agents/index.md'


def git(root, *args):
    return subprocess.check_output(['git', '-C', root, *args]).decode().strip()


def load(path):
    return json.loads(path.read_text())


def require(ok, message):
    if not ok:
        raise ValueError(message)


def policy():
    directory = UIF / 'docs/agents'
    manifest = load(directory / 'uif-worker-policy.json')
    profiles = load(directory / 'environment-profiles.json')
    digest = hashlib.sha256((directory / 'uif-worker-policy.md').read_bytes()).hexdigest()
    require(digest == manifest['sha256'] and
            profiles['policy']['version'] == manifest['version'], 'policy drift')
    return manifest, profiles['logical_roles']


def collect(root):
    manifest, roles = policy()
    require((root / CONFIG).resolve() == root / CONFIG, 'indirect overlay')
    cfg = load(root / CONFIG)
    require(set(cfg) - {'current_decisions'} == {'schema', 'repository', 'role', 'policy', 'boundary', 'guides'},
            'unknown or missing overlay fields')
    require(isinstance(cfg['boundary'], str) and cfg['boundary'].strip()
            and '\n' not in cfg['boundary'], 'invalid boundary')
    repo = cfg['repository']
    role = cfg['role']
    origin = git(root, 'remote', 'get-url', 'origin').removesuffix('.git')
    require(origin in ('https://github.com/' + repo, 'git@github.com:' + repo)
            and repo in roles[role]['repository_binding'], 'repository mismatch')
    require(cfg['schema'] == 1 and cfg['policy'] == manifest['version'], 'version mismatch')
    paths = set(git(root, 'ls-files', '-z').strip('\0').split('\0'))
    rows = []
    seen = set()

    def add(key, path, kind, status):
        source = root / path
        require(path in paths and source.resolve() == source and source.is_file(),
                'missing or indirect tracked source ' + path)
        require(key not in seen and re.fullmatch('[a-z0-9-]+', key), 'duplicate or invalid ID')
        seen.add(key)
        body = source.read_text()
        title = next((s[2:].strip() for s in body.splitlines() if s.startswith('# ')), path)
        rows.append(dict(id=repo + '/' + key, path=path, title=title, kind=kind,
                         status=status, sha256=hashlib.sha256(source.read_bytes()).hexdigest()))

    add('instructions', 'AGENTS.md', 'instructions', 'read first')
    add('overview', 'README.md', 'reference', 'orientation')
    for key, path in cfg['guides'].items():
        require(path.startswith('docs/') and path.endswith('.md') and
                not path.startswith('docs/adr/') and
                not {'archive', 'archives', 'history', 'snapshots', 'examples', 'ledger'}
                .intersection(Path(path.lower()).parts)
                and path != MAP, 'invalid guide')
        add(key, path, 'reference', 'consult for scope')
    selected = cfg.get('current_decisions', [])
    require(isinstance(selected, list) and all(isinstance(i, str) and
            re.fullmatch(r'[0-9]{4}', i) for i in selected) and
            len(set(selected)) == len(selected), 'invalid current decision IDs')
    found = set()
    for path in sorted(paths):
        if re.fullmatch(r'docs/adr/[^/]+\.md', path):
            require((root / path).resolve() == root / path, 'indirect ADR')
            match = re.fullmatch(r'docs/adr/(\d{4})-[\w-]+\.md', path)
            if not match:
                require(path == 'docs/adr/README.md', 'unrecognised ADR ' + path)
                continue
            require(match[1] not in found, 'duplicate decision ' + match[1])
            found.add(match[1])
            if match[1] not in selected:
                continue
            body = (root / path).read_text()
            match_status = re.search(
                r'^(?:- )?(?:Status:|Proposed for )[^\n]*(?:\n(?![-#]|\s*$)[^\n]+)*',
                body, re.I | re.M)
            line = ' '.join(match_status[0].split()) if match_status else 'Status unresolved'
            require(re.match(r'^(?:- )?Status: (accepted|adopted|current|active)\b', line, re.I)
                    and not re.search(r'\b(superseded|proposed|candidate|withdrawn|deprecated|rejected)\b', line, re.I),
                    'decision needs current status ' + path)
            add('adr-' + match[1], path, 'decision', line.removeprefix('- '))
    require(not set(selected) - found, 'missing current decision')
    require(len({row['path'] for row in rows}) == len(rows), 'duplicate path')
    return cfg, rows


def render(cfg, rows):
    lines = ['# Instruction and decision index', '',
             f"Scope **{cfg['repository']}** · {cfg['role']} · UIF {cfg['policy']} when selected.",
             '', cfg['boundary'], '',
             'Read the root instructions and applicable nested instructions before acting.',
             'Current owners, holds and project checks remain in force. Use native Linear for live UIF work.',
             'Use the linked sources for scope, exceptions and approval requirements.',
             '', '## Start here', '']
    for row in rows:
        if row['kind'] == 'decision' and '## Current decisions' not in lines:
            lines.extend(['', '## Current decisions', ''])
        title = row['title'].replace('[', '(').replace(']', ')')
        lines.append(f"- [{title}](../../{row['path']}) — {row['status']}")
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    parser.add_argument('mode', choices=['write', 'check', 'export', 'brief'])
    args = parser.parse_args()
    root = args.root.resolve()
    cfg, rows = collect(root)
    target = root / MAP
    require(target.resolve() == target, 'indirect output')
    content = render(cfg, rows)
    if args.mode == 'write':
        target.write_text(content)
        return
    require(target.read_text() == content, 'stale instruction index')
    if args.mode == 'check':
        return
    require(not git(root, 'status', '--porcelain', '--untracked-files=normal'),
            'commit or reconcile changes before export')
    revision = git(root, 'rev-parse', 'HEAD')
    for path in [CONFIG, MAP] + [r['path'] for r in rows]:
        require(git(root, 'rev-parse', revision + ':' + path) ==
                git(root, 'hash-object', '--', path), 'unbound source ' + path)
    manifest, _ = policy()
    if args.mode == 'export':
        print(json.dumps(dict(**cfg, revision=revision, policy_sha256=manifest['sha256'],
                              documents=rows), indent=2))
    else:
        print('For authorised members of', cfg['repository'], 'only.')
        print('Verify current source and ownership in native Linear before changes.')
        print('Use the selected environment bundle. Verify policy SHA-256', manifest['sha256'])
        print('Preserve original operations, uncertain outcomes, project holds and control state.')
        print('If a required source is unavailable, report the gap before dependent work.')
        print(content.replace('](../../', f"](https://github.com/{cfg['repository']}/blob/{revision}/"))


if __name__ == '__main__':
    main()
