"""Return the applicable entrypoint separately from ranked documentation hits."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    root, query = sys.argv[1:]
    helper = Path.home() / '.agents/skills/repository-docs-review/scripts/docs_index.py'
    catalog = Path(__file__).with_name('catalog.py')
    data = json.loads(subprocess.check_output([sys.executable, catalog, root, 'export']))
    docs = {row['path']: row for row in data['documents']}
    with tempfile.TemporaryDirectory(prefix='uif-docs-') as cache:
        args = ['--repo', root, '--revision', data['revision'], '--cache-dir', cache]
        for path in docs:
            args.extend(['--scope', path])
        subprocess.check_output([sys.executable, helper, 'index', *args])
        result = json.loads(subprocess.check_output(
            [sys.executable, helper, 'search', *args, '--limit', '6', '--', query]))
    if result['revision'] != data['revision']:
        raise ValueError('search revision changed')
    matches = []
    for hit in result['result']:
        row = docs[hit['path']]
        if row['sha256'] != hit['sha256']:
            raise ValueError('unverified hit')
        if row['kind'] != 'instructions':
            matches.append({**hit, 'kind': row['kind'], 'status': row['status']})
    print(json.dumps(dict(repository=data['repository'], revision=data['revision'],
                          read_first=docs['AGENTS.md'], boundary=data['boundary'],
                          matches=matches[:5]), indent=2))


if __name__ == '__main__':
    main()
