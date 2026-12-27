"""Typed adapter boundary for project-owned deferred preparation.

The watcher only accepts this shape after matching its immutable descriptor to
the private enrollment and route descriptor.  Projects own the callback and
must retain a generic deferred receipt before returning.
"""
from dataclasses import dataclass
from typing import Callable, Mapping

OWNER_HELD_SCHEMA = "receipt/deferred-owner-held-v1"


@dataclass(frozen=True)
class OwnerHeldPreparer:
    descriptor: Mapping[str, str]
    callback: Callable

    def prepare(self, binding, item, run, staged, *, native_root, receipt_root, expected_stage):
        return self.callback(binding, item, run, staged, native_root=native_root,
                             receipt_root=receipt_root, expected_stage=expected_stage)
