"""Owner declaration checks use no project-specific fixtures."""

import hashlib
from pathlib import Path
import runpy
import unittest


declaration = runpy.run_path(str(
    Path(__file__).resolve().parents[2] / "tools/delivery/document_edit.py"
))["declaration"]


class DocumentEditTest(unittest.TestCase):
    def check_edit(self, original, old, new, expected):
        digest = lambda data: hashlib.sha256(data).hexdigest()
        self.assertEqual(declaration(original, old, new),
                         f"Exact document v1: {digest(original)} {digest(expected)}")

    def test_imperative_payload_and_byte_preservation(self):
        prefix = "Résumé\r\n".encode()
        anchor = b"Next\r\n"
        payload = b"Verify the pressure gauge.\r\n"
        self.check_edit(prefix + anchor, anchor, payload + anchor, prefix + payload + anchor)

    def test_delete_without_final_newline(self):
        self.check_edit(b"one\ntwo", b"one\n", b"", b"two")

    def test_ambiguous_absent_or_unchanged(self):
        for old in (b"", b"aa", b"x", b"z"):
            with self.subTest(old=old), self.assertRaises(ValueError):
                declaration(b"aaax", old, b"x")

    def test_text_only(self):
        for invalid in (b"\xff", b"\x00"):
            for i in range(3):
                parts = [b"cat", b"a", b"u"]
                parts[i] = invalid
                with self.subTest(i=i, invalid=invalid), self.assertRaises(ValueError):
                    declaration(*parts)


class DocumentBoundaryTest(unittest.TestCase):
    def test_owner_launcher_publisher_agree_on_raw_document_bytes(self):
        from contextlib import chdir
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        root = Path(__file__).resolve().parents[2] / "tools/delivery"
        launcher = runpy.run_path(str(root / "local/opencode"))
        publisher = runpy.run_path(str(root / "protected-publisher/finish-document"))
        path = "field-guide/notes.md"
        before = b"Welcome\r\nNext\r\n"
        insertion = b"Verify the pressure gauge.\r\n"
        after = before.replace(b"Next", insertion + b"Next")
        marker = declaration(before, b"Next", insertion + b"Next")
        original, expected = marker.split()[-2:]
        description = ("Repository: orchard/notebook\nDelivery mode: implementation\n"
                       f"Requested tracked files: {path}\n{marker}\n\nReport to the editor.")
        authority = dict(public=True, ordinary_source=True, paths=[path],
                         description_sha256=hashlib.sha256(description.encode()).hexdigest(),
                         exact_document=f"v1:{original}:{expected}")
        guard = launcher["exact_document_guard"]
        git = launcher["git"]
        route = dict(source_authority=authority, editable_files=[path])
        with TemporaryDirectory() as tmp, chdir(tmp), patch.dict(guard.__globals__, ROUTE=route):
            git("init", "-q")
            Path(path).parent.mkdir()

            def tree(content):
                Path(path).write_bytes(content)
                git("add", "--", path)
                return git("write-tree")

            base = tree(before)
            for extra in (b"", b"Report to the editor.\r\n", b"Describe the changes.\r\n", b"\n"):
                candidate = tree(after + extra)
                def stage():
                    guard(Path.cwd(), base, candidate)

                def publish():
                    publisher["verify_exact_document"](
                        authority, description, launcher["git_bytes"], base, candidate, {path})

                for check in (stage, publish):
                    with self.subTest(check=check.__name__, extra=extra):
                        if extra:
                            with self.assertRaises(SystemExit):
                                check()
                        else:
                            check()
