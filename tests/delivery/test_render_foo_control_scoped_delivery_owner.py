from hashlib import sha256
import unittest
from unittest.mock import Mock, patch

from render_foo_control_scoped_delivery_owner import render
from uif.stokowski_foo_delivery_site import FooDeliveryPorts, FooGitPublisher
from uif.stokowski_native_terminal_settlement import ProtectedNativeTerminalPort


SOURCE = b'''def build_foo_delivery_ports(*, composition, orchestration, publication, release):
    return release
'''


class ControlScopedDeliveryOwner(unittest.TestCase):
    def test_real_factory_keeps_review_refill_and_receipt_lookup(self):
        ports = FooDeliveryPorts(reviewers=(object(),), reviewer_sources=(object(),),
            publisher=FooGitPublisher(object(), object(), object(), Mock()),
            terminal=ProtectedNativeTerminalPort('UIF', 'maldous/uif', Mock(), Mock()), refill=object())
        ns = {}
        exec(render(SOURCE, expected_sha256=sha256(SOURCE).hexdigest()), ns)
        result = ns['build_foo_delivery_ports'](composition=object(), orchestration=object(),
            publication=object(), release=ports)
        self.assertIs(result.reviewers, ports.reviewers)
        self.assertIs(result.reviewer_sources, ports.reviewer_sources)
        self.assertIs(result.refill, ports.refill)
        self.assertIs(result.terminal.read_original, ports.terminal.read_original)
        self.assertIsNot(result.terminal.submit, ports.terminal.submit)
        self.assertIs(result.publisher.execution, ports.publisher.execution)
        self.assertIsNot(result.publisher.transfer_custody, ports.publisher.transfer_custody)

    def test_render_does_not_execute_the_owner(self):
        source = b'raise AssertionError("executed")\n' + SOURCE
        result = render(source, expected_sha256=sha256(source).hexdigest())
        self.assertIn(b'AssertionError', result)

    def test_owner_source_must_be_pinned_and_unambiguous(self):
        with self.assertRaises(ValueError):
            render(SOURCE, expected_sha256='0' * 64)
        source = SOURCE * 2
        with self.assertRaises(ValueError):
            render(source, expected_sha256=sha256(source).hexdigest())

    def test_mount_refuses_bytes_changed_after_render(self):
        ns = {}
        exec(render(SOURCE, expected_sha256=sha256(SOURCE).hexdigest()), ns)
        with patch.dict(ns, {'_OWNER': SOURCE + b'\n'}), self.assertRaisesRegex(ValueError, 'changed'):
            ns['build_foo_delivery_ports'](composition=None, orchestration=None,
                publication=None, release=None)
