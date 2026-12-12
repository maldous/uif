from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

from uif.handoff_store import Hold, digest
from uif.stokowski_native_terminal_settlement import NativeTerminalOriginal
from uif.stokowski_foo_retired_terminal_reader import bind_foo_retired_terminal_reader
import test_stokowski_normal_terminal_completion as fixtures


class RetiredReaderTest(IsolatedAsyncioTestCase):
    async def test_exact_retained_assignment_and_two_independent_destination_reads(self):
        f = fixtures.Fixture()
        f.setup(self)
        hint, proof, raw = f.f.p.hint, f.proof, f.capture
        original = raw['terminal_original']
        operation = NativeTerminalOriginal(**original).operation
        pin = '9'*64
        actor, target, marker = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'target', {'id':'marker'}
        assignment = {'stateId':target, 'addedLabelIds':['marker']}
        baseline = {'issue': {'state': {'id':'old'}}, 'history': {}}
        intent = {'original':original, 'policy_sha256':pin, 'assignment':assignment,
                  'marker':marker, 'actor_id':actor, 'baseline':baseline, 'acceptance':raw['acceptance']}
        event = {'actorId':actor, 'fromStateId':'old', 'toStateId':target, 'addedLabelIds':['marker']}
        applied = {'intent':intent, 'ack':None, 'history':event, 'target_state_id':target,
                   'assignment_proven':True, 'first_transition_attributed':True}
        records = {operation+'.1':intent, operation+'.6':applied, operation+'.7':{
            'original_sha256':digest(original), 'assignment':assignment}, pin+'.0':{'policy_sha256':pin,'actor_id':actor}}
        settlement = {'phase':'complete', 'terminal_retired':True, 'state':'publish', 'issue_id':hint.issue_id,
                      'scope_sha256':hint.scope_sha256, 'native_terminal_original':original,
                      'native_terminal_receipt':raw['terminal_receipt'] | {'receipt_sha256':digest(applied)},
                      'terminal_readback':{'id':hint.issue_id,'state':'Done'}}
        deployed = {'schema':'uif.retired-terminal-deployment-evidence/1',
                    'acceptance':raw['acceptance'], 'canonical_sha256':raw['canonical_sha256']}
        observed = {'issue': {'state':{'id':target,'name':'Done','type':'completed'},
                              'labels':{'nodes':[marker]}}, 'history':{'first':event}}
        destination = AsyncMock(return_value=(actor, observed, marker))
        read = bind_foo_retired_terminal_reader(publication=Mock(read=Mock(return_value=settlement)),
            resolve_policy=Mock(return_value=(pin, target, marker)), read_journal=records.get,
            observe_destination=destination, read_deployed_acceptance=AsyncMock(return_value=deployed))
        result = await read(hint, proof)
        self.assertEqual(result['linear_assignment_sha256'], digest(applied))
        self.assertEqual(result['receipt']['receipt_sha256'], digest(applied))
        self.assertEqual(destination.await_count, 2)
        destination.return_value = ('different-actor', observed, marker)
        with self.assertRaisesRegex(Hold, 'destination'):
            await read(hint, proof)
