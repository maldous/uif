from dataclasses import asdict, replace
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_native_terminal_settlement import NativeTerminalOriginal
from uif import stokowski_foo_linear_terminal_policy as M


class TerminalPolicyTest(TestCase):
    def test_retained_policy_uses_original_digest_after_policy_reselection(self):
        project, team, issue, old_target, new_target = [
            f'{i:08}-1111-4111-8111-111111111111' for i in range(1,6)]
        original = NativeTerminalOriginal('UIF', issue, 'UIF-841', 1, 'a'*64, 'maldous/uif',
            'b'*40, 'original', 'c'*64, 'd'*64, 'report', 'Done')
        base = {'schema':M._SCHEMA, 'installation_sha256':'e'*64, 'project_id':project,
                'team_id':team, 'repository':'maldous/uif', 'terminal_states':{'Done':old_target},
                'marker_prefix':'Stokowski delivery'}
        successor = base | {'terminal_states':{'Done':new_target}}
        old_pin, selected = digest(base), digest(successor)
        journal = Mock(return_value={'original':asdict(original), 'policy_sha256':old_pin})
        directory = Path('/root/protected')
        fresh, retained = M.bind_foo_linear_terminal_policy(directory=directory, selected_sha256=selected,
            installation_sha256='e'*64, project_id=project, team_id=team, read_journal=journal)
        def record(path):
            return {f'policy-{old_pin}.json':base, f'policy-{selected}.json':successor}[path.name]
        with patch.object(M, 'protected_record', side_effect=record) as load:
            self.assertEqual(fresh(original)[:2], (selected,new_target))
            journal.assert_not_called()
            self.assertEqual(retained(original)[:2], (old_pin,old_target))
            load.assert_called_with(directory / f'policy-{old_pin}.json')
            self.assertEqual(fresh(original)[2], retained(original)[2])
            with self.assertRaisesRegex(Hold, 'policy_original'):
                retained(replace(original, issue_identifier='UIF-842'))
            with self.assertRaisesRegex(Hold, 'policy_target'):
                fresh(replace(original, target_state='Not approved'))
