import asyncio
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace as Record
import unittest
from unittest.mock import patch

import run_foo_normal_socket_owner as owner
from uif.handoff_store import Hold, digest
from uif.stokowski_foo_normal_git_custody import NormalGitCustodyOriginal
from uif.stokowski_github_publisher_runtime import RepositoryMetadataReceipt


class MountedOwner(unittest.TestCase):
    def test_publisher_receipt_is_bound_to_the_exact_mount_original_and_metadata(self):
        c = Record(installation_sha256='a'*64, release_sha256='b'*64, native_workspace_endpoint=Record(uid=1000))
        o = NormalGitCustodyOriginal(Path('/workspace/issue'), (3,4), 'issue', 'c'*64,
                                     'attempt', 'd'*32, 'e'*64, 'f'*64)
        native = Record(invocation='1'*32)
        enrollment = dict(schema='uif.foo-normal-custody-publisher-enrollment/1', installation_sha256='a'*64,
                          release_sha256='b'*64, publisher_uid=1000, publisher_identity_sha256='2'*64,
                          receipt_root='/protected')
        r = RepositoryMetadataReceipt(o.workspace,1000,'2'*64,1,2,3,4,'5'*64,True,True,True)
        # Existing files predate writer_proof and must continue to use
        # the original key, rather than a new hash containing a null field.
        subject = {name:value for name,value in asdict(o).items() if name != "writer_proof"}
        subject.update(workspace=str(o.workspace), native_invocation=native.invocation,
                       installation_sha256='a'*64)
        row = dict(schema='uif.foo-normal-custody-publisher-readback/1',subject_sha256=digest(subject),
                   receipt=asdict(r) | {'workspace':str(o.workspace)})
        read = owner.repository_receipt_reader(c,enrollment)
        with patch.object(owner,'protected_record',return_value=row) as protected, \
                patch.object(owner,'_repository_metadata',return_value=r) as actual:
            self.assertEqual(asyncio.run(read(o,native)),r)
            protected.assert_called_with(Path('/protected')/('custody-'+digest(subject)+'.json'))
            actual.return_value=None
            with self.assertRaisesRegex(Hold,'publisher_metadata'):
                asyncio.run(read(o,native))
            protected.return_value=row | {'subject_sha256':'3'*64}
            with self.assertRaisesRegex(Hold,'publisher_original'):
                asyncio.run(read(o,native))
