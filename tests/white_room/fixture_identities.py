"""Synthetic enrollment data shared by white-room fixtures."""

from uuid import uuid4

REPOSITORY = 'fixture/recovery-source'
OTHER_REPOSITORY = 'fixture/other-source'
PREFIX = 'TEST' + uuid4().hex[:8].upper()
OTHER_PREFIX = 'TEST' + uuid4().hex[:8].upper()


def issue_key(number, prefix=PREFIX):
    return f'{prefix}-{number}'


MAIN_KEY = issue_key(1)
BLOCKER_KEY = issue_key(2)
OTHER_KEY = issue_key(3)
CROSS_TEAM_KEY = issue_key(1, OTHER_PREFIX)
