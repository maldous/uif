from hashlib import sha256
from pathlib import Path
import runpy
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
RENDER = runpy.run_path(str(ROOT / "tools/delivery/render_foo_author_owner.py"))["render"]
SOURCE = b'''def build_enrolled_author_senders(**context):
    return {"senders": (context["composition"],)}
'''


class AuthorOwnerRenderTest(TestCase):
    def args(self):
        return dict(sender_owner_sha256=sha256(SOURCE).hexdigest(), policy_sha256="a" * 64,
                    installation_sha256="b" * 64, policy_path=Path("/etc/uif/author.json"),
                    admission_root=Path("/var/lib/native/author-admissions"),
                    workspace_root=Path("/var/lib/native/uif"),
                    journal_root=Path("/var/lib/native/journal"),
                    source_records=Path("/var/lib/native/source-records"))

    def test_generated_factory_joins_actual_attempt_readers_only_on_invocation(self):
        args = self.args()
        source = RENDER(SOURCE, **args)
        self.assertEqual(source, RENDER(SOURCE, **args))
        with patch("uif.stokowski_foo_author_owner_site.build_foo_author_attempt_inputs") as build, \
             patch("uif.stokowski_cloudflare.ordinary_foo_native_host_binding._source_reader") as reader, \
             patch("uif.stokowski_foo_author_owner_site.bind_retained_author_source_reader") as retained:
            site = {}
            exec(compile(source, "<test protected owner>", "exec"), site)
            build.assert_not_called()
            reader.assert_not_called()
            self.assertIs(site["build_enrolled_author_inputs"](
                composition="enrolled-owner", orchestration=None, publication=None), build.return_value)
        args.pop("sender_owner_sha256")
        records = args.pop("source_records")
        reader.assert_called_once_with(records)
        retained.assert_called_once_with(records)
        build.assert_called_once_with(**args, native_uid=1000,
            observe_source=reader.return_value, observe_retained_source=retained.return_value,
            senders=("enrolled-owner",))

    def test_changed_source_or_async_factory_never_renders(self):
        args = self.args()
        with self.assertRaises(ValueError):
            RENDER(SOURCE + b"\n", **args)
        changed = SOURCE.replace(b"def ", b"async def ")
        with self.assertRaises(ValueError):
            RENDER(changed, **(args | {"sender_owner_sha256": sha256(changed).hexdigest()}))

    def test_wrong_input_location_never_renders(self):
        for path in (Path("relative"), Path("/"), Path("/etc/../different")):
            with self.assertRaises(ValueError):
                RENDER(SOURCE, **(self.args() | {"policy_path": path}))
