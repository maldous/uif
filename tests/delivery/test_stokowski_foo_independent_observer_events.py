"""Event-driven accounting reply reads preserve unknown outcomes on peer loss."""
import unittest

from uif.handoff_store import Hold
from uif.stokowski_foo_independent_observers import _read_accounting_reply


class _Connection:
    def __init__(self, chunks):
        self.chunks = iter(chunks)

    def recv(self, _limit):
        item = next(self.chunks)
        if isinstance(item, BaseException):
            raise item
        return item


class IndependentObserverEventTests(unittest.TestCase):
    def test_reads_until_terminal_eof_without_a_clock_deadline(self):
        self.assertEqual(_read_accounting_reply(_Connection((b'{"ok":', b'true}', b''))), b'{"ok":true}')

    def test_empty_or_lost_peer_is_an_unknown(self):
        for chunks in ((b'',), (OSError('peer lost'),)):
            with self.subTest(chunks=chunks), self.assertRaisesRegex(Hold, 'snapshot_unavailable'):
                _read_accounting_reply(_Connection(chunks))
