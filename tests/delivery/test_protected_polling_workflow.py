import ast
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

SOURCE = Path(__file__).resolve().parents[2] / 'tools/delivery'
with patch.object(sys, 'path', [str(SOURCE), *sys.path]):
    from compose_forward_normal_launch import bind_polling_workflow
    from render_protected_polling_workflow import WORKFLOW_MEMBER, render_codex_polling_policy, render_polling_members


STAGE = '/opt/uif-stokowski/uif-normal-polling-fixture'
LEDGER = '/private/retained/.stokowski/ledger.jsonl'
LEDGER_SOURCE = (b'DEFAULT_LEDGER_PATH = Path(".stokowski") / "ledger.jsonl"\n'
                 b'rel if rel.is_absolute() else base / rel\n')
ENTRY = '''def app():
    _NativeSinks(orchestrator, _RemoteComposition)
    runpy.run_module("stokowski",run_name="__main__")
'''
PROMPTS = {'prompts/read.md': b'read\n', 'prompts/tenant.md': b'tenant\n'}


def identity(name, slug):
    return {'name': name, 'tracker': {'kind': 'linear', 'project_slug': slug},
            'workspace': {'root': '/private/verified/' + slug},
            'prompts': {'global_prompt': ['prompts/tenant.md']}}


def raw(value):
    return json.dumps(value).encode()


def inputs():
    baseline = {'agent': {'max_concurrent_agents': 6},
                'projects': [identity('OffMenu', 'offmenu')],
                'states': {'investigate': {'runner': 'codex', 'permission_mode': 'plan',
                           'prompt': 'prompts/read.md', 'transitions': {'complete': 'done'}},
                           'done': {'type': 'terminal', 'linear_state': 'terminal'},
                           'assess': {'runner': 'codex', 'prompt': 'prompts/read.md'}}}
    roster = {i['name']: i for i in (identity('OffMenu', 'offmenu'), identity('UIF', 'uif'),
                                    dict(identity('NewProject', 'new'), paused=False))}
    return baseline, roster


class ProtectedPollingWorkflowTest(unittest.TestCase):
    def test_enabled_pollers_are_also_in_the_codex_only_allowlist(self):
        baseline, roster = inputs()
        workflow = render_polling_members(raw(baseline), raw(roster), ('UIF', 'OffMenu'), PROMPTS)
        policy = {'provider_mode': 'codex', 'projects': ['OffMenu'],
                  'accounts': {project: project for project in roster}, 'admissions': {}}
        member, mode = render_codex_polling_policy(raw(policy), workflow[WORKFLOW_MEMBER][0])
        self.assertEqual(json.loads(member), {**policy, 'projects': ['OffMenu', 'UIF']})
        self.assertEqual(mode, 0o444)

    def test_roster_preserves_declaration_cap_and_forces_unselected_paused(self):
        baseline, roster = inputs()
        first = render_polling_members(raw(baseline), raw(roster), ('UIF', 'OffMenu'), PROMPTS)
        second = render_polling_members(raw(baseline), raw(roster), ('OffMenu', 'UIF'), PROMPTS)
        self.assertEqual(first, second)
        value = json.loads(first[WORKFLOW_MEMBER][0])
        self.assertEqual(list(value['states']), ['investigate', 'done', 'assess'])
        self.assertEqual(value['agent'], baseline['agent'])
        self.assertEqual({r['name']: r['paused'] for r in value['projects']},
                         {'OffMenu': False, 'UIF': False, 'NewProject': True})
        self.assertTrue(all(mode == 0o444 for _, mode in first.values()))

    def test_future_approved_project_is_enabled_and_paused_by_roster_only(self):
        baseline, roster = inputs()
        name = 'FutureTenant'
        roster[name] = identity(name, 'future-tenant')
        enabled = ('OffMenu', 'UIF', name)
        on = render_polling_members(raw(baseline), raw(roster), enabled, PROMPTS)
        off = render_polling_members(raw(baseline), raw(roster), enabled[:-1], PROMPTS)
        effective_on = {r['name']: r for r in json.loads(on[WORKFLOW_MEMBER][0])['projects']}
        effective_off = {r['name']: r for r in json.loads(off[WORKFLOW_MEMBER][0])['projects']}
        self.assertEqual(effective_on[name], dict(roster[name], paused=False))
        self.assertEqual(effective_off[name], dict(roster[name], paused=True))
        self.assertEqual({k: v for k, v in effective_on.items() if k != name},
                         {k: v for k, v in effective_off.items() if k != name})

    def test_missing_prompt_duplicate_roots_custody_drift_and_unknown_enable_reject(self):
        baseline, roster = inputs()
        for changes, selected, prompts in [
            ({}, ('Unknown',), PROMPTS),
            ({}, ('OffMenu',), {}),
            ({'UIF': dict(roster['UIF'], workspace=roster['OffMenu']['workspace'])},
             ('OffMenu',), PROMPTS),
            ({'OffMenu': identity('OffMenu', 'wrong')}, ('OffMenu',), PROMPTS),
            ({'UIF': dict(roster['UIF'], tracker=dict(roster['UIF']['tracker'], api_key='not-a-secret'))},
             ('OffMenu',), PROMPTS),
        ]:
            with self.subTest(changes=changes, selected=selected, prompts=prompts.keys()):
                with self.assertRaises(ValueError):
                    render_polling_members(raw(baseline), raw(dict(roster, **changes)), selected, prompts)

    def test_bound_launcher_cannot_start_inactive_owner_and_preserves_ledger_resolution(self):
        baseline, roster = inputs()
        live = ('OffMenu', 'UIF')
        members = render_polling_members(raw(baseline), raw(roster), live, PROMPTS)
        bundle = bind_polling_workflow(ENTRY, STAGE, members, ledger_source=LEDGER_SOURCE,
                                      ledger_path=LEDGER, enabled=live)
        self.assertIn(sha256(members[WORKFLOW_MEMBER][0]).hexdigest(), bundle)
        calls = []
        class Ledger:
            @classmethod
            def for_workflow(cls, workflow_path, configured=None):
                return configured
        class Owner:
            async def start(self):
                calls.append(self.project_name)
        def run(*args, **kwargs):
            workflow = Path(STAGE) / WORKFLOW_MEMBER
            self.assertEqual(sys.argv[1:], [str(workflow)])
            self.assertEqual(Ledger.for_workflow(workflow), LEDGER)
            self.assertEqual(Ledger.for_workflow(workflow, '/explicit'), '/explicit')
            self.assertIsNone(Ledger.for_workflow(Path('/other/workflow.yaml')))
            for name in roster:
                asyncio.run(Owner.start(SimpleNamespace(project_name=name, workflow_path=workflow)))
            asyncio.run(Owner.start(SimpleNamespace(project_name='NewProject',
                                                    workflow_path=Path('/other/workflow.yaml'))))
        sinks = Mock()
        def read(path, limit):
            member = str(path.relative_to(STAGE))
            if member.endswith('/ledger.py'):
                return LEDGER_SOURCE
            return members[member][0]
        ns = dict(orchestrator=SimpleNamespace(Orchestrator=Owner), _RemoteComposition=object(),
                  _NativeSinks=sinks, _CHash=SimpleNamespace(sha256=sha256), _CRaw=read,
                  runpy=SimpleNamespace(run_module=run), Path=Path, sys=sys)
        exec(compile(ast.parse(bundle), 'fixture-launch', 'exec'), ns)
        argv = sys.argv[:]
        owner_start, ledger = Owner.start, vars(Ledger)['for_workflow']
        with patch.dict(sys.modules, {'stokowski': SimpleNamespace(ledger=SimpleNamespace(Ledger=Ledger))}):
            ns['app']()
        self.assertEqual(calls, ['OffMenu', 'UIF', 'NewProject'])  # last only unrelated workflow
        self.assertEqual(sys.argv, argv)
        self.assertIs(Owner.start, owner_start)
        self.assertIs(vars(Ledger)['for_workflow'], ledger)
        ns['_CRaw'] = lambda path, limit: b'tampered'
        with self.assertRaises(SystemExit):
            ns['app']()
        self.assertEqual(sinks.call_count, 1)
