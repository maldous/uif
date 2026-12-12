"""Exercise retained canonical originals through the installed notice contract."""
from contextlib import ExitStack
from importlib import import_module
from pathlib import Path
import unittest
from unittest.mock import patch

import test_produce_foo_install_preparation as preparation
import test_stokowski_foo_install_notice as notices
from uif import stokowski_foo_install_notice as notice_owner
from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_foo_independent_probe_owner import ProbeOriginalLocator
from uif.stokowski_normal_delivery_transport import parse_continuation


class CanonicalExport(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.notice = notices.InstallNotice()
        self.notice.addCleanup = self.addCleanup
        self.notice.setUp()
        operation = self.notice.notice.locator.operation
        self.canonical = self.notice.root / f'canonical-{operation}.json'
        self.publication = self.notice.root / f'publish-{operation}.json'

    async def test_interruption_before_discovery_reconciles_exact_pair(self):
        publish = notice_owner._publish_private_original

        def interrupted(fd, name, raw, **kwargs):
            if name == self.publication.name:
                raise OSError('synthetic interruption before discovery')
            return publish(fd, name, raw, **kwargs)

        with patch.object(notice_owner, '_publish_private_original', side_effect=interrupted):
            with self.assertRaisesRegex(OSError, 'before discovery'):
                await self.notice.send()
        self.assertFalse(self.publication.exists())
        self.assertEqual(self.canonical.read_bytes(), wire(self.notice.original[2]))
        before = self.canonical.stat()
        reply = await self.notice.send()
        self.assertEqual(self.canonical.stat().st_ino, before.st_ino)
        self.assertEqual(before.st_mode & 0o777, 0o600)
        self.assertEqual(decode(reply)['input_sha256'], digest(decode(self.publication.read_bytes())))
        publication_inode = self.publication.stat().st_ino
        self.assertEqual(await self.notice.send(), reply)
        self.assertEqual(self.publication.stat().st_ino, publication_inode)
        self.assertEqual(set(self.notice.root.iterdir()), {self.canonical, self.publication})

    async def test_legacy_discovery_leaf_is_preserved_while_backfilling(self):
        await self.notice.send()
        self.canonical.unlink()
        before = self.publication.stat().st_ino
        original = self.publication.read_bytes()
        self.publication.write_bytes(b'incompatible previous discovery')
        with self.assertRaisesRegex(Hold, 'original_changed'):
            await self.notice.send()
        self.assertFalse(self.canonical.exists())
        self.assertEqual(self.publication.read_bytes(), b'incompatible previous discovery')
        self.publication.write_bytes(original)
        await self.notice.send()
        self.assertEqual(self.publication.stat().st_ino, before)
        self.assertEqual(self.publication.read_bytes(), original)
        self.assertEqual(self.canonical.read_bytes(), wire(self.notice.original[2]))

    async def test_changed_canonical_export_never_replaces_either_leaf(self):
        await self.notice.send()
        original = self.canonical.read_bytes()
        discovery = self.publication.read_bytes()
        proof, operation, canonical = self.notice.original
        changed = {**canonical, 'pr': {**canonical['pr'], 'mergeCommit': {'oid': 'b' * 40}}}
        self.notice.read.return_value = proof, operation, changed
        with self.assertRaisesRegex(Hold, 'original_changed'):
            await self.notice.send()
        self.assertEqual(self.canonical.read_bytes(), original)
        self.assertEqual(self.publication.read_bytes(), discovery)

    async def test_real_export_is_consumed_by_reviewed_preparation(self):
        fixture = preparation.ProductionPreparationTests()
        fixture.addCleanup = self.addCleanup
        fixture.setUp()
        profile = fixture.row['profile']
        expected = fixture.records.pop(fixture.publication_path)
        canonical = fixture.records.pop(Path(profile['canonical_path']))
        proof = parse_continuation(expected['continuation'])
        binding = proof.candidate.binding
        locator = ProbeOriginalLocator(fixture.operation, expected['continuation_sha256'])
        candidate = OrdinaryAdmissionCandidate('UIF', binding.issue_id, binding.scope_sha256)
        packet = notice_owner._request(notice_owner.FooInstallNotice(locator, candidate))
        self.notice.read.return_value = proof, locator.operation, canonical
        receive = notice_owner.bind_install_notice_receiver(
            input_root=self.notice.root, publisher_enrollment_sha256=profile['publisher_enrollment_sha256'],
            native_uid=1234, native_unit='native.service', installer_unit='installer.service',
            read_owner_original=self.notice.read)
        await receive(self.notice.server, packet)

        profile['input_root'] = str(self.notice.root)
        profile['canonical_path'] = str(self.canonical)
        self.assertEqual(self.publication.read_bytes(), wire(expected))
        self.assertEqual(self.canonical.read_bytes(), wire(canonical))
        self.assertEqual(profile['canonical_sha256'], digest(decode(self.canonical.read_bytes())))
        paths = {self.canonical, self.publication}

        def read_actual_then_fixture(fallback):
            def read(path, **kwargs):
                if path in paths:
                    return decode(path.read_bytes(), limit=notice_owner.LIMIT)
                return fallback(path, **kwargs)

            return read

        # The same actual receiver-produced bytes pass into the existing
        # typed producer and its separate, reviewed preparation consumer.
        with ExitStack() as stack:
            for name in (preparation.PRODUCER + 'protected_record',
                         preparation.CONSUMER + 'protected_record',
                         'uif.stokowski_foo_independent_probe_owner.protected_record'):
                module, member = name.rsplit('.', 1)
                target = import_module(module)
                fallback = getattr(target, member)
                stack.enter_context(patch.object(target, member, side_effect=read_actual_then_fixture(fallback)))
            fixture._round_trip()
