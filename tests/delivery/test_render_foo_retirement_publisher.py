from hashlib import sha256
from pathlib import Path
from unittest import TestCase

from render_foo_retirement_publisher import FENCE, INBOX, render
from uif.handoff_store import Hold, digest


def pins(members):
    return {name: sha256(raw).hexdigest() for name, raw in members.items()}


class RenderRetirementPublisherTest(TestCase):
    def setUp(self):
        entry = (b'sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))\n'
                 b'from uif.locally_selected import SELECTED\nraise RuntimeError()\n')
        installed = {
            'src/uif/__init__.py': b'',
            'src/uif/effect_authority.py': b'VALUE = 1\n',
            'src/uif/handoff_store.py': b'VALUE = 2\n',
            'src/uif/locally_selected.py': b'SELECTED = True\n',
            'src/uif/stokowski_cloudflare/__init__.py': b'',
            'src/uif/stokowski_cloudflare/ordinary_native_evidence_transport.py': b'VALUE = 6\n',
            'src/uif/stokowski_cloudflare/ordinary_owner_transport.py': b'VALUE = 3\n',
            'src/uif/stokowski_foo_admission_publication_transport.py': b'VALUE = 4\n',
            'src/uif/stokowski_foo_normal_owner_configuration.py': b'VALUE = 5\n',
            INBOX: b'FENCED = False\n',
        }
        updates = {INBOX: b'from .stokowski_foo_retirement_fence import VALUE\nFENCED = True\n', FENCE: b'VALUE = 3\n'}
        self.options = {
            'selected_entry_path': Path('/existing/shared/entry.py'),
            'successor_entry_path': Path('/new/publisher/entry.py'),
            'selected_entry': entry,
            'retained_entry': entry,
            'installed': installed,
            'installed_sha256': pins(installed),
            'incumbent_manifest_sha256': digest(pins({'entry.py': entry} | installed)),
            'reviewed_inbox_predecessor': installed[INBOX],
            'reviewed_successors': updates,
            'reviewed_successor_sha256': pins(updates),
        }

    def render(self, **overrides):
        return render(**(self.options | overrides))

    def test_preserves_entry_and_other_imports_in_detached_tree(self):
        release = self.render()
        entry = self.options['successor_entry_path']
        self.assertEqual(release.files[str(entry)], self.options['selected_entry'])
        self.assertEqual(release.files, {str(entry): self.options['selected_entry']} | {
            str(entry.parent / name): raw
            for name, raw in (self.options['installed'] | self.options['reviewed_successors']).items()})
        self.assertEqual(release.closure, pins(release.files))

    def test_refuses_entry_drift_or_incompatible_import_root(self):
        with self.assertRaisesRegex(Hold, 'publisher_entry'):
            self.render(selected_entry=b'import sys\n')
        with self.assertRaisesRegex(Hold, 'entry_import_root'):
            self.render(selected_entry=b'import sys\n', retained_entry=b'import sys\n')

    def test_refuses_unpinned_and_independently_unreviewed_input(self):
        changed = self.options['installed'] | {INBOX: b'VALUE = 5\n'}
        with self.assertRaisesRegex(Hold, 'installed_pin'):
            self.render(installed=changed)
        with self.assertRaisesRegex(Hold, 'incumbent_manifest'):
            self.render(installed=changed, installed_sha256=pins(changed))
        with self.assertRaisesRegex(Hold, 'reviewed_preimage'):
            self.render(installed=changed, installed_sha256=pins(changed),
                        incumbent_manifest_sha256=digest(pins({'entry.py': self.options['selected_entry']} | changed)))
        with self.assertRaisesRegex(Hold, 'successor_pin'):
            self.render(reviewed_successors={INBOX: b'FENCED = True\n', FENCE: b'VALUE = 9\n'})

    def test_requires_retained_whole_tree_and_direct_imports(self):
        for leaf in ('src/uif/locally_selected.py', 'src/uif/stokowski_foo_normal_owner_configuration.py',
                     'src/uif/stokowski_cloudflare/ordinary_native_evidence_transport.py',
                     'src/uif/stokowski_cloudflare/ordinary_owner_transport.py'):
            with self.subTest(leaf=leaf):
                subset = {name: raw for name, raw in self.options['installed'].items() if name != leaf}
                with self.assertRaisesRegex(Hold, 'incumbent_manifest'):
                    self.render(installed=subset, installed_sha256=pins(subset))
                with self.assertRaisesRegex(Hold, 'required_import'):
                    self.render(installed=subset, installed_sha256=pins(subset),
                                incumbent_manifest_sha256=digest(pins({'entry.py': self.options['selected_entry']} | subset)))

    def test_requires_relative_imports_of_reviewed_updates(self):
        updates = self.options['reviewed_successors'] | {FENCE: b'from .missing_local_module import VALUE\n'}
        with self.assertRaisesRegex(Hold, 'required_import'):
            self.render(reviewed_successors=updates, reviewed_successor_sha256=pins(updates))

    def test_refuses_shared_destination_and_nonpackage_files(self):
        with self.assertRaisesRegex(Hold, 'destination'):
            self.render(successor_entry_path=Path('/existing/shared/next/entry.py'))
        changed = self.options['installed'] | {'normal-owner.json': b'private records stay with the owner'}
        with self.assertRaisesRegex(Hold, 'installed_pin'):
            self.render(installed=changed, installed_sha256=pins(changed))
