"""Search the reviewed Git blobs of one current instruction catalogue."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def search(root, query):
    if not query.strip():
        raise ValueError('empty query')
    catalog = Path(__file__).with_name('catalog.py')
    data = json.loads(subprocess.check_output([sys.executable, catalog, root, 'export']))
    docs = {row['path']: row for row in data['documents']}
    matches = []
    revision = data['revision']
    for path, row in docs.items():
        body = subprocess.check_output(['git', '-C', root, 'show', revision + ':' + path])
        if hashlib.sha256(body).hexdigest() != row['sha256']:
            raise ValueError('unverified document')
        if row['kind'] == 'instructions':
            continue
        for number, line in enumerate(body.decode().splitlines(), 1):
            if query.casefold() in line.casefold():
                matches.append(dict(**row, line=number, excerpt=line[:240]))
                break
    if subprocess.check_output(['git', '-C', root, 'rev-parse', 'HEAD']).decode().strip() != revision:
        raise ValueError('search revision changed')
    return dict(repository=data['repository'], revision=revision,
                read_first=docs['AGENTS.md'], boundary=data['boundary'], matches=matches[:5])


if __name__ == '__main__':
    print(json.dumps(search(*sys.argv[1:]), indent=2))
