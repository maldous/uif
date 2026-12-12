from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from uif.stokowski_foo_normal_publisher_profile import bind_foo_enrolled_publisher_profile


class PublisherProfile(TestCase):
    def test_scope_pin_and_live_custody_require_the_same_original(self):
        root = Path('/example')
        config = FooNormalOwnerConfiguration('a'*64, 'b'*64,
            *(root/subdir for subdir in ('workspace','heads','records','stages','leaves','journal')),
            OwnerEndpoint(root/'admission.sock', 0), OwnerEndpoint(root/'control.sock', 982),
            OwnerEndpoint(root/'native.sock', 1000), 'control.service')
        execution = {'uid':1000,'workspace_root':str(config.workspace_root),'home':'/home/user',
            'executable_path':'/usr/bin','git_executable':'/usr/bin/git','git_sha256':'c'*64,
            'gh_executable':'/usr/bin/gh','gh_sha256':'d'*64,'publisher_git_config':'/etc/uif/gitconfig',
            'publisher_git_config_sha256':'e'*64,'publisher_identity_sha256':'f'*64,
            'stdout_limit_bytes':2048,'stderr_limit_bytes':2048,'terminate_grace_seconds':2.0}
        profile = {'schema':'uif.foo-normal-git-publisher-profile/1',
            'installation_sha256':config.installation_sha256,'release_sha256':config.release_sha256,
            'native_unit':'native.service','native_gid':1000,'custody_endpoint':'/run/selected/custody.sock',
            'socket_unit':'custody.socket','service_unit':'custody.service','execution':execution,
            'identity':'/etc/uif/publisher.json','requirements':{
                'schema':'uif.github-required-checks/1','repository':'maldous/uif','base':'develop',
                'revision':'1'*40,'checks':[{'name':'offline-qualification','app_slug':'github-actions'},
                    {'name':'GitGuardian Security Checks','app_slug':'gitguardian'}]}}
        prefix = 'uif.stokowski_foo_normal_publisher_profile.'
        observer = Mock(return_value='selected')
        with (patch(prefix+'protected_record',return_value=profile) as read,
              patch(prefix+'_valid_binding',return_value=True),
              patch(prefix+'bind_foo_normal_git_publisher') as bind,
              patch(prefix+'bind_control_systemd_identity',return_value=observer),
              patch(prefix+'_socket_custody',return_value=(1,2)) as socket):
            args = dict(config=config,composition=Mock(),profile_path=root/'publisher.json')
            with self.assertRaisesRegex(Hold,'profile'):
                bind_foo_enrolled_publisher_profile(**args,profile_sha256='0'*64)
            bind.assert_not_called()
            port,ready = bind_foo_enrolled_publisher_profile(**args,profile_sha256=digest(profile))
            self.assertIs(port,bind.return_value)
            self.assertTrue(ready(None))
            socket.side_effect = [(1,2),(1,3)]
            self.assertFalse(ready(None))
            socket.side_effect = None
            observer.side_effect = ['old','new']
            self.assertFalse(ready(None))
            observer.side_effect = None
            read.return_value = dict(profile, native_gid=1001)
            self.assertFalse(ready(None))
