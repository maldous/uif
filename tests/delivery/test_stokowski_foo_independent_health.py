from dataclasses import asdict, replace
import unittest
from unittest.mock import Mock

import test_stokowski_foo_independent_probe
from uif.stokowski_foo_independent_health import BoundedReadTrace, ListenerReadback, bind_foo_independent_health
from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold, digest
from uif.service_identity_readback import IdentityReadbackExpectation, IdentityReadbackUnavailable
from uif.stokowski_foo_production_readbacks import FooDeploymentReadback


class IndependentHealth(unittest.TestCase):
    def setUp(self):
        case = test_stokowski_foo_independent_probe.IndependentProbe()
        case.addCleanup = self.addCleanup
        case.setUp()
        self.case = case
        self.deployed = FooDeploymentReadback(case.proof.installation_sha256,'4'*64,'a'*40,'b'*64)
        ident = AuthorityIdentity('fixture','1'*64,'2'*64,'native-fixture')
        self.expected = IdentityReadbackExpectation('native',ident,2,case.proof.installation_sha256,True)
        self.status = Mock(return_value=dict(asdict(ident), role='native', coordinator_epoch=2,
            installation_sha256=case.proof.installation_sha256, commissioned_sha256=case.proof.installation_sha256,
            stopped=True,lease_seconds=60))
        self.listener = Mock(return_value=ListenerReadback('/run/fixture/socket',102,case.selected,1,2))
        self.trace = Mock(side_effect=self.valid_trace)
        self.args = dict(destination=case.dest,expected_status=self.expected,
            listener_enrollments=(('/run/fixture/socket',102),),observe_status=self.status,
            observe_live=case.live,observe_installed_source=case.source,observe_listener=self.listener,
            observe_effect_trace=self.trace)

    @staticmethod
    def valid_trace(sample, continuation, deployment):
        owner, observation = sample()
        return BoundedReadTrace(observation,continuation,deployment,owner,0,False,'d'*64)

    def sample(self):
        return bind_foo_independent_health(**self.args)(self.case.proof,self.deployed)

    def test_process_source_status_and_listener_share_measured_sample(self):
        value = self.sample()
        self.assertEqual((value.selected,value.deployment_sha256,value.model_calls,value.live_effects),
            (self.case.selected,digest(asdict(self.deployed)),0,False))
        self.assertEqual((self.trace.call_count,self.status.call_count,self.listener.call_count),(1,2,2))
        self.case.args['observe_health'] = bind_foo_independent_health(**self.args)
        self.assertTrue(test_stokowski_foo_independent_probe.bind_foo_no_effect_probe_original(**self.case.args)(self.case.proof,self.case.operation).health_original)

    def test_status_is_not_effect_measurement(self):
        self.trace.side_effect = None
        self.trace.return_value = dict(self.status.return_value,model_calls=0,live_effects=False)
        with self.assertRaisesRegex(Hold,'effect_trace'):
            self.sample()

    def test_wrong_enrollment_refuses(self):
        self.listener.return_value = replace(self.listener.return_value,uid=103)
        with self.assertRaisesRegex(Hold,'health_listener'):
            self.sample()
        self.listener.return_value = replace(self.listener.return_value,uid=102)
        self.status.return_value['role'] = 'admin'
        with self.assertRaises(IdentityReadbackUnavailable):
            self.sample()

    def test_invocation_or_inode_change_refuses(self):
        row = self.listener.return_value
        for new in (replace(row,inode=3),replace(row,process=self.case.previous)):
            self.listener.side_effect = [row,new]
            with self.assertRaisesRegex(Hold,'health_changed'):
                self.sample()

    def test_wrong_accepted_source_refuses(self):
        self.case.source.return_value = replace(self.case.source.return_value,source_commit='b'*40)
        with self.assertRaisesRegex(Hold,'exact_source'):
            self.sample()

    def test_wrong_trace_scope_or_effect_refuses(self):
        for bad in (dict(live_effects=True),dict(model_calls=1),dict(model_calls=False),
                    dict(deployment_sha256='a'*64),dict(observation_sha256='b'*64)):
            self.trace.side_effect = lambda *args: replace(self.valid_trace(*args),**bad)
            with self.assertRaisesRegex(Hold,'effect_trace'):
                self.sample()

    def test_witness_cannot_run_extra_samples(self):
        def repeat(sample,*_):
            sample()
            sample()
        self.trace.side_effect = repeat
        with self.assertRaisesRegex(Hold,'snapshot_repeat'):
            self.sample()
