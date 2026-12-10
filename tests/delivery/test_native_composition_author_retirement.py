"""Optional archive reader forwards only an actually verified current object."""
from contextvars import ContextVar
from dataclasses import replace
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, Mock
from uif.handoff_store import Hold
from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_cloudflare.remote_authority import RemoteAuthority
from uif.stokowski_writable_author_runtime import WritableAuthorRuntime
import test_stokowski_writable_author_runtime as fixture


class AuthorRetirementForwardingTests(TestCase):
    def setUp(self):
        source = fixture.WritableAuthorRuntimeTest(); source.setUp()
        self.addCleanup(source.doCleanups)
        self.claim = source.claim
        self.remote = object.__new__(RemoteAuthority)
        self.remote.identity = source.remote.identity
        self.remote.clock = source.remote.clock
        self.remote._verified_claim = ContextVar('retirement_verified_claim', default=self.claim)
        self.native = NativeComposition(self.remote, '/unused')
        self.runtime = WritableAuthorRuntime(Mock(), AsyncMock(), Mock(), Mock())

    def mount(self, reader=None):
        # Compatible with both the existing six-port runtime and the separately
        # qualified seventh optional field supplied by its owning implementation.
        if reader is not None:
            object.__setattr__(self.runtime, 'read_author_retirement', reader)
        self.native.install_writable_author_runtime(self.runtime)

    def test_existing_composition_without_runtime_or_optional_reader_stays_absent(self):
        self.assertIsNone(self.native.read_author_retirement(self.claim))
        self.mount()
        self.assertIsNone(self.native.read_author_retirement(self.claim))
        self.runtime.resolve_author_admission.assert_not_called()
        self.runtime.observe_no_start_baseline.assert_not_called()

    def test_enrolled_sync_reader_receives_exact_verified_claim_and_preserves_result(self):
        original = {'schema': 'fixture-closed-prior-original', 'provider_outcome': 'unknown'}
        reader = Mock(return_value=original); self.mount(reader)
        self.assertIs(self.native.read_author_retirement(self.claim), original)
        reader.assert_called_once_with(self.claim)

    def test_equal_stale_or_expired_claim_does_not_reach_archive_reader(self):
        reader = Mock(); self.mount(reader)
        self.assertIsNone(self.native.read_author_retirement(replace(self.claim)))
        self.assertIsNone(self.native.read_author_retirement(None))
        expired = replace(self.claim, lease=replace(self.claim.lease,
            expires_at=int(self.remote.clock().timestamp())))
        self.remote._verified_claim.set(expired)
        self.assertIsNone(self.native.read_author_retirement(expired))
        reader.assert_not_called()

    def test_async_optional_port_is_rejected_at_registration(self):
        with self.assertRaises(Hold): self.mount(AsyncMock())
        self.assertIsNone(self.native._writable_author_runtime)
