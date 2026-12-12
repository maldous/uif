from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

from uif import stokowski_foo_linear_terminal_destination as M
from uif.handoff_store import Hold
from uif.stokowski_native_terminal_settlement import NativeTerminalOriginal


class LinearDestinationTest(IsolatedAsyncioTestCase):
    def setUp(self):
        ids = [f'{i:08}-1111-4111-8111-111111111111' for i in range(1,6)]
        project, team, self.issue, actor, marker = ids
        self.original = NativeTerminalOriginal('UIF', self.issue, 'UIF-7', 1, 'a'*64, 'maldous/uif',
            'b'*40, 'original', 'c'*64, 'd'*64, 'report', 'Done')
        self.item = {'id':self.issue, 'identifier':'UIF-7', 'project':{'id':project}, 'team':{'id':team},
                     'labels':{'nodes':[{'id':marker}], 'pageInfo':{'hasNextPage':False}}}
        self.marker = {'id':marker, 'team':{'id':team}}
        self.actor = actor
        self.query = AsyncMock()
        self.policy = Mock(return_value=('e'*64, 'target', self.marker))
        self.observe = M.bind_foo_linear_terminal_destination(query_owner=self.query, project_id=project,
                                                              team_id=team, resolve_policy=self.policy)

    def page(self, node, *, more, cursor=None, **changes):
        return {'issue':self.item | changes | {'history':{'nodes':[{'id':node}],
            'pageInfo':{'hasNextPage':more,'endCursor':cursor}}}}

    async def test_uses_immutable_issue_and_enrolled_marker_for_bounded_reads(self):
        self.query.side_effect = [{'viewer':{'id':self.actor}}, self.page('first', more=True, cursor='next'),
            self.page('second', more=False),
            {'issueLabels':{'nodes':[self.marker], 'pageInfo':{'hasNextPage':False}}}]
        actor, evidence, marker = await self.observe(self.original)
        self.assertEqual(actor, self.actor)
        self.assertEqual(marker, self.marker)
        self.assertEqual(tuple(evidence['history']), ('first','second'))
        self.assertEqual(self.query.await_args_list[2].args, (M._ISSUE, {'id':self.issue,'after':'next'}))
        self.assertTrue(all(call.args[0].startswith('query ') for call in self.query.await_args_list))

    async def test_holds_if_issue_changes_during_pagination(self):
        self.query.side_effect = [{'viewer':{'id':self.actor}}, self.page('first', more=True, cursor='next'),
            self.page('second', more=False, updatedAt='changed')]
        with self.assertRaisesRegex(Hold, 'issue_changed'):
            await self.observe(self.original)
        self.assertEqual(self.query.await_count, 3)
