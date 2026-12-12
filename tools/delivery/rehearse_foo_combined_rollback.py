"""Offline model of file rollback for a single reviewed Foo release.

No service control or filesystem writes. A file-only rehearsal is not startup
or a protected installation receipt.
"""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Member:
    path: str
    before: str | None
    after: str | None


def _valid_pin(value):
    return value is None or (type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value))


def rollback_order(members, observed):
    """Return reverse order for the exact applied prefix, or reject drift.

    Pins must cover bytes and custody metadata. None represents verified
    absence, not an unreadable file. Unchanged inventory entries can be
    included as anchors and must still match.
    """
    members = tuple(members)
    if not members or any(type(x) is not Member or type(x.path) is not str
                          or not x.path.startswith('/') or '..' in x.path.split('/')
                          or not _valid_pin(x.before) or not _valid_pin(x.after)
                          for x in members):
        raise ValueError("invalid member inventory")
    names = {x.path for x in members}
    if len(names) != len(members) or names != observed.keys():
        raise ValueError("member inventory differs")
    pending = False
    applied = []
    for member in members:
        actual = observed[member.path]
        if actual == member.before:
            pending |= member.before != member.after
        elif member.before != member.after and actual == member.after and not pending:
            applied.append(member)
        else:
            raise ValueError("observed state is not an exact release prefix")
    return tuple(reversed(applied))


def rehearse(members):
    """Exercise every forward interruption and every interrupted reverse step."""
    members = tuple(members)
    before = {m.path: m.before for m in members}
    observed = dict(before)
    checked = 0
    for index in range(len(members) + 1):
        work = dict(observed)
        for m in tuple(rollback_order(members, work)):
            if rollback_order(members, work)[0] != m:
                raise ValueError("rollback continuation differs")
            work[m.path] = m.before
            checked += 1
        if work != before or rollback_order(members, work):
            raise ValueError("rollback did not restore the original")
        checked += 1
        if index < len(members):
            m = members[index]
            observed[m.path] = m.after
    return checked
