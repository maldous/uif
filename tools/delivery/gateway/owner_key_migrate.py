#!/usr/bin/env python3
"""Copy one exact collected literal export into existing owner custody; no activation."""
import fcntl
import os
from pathlib import Path
import re
import shlex
import stat
import sys

import owner_key_entry as entry

# Explicitly named collection variables; never inspect an arbitrary caller name.
EXPORTS = {"xkiro": "XKIRO_KEY", "requesty": "REQUESTY_KEY", "groq": "GROQ_FREE_KEY",
           "zai": "ZAI_FREE_KEY", "bazaarlink": "BAZAAR_KEY",
           "zro": "ZRO_KEY", "septor": "SEPTOR_KEY", "gemini": "GOOGLE_AI_STUDIO_KEY"}
BASHRC = Path('/home/user/.bashrc')


def copy_literal(source, root, provider):
    if provider not in EXPORTS:
        raise ValueError('unreviewed provider')
    entry.checked_target(root, provider)
    name = EXPORTS[provider]
    exact = f'export {name}='
    assignment = re.compile(r'^\s*(?:export\s+)?' + re.escape(name) + r'\s*=')
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'r', encoding='utf-8', newline='') as file:
        fcntl.flock(file.fileno(), fcntl.LOCK_SH)
        info = os.fstat(file.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
                or info.st_size > 1024 * 1024 or source.resolve() != source):
            raise ValueError('source outside owner-only metadata scope')
        key = None
        # Exactly the canonical line emitted by the collection service.  This
        # is literal parsing, not shell execution, expansion or env export.
        for line in file:
            if not assignment.match(line):
                continue
            if key is not None or not line.startswith(exact) or not line.endswith('\n'):
                raise ValueError('ambiguous source literal')
            literal = line[len(exact):-1]
            values = shlex.split(literal, comments=False, posix=True)
            if len(values) != 1 or shlex.quote(values[0]) != literal:
                raise ValueError('not a canonical source literal')
            key = values[0]
        if key is None:
            raise ValueError('collected source literal absent')
        after = source.lstat()
        if (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns) != (
                info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns):
            raise ValueError('original source changed')
        # Existing O_EXCL writer never replaces an original, or activates a route.
        return entry.write_new(root, provider, key)


def main():
    if (len(sys.argv) != 2 or sys.argv[1] not in EXPORTS or os.geteuid() != 1000
            or Path.home() != Path('/home/user') or os.environ.get('PYTHONINSPECT')):
        raise SystemExit('Run with one reviewed provider in the existing owner account; no key arguments.')
    try:
        file = copy_literal(BASHRC, entry.ROOT, sys.argv[1])
        print(f'Owner-only credential retained at {file}; no activation. Original export retained.')
    except (OSError, ValueError, RuntimeError):
        # No underlying exception, key, line, source content or trace is emitted.
        raise SystemExit('Owner-only copy stopped; reconcile original before retry. No activation.') from None


if __name__ == '__main__':
    main()
