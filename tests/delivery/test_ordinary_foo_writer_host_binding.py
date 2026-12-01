from pathlib import Path
import os
import unittest
from unittest.mock import patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import digest
from uif.stokowski_cloudflare import ordinary_foo_writer_host_binding as host
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_role_assembly import EnrolledAssembly


class WriterHostBindingTest(unittest.TestCase):
    def setUp(self):
        identity = {'authority_id':'a', 'deployment_sha256':'3'*64,
                    'policy_sha256':'4'*64, 'session_id':'native'}
        self.data = {
            'schema':'uif.ordinary-foo-writer-host/1', 'release_binding_sha256':'1'*64,
            'installation_sha256':'2'*64, 'control_uid':983, 'workspace_uid':1000,
            'identity':identity, 'control_identity':{**identity, 'session_id':'control'},
            'workspace_roots':{'UIF':'/private/uif'},
            'writer_journal_root':'/private/control/writer',
            'standing_policy_snapshot':'/protected/standing.json',
            'baseline':{'installation_sha256':'2'*64,'generation':1,'policy_sha256':'5'*64},
            'projects':['UIF']}
        self.assembly = EnrolledAssembly('writer', 0, 0, '1'*64, '2'*64,
            (('assignment', OwnerEndpoint(Path('/run/uif/assignment.sock'), 0)),),
            'uif.ordinary-role-assembly/3', (('assignment', 983),))

    def test_only_independently_pinned_root_config_binds(self):
        with patch.object(host, 'protected_record', return_value=self.data), \
             patch.object(host.os, 'getuid', return_value=0), \
             patch.object(host.os, 'geteuid', return_value=0), \
             patch.dict(os.environ, {host._PIN_ENV:digest(self.data)}, clear=False):
            material = host.load_writer_host_binding(assembly=self.assembly)
        self.assertEqual(material.control_uid, 983)
        self.assertEqual(material.workspace_roots, {'UIF':Path('/private/uif')})

    def test_config_cannot_supply_callback_or_unpinned_value(self):
        changed = {**self.data, 'callback':'not-a-root-capability'}
        with patch.object(host, 'protected_record', return_value=changed), \
             patch.object(host.os, 'getuid', return_value=0), \
             patch.object(host.os, 'geteuid', return_value=0), \
             patch.dict(os.environ, {host._PIN_ENV:digest(changed)}, clear=False):
            with self.assertRaisesRegex(Exception, 'host_shape'):
                host.load_writer_host_binding(assembly=self.assembly)
