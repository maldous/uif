"""Render the approved native project roster without changing native scheduling."""

import json
from pathlib import PurePosixPath
import re


WORKFLOW_MEMBER = 'workflow/workflow.yaml'
LEDGER_MEMBER = 'venv/lib/python3.12/site-packages/stokowski/ledger.py'
CODEX_POLICY_MEMBER = 'selector-v1/workers-ai-parked.json'


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate workflow key')
        result[key] = value
    return result


def _object(raw):
    if type(raw) is not bytes:
        raise ValueError('expected exact offline input bytes')
    value = json.loads(raw, object_pairs_hook=_pairs)
    if type(value) is not dict:
        raise ValueError('expected native workflow object')
    return value


def identifiers(names):
    if type(names) not in (tuple, list) or not names or any(
            type(name) is not str or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', name)
            for name in names) or len(names) != len(set(names)):
        raise ValueError('expected distinct protected native project names')
    return frozenset(names)


def render_codex_polling_policy(baseline, workflow):
    """Keep the Codex-only project allowlist aligned with the selected workflow."""
    policy = _object(baseline)
    roster = _object(workflow)['projects']
    if (policy.get('provider_mode') != 'codex' or 'credentials' in policy
            or 'workers_ai_strict_free_routes' in policy
            or type(policy.get('accounts')) is not dict
            or type(roster) is not list
            or any(type(row) is not dict or type(row.get('paused')) is not bool for row in roster)):
        raise ValueError('expected Codex-only policy and reviewed polling workflow')
    active = identifiers([row['name'] for row in roster if not row['paused']])
    if not active <= policy['accounts'].keys():
        raise ValueError('enabled project absent from enrolled policy accounts')
    policy['projects'] = sorted(active)
    return (json.dumps(policy, sort_keys=True, separators=(',', ':'), allow_nan=False).encode(), 0o444)


def render_polling_members(baseline, roster, enabled, prompts, *, max_concurrent_agents=None,
                           project_caps=None):
    """Supply already verified native project blocks, not inferred scopes or roots.

    The baseline and roster are strict JSON (the pinned YAML parser accepts it).
    A pinned project_caps mapping overrides only enabled project limits within
    the shared pool. Omitting it preserves the original limits.
    No network, discovery, approval, or edits to the installed runtime occur.
    """
    before = _object(baseline)
    rows = _object(roster)
    live = identifiers(enabled)
    if not live <= identifiers(list(rows)) or type(before.get('projects')) is not list:
        raise ValueError('enabled project absent from approved roster')
    previous = {row['name']: row for row in before['projects']}
    if (len(previous) != len(before['projects']) or not previous.keys() <= rows.keys()
            or type(before.get('agent')) is not dict or type(before.get('states')) is not dict):
        raise ValueError('baseline project roster or defaults cannot be reproduced')
    if max_concurrent_agents is not None:
        if type(max_concurrent_agents) is not int or not 1 <= max_concurrent_agents <= 64:
            raise ValueError('expected reviewed agent capacity within the existing Foo policy ceiling')
        before['agent']['max_concurrent_agents'] = max_concurrent_agents
    if project_caps is not None:
        ceiling = before['agent'].get('max_concurrent_agents')
        if (type(project_caps) is not dict or not project_caps or not project_caps.keys() <= live
                or type(ceiling) is not int or not 1 <= ceiling <= 64
                or any(type(cap) is not int or not 1 <= cap <= ceiling for cap in project_caps.values())):
            raise ValueError('expected enabled project caps within the reviewed shared ceiling')
    projects, slugs, roots = [], set(), set()
    references = set()

    def referenced(value):
        names = [value] if type(value) is str else value
        if names is not None:
            if type(names) is not list:
                raise ValueError('invalid prompt references')
            for name in names:
                if type(name) is not str or not re.fullmatch(r'prompts/[a-zA-Z0-9_.-]+\.md', name):
                    raise ValueError('unsupported workflow-relative prompt')
                references.add(name)

    def states(value):
        if type(value) is not dict:
            raise ValueError('expected explicit ordered inline stages')
        for item in value.values():
            referenced(item.get('prompt'))

    states(before['states'])
    for name, row in rows.items():
        if (type(row) is not dict or row.get('name') != name or 'workflows' in row
                or set(row.get('tracker', {})) - {'kind', 'project_slug'}):
            raise ValueError('invalid or credential-bearing approved native project')
        tracker = row['tracker']
        slug = tracker.get('project_slug')
        if tracker.get('kind') != 'linear' or type(slug) is not str or not re.fullmatch('[a-z0-9-]+', slug):
            raise ValueError('invalid approved Linear project slug')
        root = row['workspace']['root']
        path = PurePosixPath(root)
        if (not path.is_absolute() or str(path) != root or '..' in path.parts or root == '/'
                or slug in slugs or root in roots or any(
                    path in other.parents or other in path.parents for other in map(PurePosixPath, roots))):
            raise ValueError('native project identities and workspace roots must be distinct')
        slugs.add(slug)
        roots.add(root)
        if name in previous:
            old = dict(previous[name])
            # The protected launcher already injects the same credential in
            # memory; the candidate does not need or retain a tracker api_key.
            old['tracker'] = {k: v for k, v in old['tracker'].items() if k != 'api_key'}
            if {k: v for k, v in old.items() if k != 'paused'} != {
                    k: v for k, v in row.items() if k != 'paused'}:
                raise ValueError('changed an existing project binding')
        item = dict(row, paused=name not in live)
        if project_caps is not None and name in project_caps:
            item['max_concurrent'] = project_caps[name]
        if 'states' in item:
            states(item['states'])
        referenced(item.get('prompts', {}).get('global_prompt'))
        projects.append(item)
    if set(prompts) != references or any(type(raw) is not bytes or not raw for raw in prompts.values()):
        raise ValueError('unverified or incomplete exact prompt members')
    # Python preserves input declaration order, including the native entry stage.
    before['projects'] = projects
    workflow = (json.dumps(before, indent=2, ensure_ascii=False, allow_nan=False) + '\n').encode()
    return {WORKFLOW_MEMBER: (workflow, 0o444),
            **{f'workflow/{name}': (raw, 0o444) for name, raw in sorted(prompts.items())}}
