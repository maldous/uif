"""Read destination evidence under the enrolled Native Linear owner."""
from uuid import UUID

from .handoff_store import Hold, require
from .stokowski_native_terminal_settlement import NativeTerminalOriginal

_VIEWER = 'query UIFTerminalViewer{viewer{id}}'
_ISSUE = '''query UIFTerminalIssue($id:String!,$after:String){
 issue(id:$id){id identifier updatedAt project{id} team{id} state{id name type}
 labels(first:250){nodes{id} pageInfo{hasNextPage}}
 history(first:100,after:$after){nodes{id updatedAt actorId fromStateId toStateId addedLabelIds}
 pageInfo{hasNextPage endCursor}}}}'''
_MARKER = '''query UIFTerminalMarker($id:ID!){
 issueLabels(filter:{id:{eq:$id}},first:2){
 nodes{id name description isGroup retiredAt team{id}} pageInfo{hasNextPage}}}'''


def _uuid(value):
    try:
        return type(value) is str and str(UUID(value)) == value
    except ValueError:
        return False


def bind_foo_linear_terminal_destination(*, query_owner, project_id, team_id, resolve_policy):
    """No generic query port is returned; all three queries are read-only and fixed."""
    require(callable(query_owner) and callable(resolve_policy) and _uuid(project_id) and _uuid(team_id),
            'foo_linear_terminal_destination_binding')

    async def observe(original):
        require(type(original) is NativeTerminalOriginal and original.project == 'UIF'
                and original.repository == 'maldous/uif' and _uuid(original.issue_id),
                'foo_linear_terminal_destination_original')
        selected = resolve_policy(original)
        _, _, marker = selected
        require(type(marker) is dict and _uuid(marker.get('id'))
                and marker.get('team') == {'id':team_id}, 'foo_linear_terminal_destination_policy')
        viewer = await query_owner(_VIEWER, {})
        actor = viewer.get('viewer', {}).get('id')
        require(_uuid(actor), 'foo_linear_terminal_destination_actor')
        cursor, history, stable = None, {}, None
        cursors = set()
        for _ in range(20):
            body = await query_owner(_ISSUE, {'id': original.issue_id, 'after': cursor})
            issue = body.get('issue')
            require(type(issue) is dict
                    and (issue.get('id'), issue.get('identifier'), issue.get('project'), issue.get('team')) ==
                    (original.issue_id, original.issue_identifier, {'id':project_id}, {'id':team_id}),
                    'foo_linear_terminal_issue_scope')
            require(issue.get('labels', {}).get('pageInfo', {}).get('hasNextPage') is False,
                    'foo_linear_terminal_labels_incomplete')
            snapshot = {key: value for key, value in issue.items() if key != 'history'}
            require(stable is None or stable == snapshot, 'foo_linear_terminal_issue_changed')
            stable = snapshot
            page = issue['history']
            for row in page['nodes']:
                require(type(row.get('id')) is str and row['id'] not in history,
                        'foo_linear_terminal_history_ambiguous')
                history[row['id']] = row
            more = page['pageInfo']['hasNextPage']
            require(type(more) is bool, 'foo_linear_terminal_history_page')
            if not more:
                break
            cursor = page['pageInfo']['endCursor']
            require(type(cursor) is str and bool(cursor) and cursor not in cursors,
                    'foo_linear_terminal_history_cursor')
            cursors.add(cursor)
        else:
            raise Hold('foo_linear_terminal_history_incomplete')
        result = (await query_owner(_MARKER, {'id':marker['id']}))['issueLabels']
        require(result['pageInfo']['hasNextPage'] is False and result['nodes'] == [marker]
                and resolve_policy(original) == selected, 'foo_linear_terminal_marker_changed')
        return actor, {'issue':stable, 'history':history}, marker

    return observe
