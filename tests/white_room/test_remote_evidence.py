import copy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import unittest
from uuid import uuid4
if __package__:
    from .fixture_identities import BLOCKER_KEY, CROSS_TEAM_KEY, MAIN_KEY, OTHER_KEY, OTHER_REPOSITORY, REPOSITORY
else:
    from fixture_identities import BLOCKER_KEY, CROSS_TEAM_KEY, MAIN_KEY, OTHER_KEY, OTHER_REPOSITORY, REPOSITORY


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'tools'/'white_room'))
from remote_evidence import ProjectScope, Target, ReadFailure, reconstruct, sha
from check import digest, evaluate

A, B, C = 'a'*40, 'b'*40, 'c'*40
TEAM = str(uuid4())
WORKSPACE_ID = str(uuid4())
PROJECT_ID = str(uuid4())
ISSUE_UUID = str(uuid4())
OTHER_ISSUE_UUID = str(uuid4())
OTHER_TEAM = str(uuid4())
OTHER_PROJECT_ID = str(uuid4())
NOW = datetime(2026, 11, 9, 12, tzinfo=timezone.utc)
SCOPE = ProjectScope(REPOSITORY, 'develop', 'uif', 'cloud', WORKSPACE_ID, TEAM, PROJECT_ID)
ISSUE_IDS = {MAIN_KEY: ISSUE_UUID, BLOCKER_KEY: str(uuid4()), OTHER_KEY: str(uuid4()),
             CROSS_TEAM_KEY: str(uuid4())}

def work(key=MAIN_KEY):
    return dict(id=key, uuid=ISSUE_IDS[key], workspaceId=WORKSPACE_ID, teamId=TEAM,
                projectId=PROJECT_ID, assigneeId=None, statusType='triage',
                title='Scope',description='Private prose, not output',updatedAt=NOW.isoformat(),
                relations={'blockedBy':[]},relations_complete=True)

class Fake:
    def __init__(self):
        self.calls=[]
        self.responses={
          'github.branch':dict(name='develop',commit={'sha':B}),
          'github.commit':dict(sha=A,tree={'sha':C}),
          'github.pr':dict(number=8,merged=True,state='closed',merge_commit_sha=A,
             base={'repo':{'full_name':REPOSITORY},'ref':'develop','sha':C},head={'sha':B}),
          'github.compare':dict(status='ahead',base_commit={'sha':A},merge_base_commit={'sha':A},commits=[{'sha':B}]),
          'linear.issue':work()}
        self.change=None
    def read(self, kind, target):
        self.calls.append((kind,copy.deepcopy(target)))
        d=copy.deepcopy(self.responses[kind])
        if isinstance(d,Exception): raise d
        if self.change: d=self.change(kind,target,d,self.calls)
        return d

class RemoteEvidence(unittest.TestCase):
    def setUp(self):
        self.target = Target('d' * 64, A, MAIN_KEY, TEAM, PROJECT_ID, 8,
                             REPOSITORY, 'develop', 'uif', 'cloud', SCOPE, ISSUE_UUID)
        self.reader=Fake()
    def run_adapter(self): return reconstruct(self.target,self.reader,lambda:NOW)
    def inconclusive(self):
        result=self.run_adapter();self.assertEqual(result['status'],'inconclusive');self.assertEqual(result['observations'],[]);return result
    def test_exact_reads_and_no_authority(self):
        result=self.run_adapter();self.assertEqual(result['status'],'observed')
        self.assertEqual([x[0] for x in self.reader.calls],['github.branch','github.commit','github.pr','github.compare','linear.issue','github.branch','github.pr','linear.issue'])
        self.assertEqual(self.reader.calls[3][1],{'repository':REPOSITORY,'base':A,'head':B})
        self.assertEqual(len(result['receipts']),8)
        for key in ('execution_authorized','runtime_readiness_verified','saved_json_is_authenticated','discovery_complete'):self.assertIs(result[key],False)
        for key in ('ownership','checkpoint','pending_operations'):self.assertEqual(result[key],{'state':'unknown'})
        self.assertNotIn('recovery',result)
    def test_explicit_scope_mismatch_refused_before_read(self):
        target = self.target
        cases = [
            ('repository', OTHER_REPOSITORY), ('ref', 'main'),
            ('profile', 'foo'), ('project', 'other'),
            ('linear_team_id', OTHER_TEAM), ('linear_project_id', OTHER_PROJECT_ID),
            ('linear_project_id', None), ('issue', 'invalid'),
            ('issue_uuid', None), ('issue_uuid', 'invalid'),
        ]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                reader = Fake()
                with self.assertRaises(ValueError):
                    reconstruct(replace(target, **{field: value}), reader, lambda: NOW)
                self.assertEqual(reader.calls, [])

    def test_explicit_scope_valid_binding_uses_stub_readers(self):
        reader = Fake()
        result = reconstruct(self.target, reader, lambda: NOW)
        self.assertEqual(result['status'], 'observed')
        self.assertEqual(result['repository'], REPOSITORY)
        self.assertEqual(result['project'], 'uif')
        self.assertEqual(result['profile'], 'cloud')
        self.assertEqual(result['work']['project_id'], PROJECT_ID)
        self.assertEqual(result['work']['uuid'], ISSUE_UUID)
        self.assertEqual(result['work']['workspace_id'], WORKSPACE_ID)
        self.assertEqual([kind for kind, _ in reader.calls],
                         ['github.branch', 'github.commit', 'github.pr', 'github.compare',
                          'linear.issue', 'github.branch', 'github.pr', 'linear.issue'])
        self.assertEqual(reader.calls[0][1], {'repository': REPOSITORY, 'ref': 'develop'})
        self.assertEqual(reader.calls[4][1], {'id': MAIN_KEY})

    def test_explicit_scope_response_identity_mismatch_is_inconclusive(self):
        for field, value in [('teamId', OTHER_TEAM), ('projectId', OTHER_PROJECT_ID),
                             ('id', BLOCKER_KEY), ('uuid', OTHER_ISSUE_UUID),
                             ('workspaceId', OTHER_TEAM)]:
            with self.subTest(field=field):
                reader = Fake()
                reader.responses['linear.issue'][field] = value
                result = reconstruct(self.target, reader, lambda: NOW)
                self.assertEqual(result['status'], 'inconclusive')
                self.assertEqual(result['observations'], [])
                self.assertEqual(result['failed_read_kind'], 'linear.issue')

    def test_explicit_null_and_empty_description_are_distinct(self):
        hashes = {}
        for description in (None, '', 'Private prose'):
            reader = Fake()
            reader.responses['linear.issue']['description'] = description
            result = reconstruct(self.target, reader, lambda: NOW)
            self.assertEqual(result['status'], 'observed')
            hashes[description] = result['work']['scope_sha256']
            self.assertEqual(hashes[description],
                             sha({'title': 'Scope', 'description': description}))
            self.assertFalse(result['execution_authorized'])
            self.assertNotIn('description', result['work'])
        self.assertEqual(len(set(hashes.values())), 3)

    def test_missing_or_invalid_description_and_title_remain_inconclusive(self):
        for field, invalid in [('description', 0), ('description', False),
                               ('description', []), ('description', {}),
                               ('title', None), ('title', 0)]:
            with self.subTest(field=field, invalid=invalid):
                self.reader = Fake()
                self.reader.responses['linear.issue'][field] = invalid
                result = self.inconclusive()
                self.assertEqual(result['failed_read_kind'], 'linear.issue')
                self.assertNotIn('work', result)
        for field in ('description', 'title'):
            with self.subTest(missing=field):
                self.reader = Fake()
                del self.reader.responses['linear.issue'][field]
                self.inconclusive()

    def test_null_empty_movement_refuses_work_and_dependency_snapshot(self):
        for initial, later in [(None, ''), ('', None)]:
            for dependency in (False, True):
                with self.subTest(initial=initial, later=later, dependency=dependency):
                    self.reader = Fake()
                    key = BLOCKER_KEY if dependency else self.target.issue
                    if dependency:
                        self.reader.responses['linear.issue']['relations']['blockedBy'] = [{'id': key}]
                    def change(kind, target, data, calls):
                        if kind == 'linear.issue' and target['id'] == key:
                            if dependency:
                                data = work(key)
                            count = sum(k == kind and t['id'] == key for k, t in calls)
                            data['description'] = initial if count == 1 else later
                        return data
                    self.reader.change = change
                    result = self.inconclusive()
                    self.assertEqual(sum(k == 'linear.issue' and t['id'] == key
                                         for k, t in self.reader.calls), 2)
                    self.assertNotIn('work', result)
                    self.assertNotIn('dependencies', result)
                    self.assertFalse(result['execution_authorized'])

    def test_wrong_caller_target_refused_before_read(self):
        for field,value in [('repository',OTHER_REPOSITORY),('profile','foo'),('project','other'),('ref','main'),('issue','invalid'),('acceptance_pr',True)]:
            target=copy.copy(self.target);object.__setattr__(target,field,value)
            with self.assertRaises(ValueError):reconstruct(target,self.reader,lambda:NOW)
        self.assertEqual(self.reader.calls,[])
    def test_wrong_repo_project_issue_response(self):
        for kind, mutate in [('github.pr',lambda d:d['base']['repo'].update(full_name='wrong/repo')),
                             ('linear.issue',lambda d:d.update(projectId=TEAM)),
                             ('linear.issue',lambda d:d.update(id=OTHER_KEY))]:
            with self.subTest(kind=kind):
                self.reader=Fake();mutate(self.reader.responses[kind]);self.inconclusive()
    def test_branch_movement(self):
        self.reader.change=lambda k,t,d,c: dict(name='develop',commit={'sha':C}) if k=='github.branch' and len(c)>1 else d
        self.inconclusive()
    def test_pr_movement(self):
        def change(k,t,d,c):
            if k=='github.pr' and len(c)>4:d['head']['sha']=C
            return d
        self.reader.change=change;self.inconclusive()
    def test_issue_owner_scope_and_dependencies_movement(self):
        for field,value in [('assigneeId',TEAM),('description','changed'),('relations',{'blockedBy':[{'id':BLOCKER_KEY}]})]:
            with self.subTest(field=field):
                self.reader=Fake()
                def change(k,t,d,c):
                    if k=='linear.issue' and len(c)>5:d[field]=value
                    return d
                self.reader.change=change;self.inconclusive()
    def test_dependencies_read_twice_and_change_detected(self):
        self.reader.responses['linear.issue']['relations']['blockedBy']=[{'id':CROSS_TEAM_KEY}]
        def change(k,t,d,c):
            if k=='linear.issue' and t['id']==CROSS_TEAM_KEY:
                d=work(CROSS_TEAM_KEY)
                if len(c)>8:d['statusType']='completed'
            return d
        self.reader.change=change;self.inconclusive()
        self.assertEqual(sum(t.get('id')==CROSS_TEAM_KEY for k,t in self.reader.calls),2)
    def test_reopened_blocker_invalidates_snapshot(self):
        self.reader.responses['linear.issue']['relations']['blockedBy']=[{'id':CROSS_TEAM_KEY}]
        def change(k,t,d,c):
            if k=='linear.issue' and t['id']==CROSS_TEAM_KEY:
                d=work(CROSS_TEAM_KEY)
                d['relations']['blockedBy']=[{'id':MAIN_KEY}]
                d['statusType']='started' if len(c)>8 else 'completed'
            return d
        self.reader.change=change
        result=self.inconclusive()
        self.assertFalse(result['execution_authorized'])
        self.assertEqual(sum(t.get('id')==CROSS_TEAM_KEY for k,t in self.reader.calls),2)
    def test_denial_timeout_no_retry_or_fallback(self):
        for category in ['denied','timeout','unavailable']:
            self.reader=Fake();self.reader.responses['github.branch']=ReadFailure(category)
            self.assertEqual(self.inconclusive()['reason'],category)
            self.assertEqual(len(self.reader.calls),1)
    def test_error_body_not_leaked(self):
        self.reader.responses['github.branch']=RuntimeError('SECRET-token')
        self.assertNotIn('SECRET',json.dumps(self.inconclusive()))
    def test_missing_partial_response(self):
        for kind in self.reader.responses:
            self.reader=Fake();self.reader.responses[kind]={};self.inconclusive()
    def test_missing_dependencies_is_unknown(self):
        del self.reader.responses['linear.issue']['relations'];self.inconclusive()
    def test_oversized_response_is_unknown(self):
        self.reader.responses['github.branch']['extra']='x'*262144;self.inconclusive()
    def test_secret_extra_fields_and_source_url_not_propagated(self):
        for data in self.reader.responses.values():data.update(secret='SECRET',source='https://evil.invalid/SECRET',authenticated=True)
        encoded=json.dumps(self.run_adapter());self.assertNotIn('SECRET',encoded);self.assertNotIn('evil.invalid',encoded)
    def test_unmerged_pr_not_source_acceptance(self):
        self.reader.responses['github.pr']['merged']=False;self.inconclusive()
    def test_diverged_and_partial_compare_refused(self):
        for changes in [{'status':'diverged'},{'commits':[]},{'commits':[{'sha':C}]}]:
            self.reader=Fake();self.reader.responses['github.compare'].update(changes);self.inconclusive()
    def test_identical_compare(self):
        self.reader.responses['github.branch']['commit']['sha']=A
        self.reader.responses['github.compare'].update(status='identical',commits=[])
        self.assertEqual(self.run_adapter()['status'],'observed')
    def test_expired_or_backwards_clock(self):
        for offset in [-1,301]:
            times=iter([NOW,NOW+timedelta(seconds=offset)])
            r=reconstruct(self.target,self.reader,lambda:next(times));self.assertEqual(r['status'],'inconclusive')
    def test_partial_dependencies_refused(self):
        for changes in [{'relations_complete':False},{'relations':{'blockedBy':[],'pageInfo':{'hasNextPage':True},'totalCount':10}},{'relations':{'blockedBy':[],'totalCount':1}}]:
            self.reader=Fake();self.reader.responses['linear.issue'].update(changes);self.inconclusive()
    def test_missing_completeness_refused(self):
        del self.reader.responses['linear.issue']['relations_complete'];self.inconclusive()
    def test_reader_cannot_mutate_receipt_targets(self):
        def change(k,t,d,c):
            t['connector_auth']='SECRET'
            return d
        self.reader.change=change
        r=self.run_adapter();self.assertEqual(r['status'],'observed');self.assertNotIn('SECRET',json.dumps(r))
    def test_clock_must_be_monotonic_within_window(self):
        times=iter([NOW,NOW+timedelta(seconds=240),NOW+timedelta(seconds=60)])
        r=reconstruct(self.target,self.reader,lambda:next(times));self.assertEqual(r['status'],'inconclusive')
    def test_issue_citations_without_blocking_relations(self):
        self.reader.responses['linear.issue']['description'] = f'Private prose cites {CROSS_TEAM_KEY}'
        result = self.run_adapter()
        self.assertEqual(result['status'], 'observed')
        self.assertEqual(result['work']['blocked_by'], [])
        self.assertEqual(result['dependencies'], [])

    def assert_snapshot(self, issues, key, *blockers):
        reader = Fake()
        def read(kind, target, data, calls):
            if kind == 'linear.issue':
                return copy.deepcopy(issues[target['id']])
            return data
        reader.change = read
        result = reconstruct(replace(self.target, issue=key, issue_uuid=issues[key]['uuid']), reader, lambda: NOW)
        self.assertEqual(result['status'], 'observed')
        self.assertEqual(result['issue'], key)
        self.assertEqual([t['id'] for k, t in reader.calls if k == 'linear.issue'],
                         [key, *blockers] * 2)
        self.assertEqual(result['work']['blocked_by'], list(blockers))
        views = [result['work'], *result['dependencies']]
        for expected, view in zip([key, *blockers], views, strict=True):
            item = issues[expected]
            self.assertEqual(view, dict(
                id=item['id'], uuid=item['uuid'], workspace_id=WORKSPACE_ID,
                team_id=TEAM, project_id=PROJECT_ID, assignee_id=item['assigneeId'],
                status_type=item['statusType'], updated_at=item['updatedAt'],
                scope_sha256=sha({'title': item['title'], 'description': item['description']}),
                blocked_by=[edge['id'] for edge in item['relations']['blockedBy']]))
        self.assertEqual(result['ownership'], {'state': 'unknown'})
        self.assertIs(result['execution_authorized'], False)
        return result

    def test_reopened_reciprocal_blockers_and_independent_target(self):
        left, right, other = MAIN_KEY, BLOCKER_KEY, OTHER_KEY
        issues = {key: work(key) for key in (left, right, other)}
        issues[left].update(statusType='started', relations={'blockedBy': [{'id': right}]})
        issues[right].update(statusType='completed', relations={'blockedBy': [{'id': left}]},
                             assigneeId=str(uuid4()))
        issues[other]['statusType'] = 'unstarted'
        previous = self.assert_snapshot(issues, left, right)

        issues[right]['statusType'] = 'started'
        current = self.assert_snapshot(issues, left, right)
        self.assertEqual(previous['dependencies'][0]['status_type'], 'completed')
        self.assertEqual(current['dependencies'][0]['status_type'], 'started')
        self.assert_snapshot(issues, right, left)
        self.assert_snapshot(issues, other)

        # The owner removes only the mistaken edge. The remaining blocker is open.
        issues[right]['relations']['blockedBy'] = []
        self.assert_snapshot(issues, right)
        remaining = self.assert_snapshot(issues, left, right)
        self.assertEqual(remaining['dependencies'][0]['status_type'], 'started')
        issues[right]['statusType'] = 'completed'
        closed = self.assert_snapshot(issues, left, right)
        self.assertEqual(closed['dependencies'][0]['status_type'], 'completed')

    def test_stock_contract_stays_blocked(self):
        contract = json.loads((ROOT / 'config/white-room.json').read_text())
        evidence = reconstruct(replace(self.target, contract_sha256=digest(contract)),
                               self.reader, lambda: NOW)
        self.assertEqual(evidence['status'], 'observed')
        report = evaluate(contract, evidence, 'cloud', 'uif', NOW)
        self.assertFalse(report['preflight_passed'])
        self.assertIn({'id': 'linear-access', 'state': 'unknown',
                       'reason': 'declaration is not yet qualified'}, report['checks'])

if __name__=='__main__':unittest.main()
