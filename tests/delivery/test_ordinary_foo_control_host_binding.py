from dataclasses import replace
from pathlib import Path
import os
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import digest
from uif.stokowski_cloudflare import ordinary_foo_control_host_binding as host
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_role_assembly import EnrolledAssembly


class ControlHostBindingTest(unittest.TestCase):
    def setUp(self):
        self.data = {
            'schema':'uif.ordinary-foo-control-host/1', 'release_binding_sha256':'1'*64,
            'installation_sha256':'2'*64, 'coordinator_epoch':2, 'native_uid':1000,
            'control_uid':983,
            'identity':{'authority_id':'a','deployment_sha256':'3'*64,'policy_sha256':'4'*64,'session_id':'native'},
            'control_identity':{'authority_id':'a','deployment_sha256':'3'*64,'policy_sha256':'4'*64,'session_id':'control'},
            'authority_origin':'https://uif-shared-authority.uif-black-brook-8df3.workers.dev',
            'credential_file':'/run/credentials/uif-control.service/authority-access.json',
            'systemd_credential_unit':'uif-control.service', 'workspace_roots':{'UIF':'/private/uif'},
            'endpoints':{'native_prepare':{'path':'/run/uif/workspace.sock','uid':1000},
                         'native_workspace':{'path':'/run/uif/workspace-read.sock','uid':1000},
                         'native_completion':{'path':'/run/uif/control-read.sock','uid':1000},
                         'reviewer_verdict':{'path':'/run/uif/verdict-read.sock','uid':1002},
                         'writer':{'path':'/run/uif/assignment.sock','uid':0}},
            'writer_journal_root':'/private/control/writer', 'decision_root':'/private/control/decision',
            'completion_root':'/private/control/completion', 'standing_policy_snapshot':'/protected/standing.json',
            'baseline':{'installation_sha256':'2'*64,'generation':1,'policy_sha256':'5'*64},
            'projects':['UIF'], 'custody':{'directory':'/private/reviewer',
                'reviewer':{'authority_id':'a','deployment_sha256':'3'*64,'policy_sha256':'4'*64,'session_id':'review'},
                'reviewer_uid':1002,'native_uid':1000}}
        self.assembly = EnrolledAssembly('control',983,975,'1'*64,'2'*64,
            (('admission',OwnerEndpoint(Path('/run/uif/admission.sock'),983)),
             ('completion',OwnerEndpoint(Path('/run/uif/completion.sock'),983))),
            'uif.ordinary-role-assembly/3',(('admission',1000),('completion',1000)))
        self.broker = host.NativeControlBroker(Mock(), Mock(), Mock())

    def test_only_independently_pinned_config_and_typed_broker_bind(self):
        with patch.object(host, 'protected_record', return_value=self.data), \
             patch.dict(os.environ, {host._PIN_ENV:digest(self.data)}, clear=False):
            material, sources = host.load_control_host_binding(assembly=self.assembly, broker=self.broker)
        self.assertEqual(material.control_uid, 983)
        self.assertEqual(material.native_completion_endpoint.uid, 1000)
        self.assertIs(sources.observe_native_scope, self.broker.observe_native_scope)

    def test_config_cannot_supply_callbacks_or_bypass_pin(self):
        changed = {**self.data, 'callbacks':{}}
        with patch.object(host, 'protected_record', return_value=changed), \
             patch.dict(os.environ, {host._PIN_ENV:digest(changed)}, clear=False):
            with self.assertRaisesRegex(Exception, 'host_shape'):
                host.load_control_host_binding(assembly=self.assembly, broker=self.broker)
        with patch.object(host, 'protected_record', return_value=self.data), \
             patch.dict(os.environ, {host._PIN_ENV:'0'*64}, clear=False):
            with self.assertRaisesRegex(Exception, 'host_pin'):
                host.load_control_host_binding(assembly=self.assembly, broker=self.broker)

    def test_existing_candidate_batch_capability_enables_paired_scope_coalescing(self):
        configured = {**self.data, 'automatic_intake': {
            'source_root': '/protected/sources',
            'repositories': {'UIF': 'maldous/uif'},
            'candidate_batch': True,
        }}
        prepare = Mock()
        prepare.candidates = Mock()
        prefix = 'uif.stokowski_cloudflare.'
        with patch.object(host, 'protected_record', return_value=configured), \
             patch.dict(os.environ, {host._PIN_ENV:digest(configured)}, clear=False), \
             patch(prefix + 'ordinary_standing_source.bind_standing_source_selector',
                   return_value=Mock()), \
             patch(prefix + 'ordinary_standing_intake.bind_standing_intake',
                   return_value=(Mock(), prepare)), \
             patch.object(host, 'bind_native_raw_candidate_client', return_value=Mock()), \
             patch(prefix + 'ordinary_native_evidence_transport.bind_native_raw_candidates_client',
                   return_value=Mock()):
            _, sources = host.load_control_host_binding(assembly=self.assembly, broker=self.broker)
        self.assertTrue(callable(sources.prepare_candidates))

    def test_optional_native_completion_ready_is_pinned_to_native_only(self):
        event_assembly = replace(self.assembly, schema='uif.ordinary-role-assembly/6')
        configured = {**self.data, 'endpoints': {**self.data['endpoints'],
            'native_completion_ready': {'path': '/run/uif/completion-ready.sock', 'uid': 1000}}}
        with patch.object(host, 'protected_record', return_value=configured), \
             patch.dict(os.environ, {host._PIN_ENV:digest(configured)}, clear=False):
            material, _ = host.load_control_host_binding(assembly=event_assembly, broker=self.broker)
        self.assertEqual(material.native_completion_ready_endpoint.uid, material.native_uid)

        wrong = {**configured, 'endpoints': {**configured['endpoints'],
            'native_completion_ready': {'path': '/run/uif/completion-ready.sock', 'uid': 1002}}}
        with patch.object(host, 'protected_record', return_value=wrong), \
             patch.dict(os.environ, {host._PIN_ENV:digest(wrong)}, clear=False):
            with self.assertRaisesRegex(Exception, 'host_shape'):
                host.load_control_host_binding(assembly=self.assembly, broker=self.broker)
        misplaced = {**configured, 'endpoints': {**configured['endpoints'],
            'native_completion_ready': {'path': '/run/other/completion-ready.sock', 'uid': 1000}}}
        for data, assembly in ((self.data, event_assembly), (misplaced, event_assembly),
                               (configured, self.assembly)):
            with self.subTest(schema=assembly.schema, data=data), \
                 patch.object(host, 'protected_record', return_value=data), \
                 patch.dict(os.environ, {host._PIN_ENV:digest(data)}, clear=False):
                with self.assertRaisesRegex(ValueError, 'host_settlement_wake'):
                    host.load_control_host_binding(assembly=assembly, broker=self.broker)
