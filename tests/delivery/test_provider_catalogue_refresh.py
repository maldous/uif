import unittest

from uif.provider_catalogue_refresh import CatalogueRecord, ProviderCatalogueRefresh, TrustedQualification, qualification_fingerprint

def record(identity, metadata): return CatalogueRecord(identity, qualification_fingerprint(metadata))

class ProviderCatalogueRefreshTests(unittest.TestCase):
    def test_changed_capability_and_repeated_describe_preserve_pending(self):
        old = record("openrouter/free", {"version": "1", "input": ["text"]})
        refresh = ProviderCatalogueRefresh("openrouter", 100, (TrustedQualification(old.identity, old.fingerprint, "receipt-a", 0),))
        changed, added = record(old.identity, {"version": "2", "input": ["text", "image"]}), record("openrouter/new", {"version": "1"})
        first = refresh.observe((changed, added), now=1)
        self.assertEqual([(row.identity, row.reason) for row in first.requalify], [(changed.identity, "changed"), (added.identity, "added")])
        adapter = refresh.metadata_adapter("openrouter-catalogue", None, clock=lambda: 2)
        same = adapter.describe((added, changed), now=2)["catalogue_delta"]
        self.assertEqual(same.unchanged, (changed, added))
        self.assertEqual(same.requalify, first.requalify)

    def test_expired_removed_partial_and_error_latch_last_good(self):
        first, second = record("backend/one", {"revision": "1"}), record("backend/two", {"revision": "1"})
        refresh = ProviderCatalogueRefresh("backend", 10, (TrustedQualification(first.identity, first.fingerprint, "receipt-one", 0),))
        observed = refresh.observe((first, second), now=10)
        self.assertEqual([(row.identity, row.reason) for row in observed.requalify], [(first.identity, "expired"), (second.identity, "added")])
        latched = refresh.observe(None, now=11)
        self.assertEqual((latched.refresh_state, latched.records, latched.removed), ("latched", (first, second), ()))
        removed = refresh.observe((second,), now=12)
        self.assertEqual(removed.removed, (first,))
        self.assertEqual(removed.requalify, (observed.requalify[1],))

    def test_status_computes_expiry_without_scheduling(self):
        item = record("provider/model", {"revision": "one"})
        refresh = ProviderCatalogueRefresh("provider", 10, (TrustedQualification(item.identity, item.fingerprint, "receipt", 0),))
        status = refresh.status(now=10)
        self.assertEqual(status.expired, (item,))
        self.assertEqual(status.requalify, ())
        self.assertEqual(refresh.status(now=11).requalify, ())

    def test_qualification_receipt_clears_pending_then_expires_again(self):
        item = record("provider/model", {"revision": "one"})
        refresh = ProviderCatalogueRefresh("provider", 10)
        candidate = refresh.observe((item,), now=1).requalify[0]
        receipt = TrustedQualification(item.identity, item.fingerprint, "receipt", 2)
        refresh.acknowledge((receipt,), now=2)
        stable = refresh.observe((item,), now=3)
        self.assertEqual((stable.trusted, stable.requalify), ((receipt,), ()))
        expired = refresh.observe((item,), now=12)
        self.assertEqual([(row.identity, row.reason) for row in expired.requalify], [(item.identity, "expired")])

    def test_mismatched_or_future_receipt_preserves_pending_and_trust(self):
        item = record("provider/model", {"revision": "one"})
        refresh = ProviderCatalogueRefresh("provider", 10)
        pending = refresh.observe((item,), now=1).requalify
        for receipt in (
            TrustedQualification(item.identity, "f" * 64, "receipt", 1),
            TrustedQualification(item.identity, item.fingerprint, "receipt", 2),
        ):
            with self.subTest(receipt=receipt):
                with self.assertRaises(ValueError):
                    refresh.acknowledge((receipt,), now=1)
        valid = TrustedQualification(item.identity, item.fingerprint, "receipt", 1)
        with self.assertRaises(ValueError):
            refresh.acknowledge((valid, valid), now=1)
        self.assertEqual((refresh.status(now=1).trusted, refresh.status(now=1).requalify), ((), pending))

    def test_metadata_adapter_is_diagnostic_only_and_invalid_update_never_removes(self):
        item = record("provider/model", {"revision": "one"})
        refresh = ProviderCatalogueRefresh("provider", 60)
        refresh.observe((item,), now=1)
        adapter = refresh.metadata_adapter("provider-catalogue", None, clock=lambda: 1)
        row = adapter.describe(None, now=1)
        self.assertEqual((row["metadata_state"], row["dispatch_hold"]), ("catalogue-status", "metadata-only-catalogue-refresh"))
        with self.assertRaises(ValueError): refresh.observe((CatalogueRecord(item.identity, "bad"),), now=2)
        self.assertEqual(refresh.observe(None, now=3).records, (item,))


class ProviderCatalogueRefreshAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_reader_ingests_once_describe_is_read_only(self):
        item = record("provider/model", {"revision": "one"})
        refresh = ProviderCatalogueRefresh("provider", 60)
        calls = []
        async def read():
            calls.append("read")
            return (item,)
        adapter = refresh.metadata_adapter("provider-catalogue", read, clock=lambda: 1)
        self.assertEqual(await adapter.read(), (item,))
        first = adapter.describe(None, now=1)["catalogue_delta"]
        second = adapter.describe(None, now=2)["catalogue_delta"]
        self.assertEqual(calls, ["read"])
        self.assertEqual(first.requalify, second.requalify)
