from dataclasses import replace
import json
import unittest

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[2] / 'tools/delivery'))
from commit_commissioned_normal_upgrade import UpgradeOriginal, encode_upgrade_original
from commissioned_normal_service import render_normal_dropin, render_normal_selection
from read_normal_effective_state import NormalEffectiveOriginal
from stage_commissioned_normal_runtime import NormalRuntimeStageApproval
import guarded_service_upgrade as guard
from normal_release_evidence import (
    ControlObservation, NativePollObservation, NativeStartupObservation, render_release_evidence,
)
from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold, wire
from uif.stokowski_cloudflare.startup_control_original import NormalActivationOriginal, UNIT


class ReleaseEvidence(unittest.TestCase):
    def setUp(self):
        stage, old_stage = 'uif1313-normal-new', 'uif1313-normal-old'
        leaf, old_leaf = map(lambda name: str(guard.STAGES / name), (stage, old_stage))
        self.dropin, old_dropin = map(render_normal_dropin, (leaf, old_leaf))
        old_selector_sha = '5' * 64
        stage_approval = NormalRuntimeStageApproval('9'*64, stage, '8'*64, '7'*64,
                                                   guard.digest(old_dropin), old_selector_sha)
        self.selector = render_normal_selection(leaf, source_head='3'*40, source_tree='4'*40,
            release_sha256=stage_approval.members_sha256, launcher_sha256='6'*64,
            interpreter_sha256='5'*64, authority_config_sha256='4'*64)
        old = NormalEffectiveOriginal(old_leaf, guard.digest(old_dropin), guard.digest(old_dropin), 15, 2, (), ())
        new = replace(old, stage=leaf, expected_dropin_sha256=guard.digest(self.dropin),
                      observed_disk_dropin_sha256=guard.digest(self.dropin))
        self.original = UpgradeOriginal('3'*64, '2'*64, old_selector_sha, guard.digest(old_dropin),
            stage_approval, guard.digest(self.selector), guard.digest(self.dropin), old, new)
        stage_bytes = guard.encode({'schema':'uif.foo-normal-runtime-staged/1', **vars(stage_approval)})
        select_bytes = guard.encode({'schema':'uif.foo-normal-upgrade-disk-commit/1',
            'operation_id':self.original.operation_id, 'intent_sha256':guard.digest(encode_upgrade_original(self.original))})
        installed = {'status':'normal_pair_committed_on_disk', 'operation_id':self.original.operation_id,
            'release_sha256':stage_approval.members_sha256, 'staging_receipt_sha256':guard.digest(stage_bytes),
            'selection_receipt_sha256':guard.digest(select_bytes), 'manager_status':'disk_matches_manager_reload_needed',
            'native_startup_verified':False, 'installation_accepted':False}
        self.actors = tuple(AuthorityIdentity('authority', 'a'*64, 'b'*64, role)
                            for role in ('control', 'native'))
        manager = {'status':'effective_normal_stopped_same_original_observation', 'unit':UNIT,
                   'native_startup_verified':False, 'installation_accepted':False}
        self.installed = installed
        activation = NormalActivationOriginal('selected-original', 2, stage, 'native',
            guard.digest(wire({'installation':installed, 'manager':manager})), 2, 'previous')
        reply = {'startup':dict(activation.body()['startup'], unit=UNIT), 'stopped':False,
                 'coordinator_epoch':2, 'expected_coordinator_epoch':2}
        self.control = ControlObservation(activation, activation.fingerprint(), 'c'*64, self.actors[0],
                                          manager, reply)
        self.startup = NativeStartupObservation('invocation', self.original.approved_normal_selector_sha256,
            'c'*64, 'e'*64, 'f'*64, UNIT, activation.stage, self.actors[1], 2)
        self.polls = tuple(NativePollObservation(name, 'invocation', 'c'*64, 2, pin*64)
                           for name, pin in (('UIF','1'), ('OffMenu','2')))

    def render(self, **kwargs):
        return render_release_evidence(self.original, self.selector, self.dropin, **kwargs)

    def extended(self, **changes):
        return self.render(**{'enabled_projects':('UIF','OffMenu'), 'installed':self.installed,
                              'control':self.control, 'startup':self.startup, 'polls':self.polls, **changes})

    def test_same_evidence_renders_same_bytes_and_partial_does_not_certify(self):
        candidate = self.render(enabled_projects=('UIF','OffMenu'))
        full = self.extended()
        self.assertEqual(candidate, self.render(enabled_projects=('OffMenu','UIF')))
        self.assertEqual(full, self.extended(polls=self.polls[::-1]))
        before, after = json.loads(candidate), json.loads(full)
        self.assertEqual(before['candidate'], after['candidate'])
        self.assertIsNone(before['disk'])
        self.assertIsNone(before['native_startup'])
        self.assertFalse(before['native_polls'])
        self.assertFalse(after['control']['acknowledgement']['native_startup_verified'])
        self.assertEqual([poll['project'] for poll in after['native_polls']], ['OffMenu','UIF'])
        one = json.loads(self.extended(polls=self.polls[:1]))
        self.assertEqual(len(one['native_polls']), 1)

    def test_wrong_original_disk_or_control_receipt_rejected(self):
        with self.assertRaises(guard.Held):
            render_release_evidence(self.original, self.selector + b' ', self.dropin)
        for change in (
            {'installed':{**self.installed, 'selection_receipt_sha256':'0'*64}},
            {'control':replace(self.control, fingerprint='0'*64)},
            {'control':replace(self.control, manager_observation={})},
        ):
            with self.subTest(change=change), self.assertRaises(guard.Held):
                self.extended(**change)
        with self.assertRaises(Hold):
            self.extended(control=replace(self.control, reply={'coordinator_epoch':4}))

    def test_startup_and_poll_are_same_invocation_realm_epoch_and_project(self):
        for edits in ({'coordinator_epoch':3}, {'selector_sha256':'0'*64},
                      {'identity':self.actors[0]}, {'installation_sha256':'d'*64}):
            with self.subTest(edits=edits), self.assertRaises(guard.Held):
                self.extended(startup=replace(self.startup, **edits))
        for edits in ({'invocation_id':'other'}, {'installation_sha256':'d'*64},
                      {'coordinator_epoch':3}, {'project':'CircularQuay'}):
            with self.subTest(edits=edits), self.assertRaises(guard.Held):
                self.extended(polls=(replace(self.polls[0], **edits),))
        with self.assertRaises(guard.Held):
            self.extended(polls=(self.polls[0], self.polls[0]))
