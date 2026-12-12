from dataclasses import asdict, replace
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import test_stokowski_foo_publication_completion as fixtures
from uif.handoff_store import digest
from uif.provider_pool import PoolRequest
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from uif.stokowski_foo_normal_publisher_owner import bind_foo_normal_git_publisher
from uif.stokowski_github_publisher_runtime import (
    GitHubPublisherExecutionBinding, UIFCheckRequirementsSource,
)


class NormalPublisher(unittest.IsolatedAsyncioTestCase):
    async def test_same_repository_route_follows_current_publish_claim_not_issue_allowlist(self):
        import os
        fixture = fixtures.PublicationCompletion()
        fixture.addCleanup = self.addCleanup
        fixture.setUp()
        proof = fixture.proof
        key = proof.assignment.scope.key
        cfg = FooNormalOwnerConfiguration('a'*64, 'b'*64,
            *(Path('/example') / x for x in ('workspace','heads','records','stage','leaf','journal')),
            OwnerEndpoint(Path('/run/a.sock'),0), OwnerEndpoint(Path('/run/c.sock'),983),
            OwnerEndpoint(Path('/run/n.sock'),1000),'foo-control.service')
        account = dict(schema='uif.foo-normal-github-publisher-identity/1',installation_sha256='a'*64,
            release_sha256='b'*64,workspace_id=key.workspace_id,project_id=key.project_id,
            repository_id='1447590493',repository='maldous/uif',roles=['publish'],
            publisher_uid=1000,actor_id=42,actor_login='publisher',gh_sha256='c'*64)
        execution = GitHubPublisherExecutionBinding(1000,cfg.workspace_root,Path('/home/publisher'),
            '/usr/bin',Path('/usr/bin/git'),'d'*64,Path('/usr/bin/gh'),'c'*64,
            Path('/etc/uif/git.conf'),'e'*64,digest(account))
        m = 'uif.stokowski_foo_normal_publisher_owner.'
        with patch(m+'protected_record',return_value=account), patch(m+'_valid_binding',return_value=True), \
                patch(m+'subprocess.check_output',side_effect=[
                    b'{"id":42,"login":"publisher"}',
                    b'{"id":1447590493,"full_name":"maldous/uif","permissions":{"push":true}}']), \
                patch(m+'bind_normal_git_custody_client',return_value=Mock()), \
                patch(m+'current_verified_delivery',return_value=(proof,proof.claim)) as read_current:
            port = bind_foo_normal_git_publisher(composition=Mock(),configuration=cfg,execution=execution,
                identity_path=Path('/etc/uif/publisher.json'),requirements=UIFCheckRequirementsSource(b'checks','f'*64),
                observe_native_process=lambda:ControlProcessIdentity(os.getpid(),'a'*32),
                custody_endpoint=OwnerEndpoint(Path('/run/custody.sock'),0),
                socket_unit='foo.socket',service_unit='foo.service',native_gid=1000,clock=lambda:1000)
            ready = await port.adapter.read()
            self.assertIsNotNone(ready)
            req = PoolRequest(key,proof.assignment.source.repository,digest(asdict(proof.assignment.source)),
                proof.assignment.scope_sha256,'op','ordinary-software','publish','launch',(port.adapter.route.route_id,))
            self.assertIsNotNone(port.adapter.project(ready,req))
            self.assertIsNone(port.adapter.project(ready,replace(req,source_sha256='1'*64)))
            self.assertIsNone(port.adapter.project(ready,replace(req,role='review')))
            read_current.return_value=None
            self.assertIsNone(port.adapter.project(ready,req))
