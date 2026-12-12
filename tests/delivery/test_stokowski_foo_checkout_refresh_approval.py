from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from uif.effect_authority import SourcePin
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from uif.stokowski_cloudflare.ordinary_foo_native_host_binding import _record_name
from uif.stokowski_cloudflare.ordinary_standing_source import SourceAuthority
from uif.stokowski_foo_checkout_export import FooCheckoutExport
from uif.stokowski_foo_checkout_refresh_approval import bind_foo_checkout_refresh_approval
from uif.stokowski_foo_refill import ReleasedPublication


class CheckoutApproval(IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.sources = self.root / "sources"
        self.approvals = self.root / "approvals"
        self.sources.mkdir()
        self.approvals.mkdir()
        self.repository = "maldous/uif"
        self.prior = SourcePin(self.repository, "develop", "a"*40, "a"*40, "b"*40)
        self.tip = SourcePin(self.repository, "develop", "c"*40, "c"*40, "d"*40)
        self.witness = ReleasedPublication("UIF", self.repository, "3"*64, "4"*64, "a"*40)
        self.bundle = b"test bundle\n\x00"
        self.bundle_sha = sha256(self.bundle).hexdigest()
        self.selected = self.sources / "UIF.json"
        self.prior_bundle = self.root / "old.bundle"
        self.predecessor = {"schema": "uif.ordinary-standing-source/1", "project": "UIF",
                            "source": asdict(self.prior)}
        self.selected.write_bytes(wire(self.predecessor))
        (self.sources / _record_name(self.prior)).write_bytes(wire({"source": asdict(self.prior),
            "current_develop": self.prior.base, "project_root": "/enrolled/checkout",
            "bundle": str(self.prior_bundle), "bundle_sha256": "f"*64}))
        self.read_checkout = AsyncMock(return_value=FooCheckoutExport(self.tip, self.bundle, self.bundle_sha))
        self.observe_release = AsyncMock(return_value=self.witness)
        self.approval_path = self.approvals / ("approved-" + self.witness.operation + ".json")

    def bind(self):
        def read(path):
            return json.loads(path.read_bytes())
        def read_approval(_operation):
            return read(self.approval_path) if self.approval_path.exists() else None
        def retain(root, name, data):
            try:
                with (root / name).open("xb") as stream:
                    stream.write(data)
            except FileExistsError:
                pass
        def independently_read(source):
            self.assertFalse(self.approval_path.exists())
            row = read(self.sources / _record_name(source))
            self.assertEqual(row["project_root"], "/enrolled/checkout")
            bundle = Path(row["bundle"])
            self.assertEqual(bundle.read_bytes(), self.bundle)
            return CurrentOrdinarySource(source, source.base, bundle, row["bundle_sha256"])
        from unittest.mock import patch
        module = "uif.stokowski_foo_checkout_refresh_approval"
        self.enterContext(patch(module + ".protected_record", side_effect=read))
        self.enterContext(patch(module + "._retain", side_effect=retain))
        return bind_foo_checkout_refresh_approval(installation="5"*64, source_root=self.sources,
            approval_root=self.approvals, authority=SourceAuthority(self.repository),
            read_approval=read_approval, read_checkout=self.read_checkout,
            observe_release=self.observe_release, observe_source=independently_read)

    async def test_exact_source_durable_before_approval_and_original_reused(self):
        prepare = self.bind()
        await prepare(self.witness)
        await prepare(self.witness)
        row = json.loads(self.approval_path.read_bytes())
        self.assertEqual((row["predecessor_sha256"], row["source"]),
                         (digest(self.predecessor), asdict(self.tip)))
        self.assertEqual(json.loads(self.selected.read_bytes()), self.predecessor)
        self.read_checkout.assert_awaited_once_with(self.witness)

    async def test_changed_release_leaves_source_unapproved(self):
        prepare = self.bind()
        self.observe_release.return_value = None
        with self.assertRaisesRegex(Hold, "checkout_readback"):
            await prepare(self.witness)
        self.assertFalse(self.approval_path.exists())
        self.assertEqual(json.loads(self.selected.read_bytes()), self.predecessor)
