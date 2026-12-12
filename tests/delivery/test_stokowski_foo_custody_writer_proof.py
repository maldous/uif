from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_custody_writer_proof import bind_foo_custody_writer_proof
from uif.stokowski_foo_normal_git_custody import NormalGitCustodyOriginal, custody_original_document


class CustodyWriterProof(TestCase):
    def test_exact_retained_record_matches_the_current_enrolled_identity_only(self):
        config = SimpleNamespace(workspace_root=Path("/work"))
        proof = {"service":"enrolled.service", "uid":1000, "pid":42, "invocation":"a"*32,
                 "account_sha256":"b"*64, "credential_epoch_sha256":"c"*64, "client_build_sha256":"d"*64}
        original = NormalGitCustodyOriginal(Path("/work/issue"), (1,2), "issue", "e"*64, "attempt",
                                           "f"*32, "1"*64, "2"*64, proof)
        launcher = {"schema":"uif.foo-configured-normal-launcher/1",
                    "owner":{"path":"/opt/owner.json","sha256":"3"*64},
                    "stock":{"release":"enrolled", "uid":1000, "workspace_root":"/work",
                             "build_sha256":"d"*64, "socket":"/run/author/app.sock"},
                    "stock_metadata":"/opt/author-account.json"}
        metadata = {field:proof[field] for field in
                    ("service","account_sha256","credential_epoch_sha256","client_build_sha256")}
        metadata["socket"]="/run/author/app.sock"
        current = Mock(return_value=ControlProcessIdentity(42,"a"*32))
        select = Mock(return_value=current)
        module = "uif.stokowski_foo_custody_writer_proof"
        with patch(module+".protected_record", side_effect=lambda p:
                   launcher if p.name=="launcher.json" else metadata), \
             patch(module+".read_foo_normal_owner_configuration", return_value=config):
            resolve = bind_foo_custody_writer_proof(configuration=config,
                launcher_profile=Path("/opt/launcher.json"), launcher_sha256=digest(launcher),
                observe_identity=select)
            self.assertEqual(resolve(original).author_original_sha256, original.author_original_sha256)
            select.assert_called_once_with("enrolled.service")
            for field, value in (("account_sha256","e"*64),("service","different.service")):
                with self.assertRaisesRegex(Hold,"writer_enrollment"):
                    resolve(replace(original,writer_proof=proof|{field:value}))
            current.return_value=ControlProcessIdentity(42,"c"*32)
            with self.assertRaisesRegex(Hold,"incarnation_changed"):
                resolve(original)
            self.assertNotIn("writer_proof",custody_original_document(replace(original,writer_proof=None)))
            self.assertEqual(custody_original_document(original)["writer_proof"],proof)
