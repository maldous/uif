from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from uif.handoff_store import Hold
from uif.stokowski_foo_successor_journal_inventory import (
    AuthenticatedSuccessorJournalRoot, bind_foo_successor_journal_inventory,
)


def pin(number):
    return f'{number:064x}'


class SuccessorJournalInventoryTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        names = ('control-decisions', 'control-writer', 'control-completions', 'native',
                 'native-source', 'publisher', 'admissions', 'plans', 'heads', 'stage')
        self.roots = {name: base / name for name in names}
        for root in self.roots.values():
            root.mkdir()
            (root / 'unknown-original').write_bytes(b'original')
        self.workspace = base / 'workspaces'
        self.marker = self.workspace / 'UIF-7/.git/uif-original-effects'
        self.marker.mkdir(parents=True)
        (self.marker / 'unmatched-marker').write_bytes(b'original marker')
        self.original = ((pin(1), pin(11), pin(21)),)
        self.additions = ()
        self.locked = True

    def bind(self):
        return bind_foo_successor_journal_inventory(
            project='UIF', roots=self.roots, workspace_root=self.workspace,
            read_original_inventory=lambda: self.original,
            read_authenticated_roots=lambda: self.additions,
            verify_installer_exclusion=lambda: self.locked)

    def addition(self, *, location='native'):
        relative = 'normal-1'
        target = self.marker if location == 'workspace-markers' else self.roots[location] / relative
        if location == 'workspace-markers':
            relative = 'UIF-7/.git/uif-original-effects'
        target.mkdir(exist_ok=True)
        (target / 'new').write_bytes(b'new')
        return AuthenticatedSuccessorJournalRoot('UIF', 'normal-1', pin(2), location, relative)

    def test_allows_only_authenticated_ui_fence_scoped_addition(self):
        read = self.bind()
        self.additions = (self.addition(),)
        rows = read()
        self.assertEqual(rows[0], self.original[0])
        self.assertEqual(rows[1][0], pin(2))

    def test_retains_unknown_originals_and_refuses_changes_or_unclassified_files(self):
        read = self.bind()
        self.additions = (self.addition(),)
        (self.roots['publisher'] / 'unclassified').write_bytes(b'x')
        with self.assertRaisesRegex(Hold, 'unclassified'):
            read()
        (self.roots['publisher'] / 'unclassified').unlink()
        (self.roots['native'] / 'unknown-original').write_bytes(b'changed')
        with self.assertRaisesRegex(Hold, 'original_changed'):
            read()

    def test_workspace_marker_form_and_authentication_are_required(self):
        read = self.bind()
        self.additions = (self.addition(location='workspace-markers'),)
        self.assertEqual(len(read()), 2)
        with self.assertRaisesRegex(Hold, 'marker_root'):
            AuthenticatedSuccessorJournalRoot('UIF', 'normal-2', pin(3), 'workspace-markers', 'UIF-7/elsewhere')
        self.additions = ()
        with self.assertRaisesRegex(Hold, 'unclassified'):
            read()

    def test_empty_additions_and_multiple_roots_per_fence_are_supported(self):
        read = self.bind()
        self.assertEqual(read(), self.original)
        first = self.addition(location='native')
        second = self.addition(location='publisher')
        self.additions = (first, AuthenticatedSuccessorJournalRoot(
            'UIF', first.operation_id, first.fence_sha256, second.location, second.relative_root))
        rows = read()
        self.assertEqual(len(rows), 2)

    def test_workspaces_without_markers_remain_distinct(self):
        empty = self.workspace/'UIF-8'
        empty.mkdir()
        (self.workspace/'UIF-9/.git').mkdir(parents=True)
        read = self.bind()
        self.assertEqual(read(), self.original)
        (self.workspace/'UIF-10').mkdir()
        with self.assertRaisesRegex(Hold,'unclassified'):
            read()

    def test_fences_cannot_share_a_journal_root(self):
        read = self.bind()
        first = self.addition()
        self.additions = (first, AuthenticatedSuccessorJournalRoot('UIF','normal-2',pin(3),
                            first.location,first.relative_root))
        with self.assertRaisesRegex(Hold,'overlap'):
            read()

    def test_single_published_file_never_admits_an_unrelated_sibling(self):
        read = self.bind()
        root = self.roots['publisher']
        (root / 'op.request').write_bytes(b'one')
        self.additions = (AuthenticatedSuccessorJournalRoot('UIF','op',pin(2),'publisher','op.request'),)
        self.assertEqual(len(read()),2)
        (root / 'different.published').write_bytes(b'two')
        with self.assertRaisesRegex(Hold,'unclassified'):
            read()
