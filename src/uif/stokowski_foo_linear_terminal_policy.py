"""Resolve a terminal policy from protected owner selection or its retained original."""
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

from .effect_authority import pinned_sha
from .handoff_store import digest, require
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_native_terminal_settlement import NativeTerminalOriginal

_SCHEMA = 'uif.foo-native-linear-terminal-policy/1'


def _uuid(value):
    try:
        return type(value) is str and str(UUID(value)) == value
    except ValueError:
        return False


def bind_foo_linear_terminal_policy(*, directory, selected_sha256, installation_sha256,
                                    project_id, team_id, read_journal):
    """Resolve records; does not create policy, grant a claim or authorize a write."""
    selected = pinned_sha(selected_sha256)
    installation = pinned_sha(installation_sha256)
    require(isinstance(directory, Path) and directory.is_absolute() and '..' not in directory.parts
            and _uuid(project_id) and _uuid(team_id) and callable(read_journal),
            'foo_linear_terminal_policy_binding')

    def resolve(original, *, retained):
        require(type(original) is NativeTerminalOriginal and original.project == 'UIF'
                and original.repository == 'maldous/uif' and _uuid(original.issue_id)
                and type(original.issue_identifier) is str and original.issue_identifier.startswith('UIF-')
                and original.issue_identifier[4:].isascii() and original.issue_identifier[4:].isdigit(),
                'foo_linear_terminal_policy_scope')
        if retained:
            intent = read_journal(original.operation + '.1')
            require(type(intent) is dict and intent.get('original') == asdict(original),
                    'foo_linear_terminal_policy_original')
            pin = pinned_sha(intent['policy_sha256'])
        else:
            pin = selected
        row = protected_record(directory / ('policy-' + pin + '.json'))
        require(type(row) is dict and set(row) == {'schema', 'installation_sha256', 'project_id',
                    'team_id', 'repository', 'terminal_states', 'marker_prefix'}
                and row['schema'] == _SCHEMA and digest(row) == pin
                and (row['installation_sha256'], row['project_id'], row['team_id'], row['repository'])
                == (installation, project_id, team_id, original.repository)
                and type(row['terminal_states']) is dict and bool(row['terminal_states'])
                and all(type(state) is str and bool(state) and state == state.strip() and _uuid(value)
                        for state, value in row['terminal_states'].items())
                and type(row['marker_prefix']) is str and 0 < len(row['marker_prefix']) <= 40
                and row['marker_prefix'] == row['marker_prefix'].strip(),
                'foo_linear_terminal_policy_pin')
        target = row['terminal_states'].get(original.target_state)
        require(_uuid(target), 'foo_linear_terminal_policy_target')
        marker = {'id': str(UUID(hex=digest({'native_terminal_marker':original.operation})[:32], version=4)),
                  'name':f"{row['marker_prefix']} {original.issue_identifier} · {original.operation[:12]}",
                  'description':f'Exact Stokowski state assignment for {original.issue_identifier} original {original.operation}',
                  'isGroup':False, 'retiredAt':None, 'team':{'id':team_id}}
        if retained:
            require(read_journal(original.operation + '.1') == intent, 'foo_linear_terminal_policy_changed')
        return pin, target, marker

    return (lambda original: resolve(original, retained=False),
            lambda original: resolve(original, retained=True))
