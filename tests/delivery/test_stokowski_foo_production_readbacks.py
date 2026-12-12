from dataclasses import replace
from pathlib import Path
import os
import socket
import unittest
from unittest.mock import Mock, patch

import test_stokowski_foo_publication_completion as completion
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from uif.stokowski_foo_production_readbacks import (
    FooDeploymentReadback, bind_bounded_foo_deployment_verifier,
    bind_foo_approved_plan_inbox, bind_foo_deployment_readback_owner,
)


class ApprovedPlans(unittest.TestCase):
    def test_protected_exact_record_passes_only_its_independent_approval(self):
        config = FooNormalOwnerConfiguration(
            'b'*64, 'c'*64, *(Path('/example') / p for p in ('workspace', 'heads', 'records',
                'stages', 'leaves', 'journal')), OwnerEndpoint(Path('/run/p.sock'), 0),
            OwnerEndpoint(Path('/run/c.sock'), 983), OwnerEndpoint(Path('/run/n.sock'), 1000),
            'control.service')
        hint = OrdinaryAdmissionCandidate('UIF', 'de38ef49-343d-471a-859a-742e1e4fe899', '1'*64)
        key = digest(dict(project='UIF', issue_id=hint.issue_id, scope_sha256=hint.scope_sha256))
        policy = {'example': 'already-approved-policy'}
        approval = dict(schema='uif.foo-approved-plan-inbox/1', installation_sha256='b'*64,
                        release_sha256='c'*64, subject_sha256=key, approved_policy_sha256=digest(policy),
                        policy=policy)
        publish = Mock(return_value={'created': True})
        with patch('uif.stokowski_foo_production_readbacks.build_foo_configured_initial_plan_source',
                   return_value=publish), patch('uif.stokowski_foo_production_readbacks.protected_record',
                                                side_effect=FileNotFoundError) as read:
            adopt = bind_foo_approved_plan_inbox(config=config, approval_root=Path('/independent'),
                                               observe_source=Mock())
            self.assertIsNone(adopt(hint))
            publish.assert_not_called()
            read.side_effect = None
            read.return_value = dict(approval, release_sha256='d'*64)
            with self.assertRaisesRegex(Hold, 'inbox_record'):
                adopt(hint)
            publish.assert_not_called()
            read.return_value = approval
            self.assertEqual(adopt(hint), {'created': True})
            read.assert_called_with(Path('/independent')/('approved-'+key+'.json'))
            publish.assert_called_once_with(hint, reviewed_record=policy,
                                            independently_approved_sha256=digest(policy))


class DeploymentReadback(unittest.IsolatedAsyncioTestCase):
    async def test_exact_active_deployment_and_invocation_are_required(self):
        case = completion.PublicationCompletion()
        case.addCleanup = self.addCleanup
        case.setUp()
        native, owner = ControlProcessIdentity(os.getpid(), '1'*32), ControlProcessIdentity(43, '2'*32)
        active = Mock(return_value=FooDeploymentReadback(**case.deployment))
        receive = bind_foo_deployment_readback_owner(native_uid=os.geteuid(), observe_native=lambda: native,
                                                    owner_invocation=owner.invocation,
                                                    read_active_deployment=active)
        srv, peer = socket.socketpair()
        with srv, peer:
            identity = Mock(return_value=owner)
            verify = bind_bounded_foo_deployment_verifier(endpoint=OwnerEndpoint(Path('/run/d.sock'), 987),
                observe_owner=identity, read_owner=lambda raw, _: receive(srv, raw))
            self.assertTrue(await verify(case.proof, case.deployment))
            active.assert_called_once()
            foreign = bind_foo_deployment_readback_owner(native_uid=os.geteuid(),
                observe_native=lambda: replace(native, pid=native.pid+1),
                owner_invocation=owner.invocation, read_active_deployment=active)
            with self.assertRaisesRegex(Hold, "transport_peer"):
                foreign(srv, b"")
            active.assert_called_once()
            active.return_value = replace(active.return_value, source_commit='b'*40)
            with self.assertRaisesRegex(Hold, 'active_release'):
                await verify(case.proof, case.deployment)
            active.return_value = FooDeploymentReadback(**case.deployment)
            identity.side_effect = [owner, replace(owner, invocation='3'*32)]
            with self.assertRaisesRegex(Hold, 'unverified'):
                await verify(case.proof, case.deployment)


class SystemdDeployment(unittest.TestCase):
    def test_stale_selection_or_runtime_cannot_verify_retained_receipt(self):
        from uif.stokowski_foo_production_readbacks import (
            FooSelectedDestination, bind_foo_systemd_active_deployment,
        )
        select = Path('/selected/production.json')
        root = Path('/records')
        destination = FooSelectedDestination('owner/repo', 'foo.service', select, root, Path('/selected/entry.py'))
        identity = ControlProcessIdentity(42, '1'*32)
        formation = {'installation_sha256': '2'*64, 'repository': 'owner/repo',
                     'issue_id': 'de38ef49-343d-471a-859a-742e1e4fe899', 'scope_sha256': '3'*64,
                     'source_commit': '4'*40, 'release_sha256': '5'*64, 'candidate': '6'*40, 'run': 2}
        argv = ['/usr/bin/python3', '/selected/entry.py']
        receipt = dict(schema='uif.foo-destination-install-receipt/1', formation=formation,
                       destination_unit='foo.service', invocation_id=identity.invocation,
                       argv_sha256=digest(argv), entry_sha256='8'*64)
        records = {select: dict(schema='uif.foo-live-destination-selection/1', unit='foo.service',
            repository='owner/repo', installation_sha256='2'*64, release_sha256='5'*64,
            source_commit='4'*40, invocation_id=identity.invocation, argv_sha256=digest(argv), entry_sha256='8'*64),
            root/('install-'+digest(formation)+'.json'):receipt}
        process = Mock(return_value=identity)
        running = Mock(return_value=argv)
        read = bind_foo_systemd_active_deployment(destination=destination, observe_process=process,
                                                observe_argv=running, observe_entry=lambda: '8'*64)
        with patch('uif.stokowski_foo_production_readbacks.protected_record',
                   side_effect=lambda path: records[path]):
            self.assertEqual(read(formation), FooDeploymentReadback('2'*64,'5'*64,'4'*40,digest(receipt)))
            running.return_value = ['/usr/bin/python3', '/old/entry.py']
            with self.assertRaisesRegex(Hold, 'not_selected'):
                read(formation)
            running.return_value = argv
            process.return_value = replace(identity, invocation='7'*32)
            with self.assertRaisesRegex(Hold, 'invocation'):
                read(formation)
