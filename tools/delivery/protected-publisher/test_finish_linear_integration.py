from custody_receiver import Authority, Receiver, CustodyError
import contextlib, hashlib, io, json, runpy, tempfile, unittest
from pathlib import Path
import sqlite3
from unittest.mock import patch

ROOT=Path(__file__).parent
URL='https://github.com/maldous/uif/pull/101'
ISSUE='00000000-0000-0000-0000-000000000001'
BRANCH='feature/uif-9-test'
HEAD='b'*40
MERGE='c'*40
EVENT=('UIF-9','run-abc', ISSUE, 'approved scope')

class Lost(RuntimeError): pass

class World:
    def __init__(self, root):
        self.temp=Path(root); self.links=set(); self.state='In Review'; self.effects=[]
        self.fault=None
        self.pub_calls=0
        hook=ROOT/'finish-document'
        self.finish=runpy.run_path(str(hook))['finish']
        self.run={'Identifier':'UIF-9','runID':'run-abc','Status':'succeeded',
            'Kind':None,'branchName':BRANCH,'Title':'Evidence'}
        self.original={'Identifier':'UIF-9','ID':ISSUE,'Title':'Evidence',
            'Description':'approved scope'}
        (self.temp/'101.json').write_text('{}')
    def send(self, name, apply):
        self.effects.append(name)
        fault=self.fault if self.fault and self.fault[0]==name else None
        if fault: self.fault=None
        if not fault or fault[1]=='after': apply()
        if fault: raise Lost(name)
    def linear(self, query, **vs):
        assert vs['id']==ISSUE
        if 'mutation' in query:
            assert vs['url']==URL
            self.send('attach',lambda:self.links.add(URL))
            return {}
        return dict(viewer={'id':'owner'},issue={
          'creator':{'id':'owner'},'history':{'nodes':[],'pageInfo':{'hasNextPage':False}},
          'id':ISSUE,'identifier':'UIF-9','team':{'key':'UIF'},'project':{'slugId':'21558318e036'},
          'archivedAt':None,'trashed':False,'title':'Evidence','description':'approved scope',
          'branchName':BRANCH,'assignee':None,'delegate':None,'state':{'name':self.state},
          'attachments':{'nodes':[{'url':n} for n in self.links],'pageInfo':{'hasNextPage':False}},
          'children':{'nodes':[],'pageInfo':{'hasNextPage':False}},
          'inverseRelations':{'nodes':[],'pageInfo':{'hasNextPage':False}}})
    def operator(self, endpoint, **kw):
        if endpoint=='state': return {'paused':[], 'running':[], 'retrying':[]}
        assert kw==dict(data={'state':'Done'},method='PATCH')
        self.send('done',lambda:setattr(self,'state','Done'))
    def publish(self, *a, **k):
        self.pub_calls+=1
        return {'pr':101,'merge':MERGE}
    def go(self, **options):
        pub={'publish':self.publish, 'api':lambda *a:[{'number':101,'merged_at':'yes'}],
          'RECEIPTS':self.temp,'prior_receipt':lambda *a:dict(base='a'*40,head=HEAD,tree='d'*40),
          'READER':'mock', 'run':lambda *a:json.dumps({'merge':MERGE})}
        with patch.dict(self.finish.__globals__, pub=pub, latest=lambda:{'UIF-9':self.run},
          read=lambda _:{'Issues':{ISSUE:self.original}}, pending=lambda _ :False,
          operator=self.operator,linear=self.linear,index_settled=lambda *a,**k:None
          ), contextlib.redirect_stdout(io.StringIO()):
            return self.finish(BRANCH,'a'*40,HEAD,None,'d'*40,event=EVENT,**options)

ACTION=("linear-publication",ISSUE,"run-abc",BRANCH,HEAD,MERGE)
ATTACH=(*ACTION,"attachment",URL)
DONE=(*ACTION,"state","Done")

class Integration(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.w=World(d.name)
        self.w.finish=runpy.run_path(str(Path(__file__).with_name("finish-document")))["finish"]
        base=self.w.linear
        def accepted(query, **vs):
            result=base(query,**vs)
            if "mutation" in query:return {"attachmentLinkGitHubPR":{"success":True}}
            return result
        self.w.linear=accepted
        self.t=1
        self.authority=Authority(Path(d.name),clock=lambda:self.t,boot_id="test")
        self.rx=Receiver(self.authority,self.authority.acquire("author-A",eligible=True,ttl_seconds=1))

    def successor(self):
        self.t+=2
        self.rx=Receiver(self.authority,self.authority.acquire("author-B",eligible=True,ttl_seconds=1))

    def go(self, **kw):
        return self.w.go(effect_receiver=self.rx,**kw)

    def test_unbound_refuses_before_publication_or_linear_mutation(self):
        with self.assertRaisesRegex(SystemExit,"receiver not bound"):self.w.go()
        self.assertFalse(self.w.effects)
        self.assertEqual(self.w.pub_calls,0)

    def test_fresh_success_binds_exact_keys(self):
        self.go()
        self.assertEqual([self.rx.inspect(k) for k in (ATTACH,DONE)],["settled","settled"])
        self.assertEqual(self.w.effects,["attach","done"])

    def test_unknown_attachment_does_not_resend_after_unobservable_read(self):
        self.w.fault=("attach","before")
        with self.assertRaises(Lost):self.go()
        self.successor()
        with self.assertRaisesRegex(SystemExit,"effect unconfirmed"):self.go()
        self.assertEqual(self.w.effects,["attach"])
        self.assertEqual(self.rx.inspect(ATTACH),"sending")

    def evidence(self,operation):
        with sqlite3.connect(self.authority.db_path) as db:
            return db.execute("SELECT receipt FROM intent WHERE op=?",
                              (json.dumps(operation,separators=(",",":")),)).fetchone()[0]

    def test_visible_same_url_and_verified_original_is_observed_not_attributed(self):
        self.w.fault=("attach","after")
        with self.assertRaises(Lost):self.go()
        self.successor()
        self.go()
        self.assertEqual(self.w.effects,["attach","done"])
        self.assertIn("observed",self.evidence(ATTACH))

    def test_unknown_done_not_resent_and_exact_receipt_recovers(self):
        self.w.fault=("done","before")
        with self.assertRaises(Lost):self.go()
        self.successor()
        with self.assertRaisesRegex(SystemExit,"effect unconfirmed"):self.go()
        self.assertEqual(self.w.effects,["attach","done"])

    def test_done_after_exact_original_merge_is_observed_never_resent(self):
        self.w.fault=("done","after")
        with self.assertRaises(Lost):self.go()
        self.successor()
        result=self.go()
        self.assertEqual(result["action"],"no replay")
        self.assertEqual(self.w.effects,["attach","done"])
        self.assertIn("observed",self.evidence(DONE))

    def test_explicitly_unsent_can_only_send_once_under_successor(self):
        old=self.rx
        self.assertTrue(old.reserve(ATTACH))
        self.successor()
        with self.assertRaises(CustodyError):
            self.w.go(effect_receiver=old)
        self.go()
        self.assertEqual(self.w.effects,["attach","done"])

    def test_independent_issue_can_progress_while_original_unknown(self):
        self.w.fault=("attach","before")
        with self.assertRaises(Lost):self.go()
        self.successor()
        other=(*ATTACH[:1],"different-issue",*ATTACH[2:])
        writes=[]
        self.assertEqual(self.rx.perform(other,lambda:writes.append(other),verify=lambda key:key),other)
        self.assertEqual(writes,[other])
        self.assertEqual(self.rx.inspect(ATTACH),"sending")
