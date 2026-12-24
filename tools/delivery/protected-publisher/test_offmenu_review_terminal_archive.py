"""Synthetic exact owner archive and Ready self-transition proof."""
import copy,gzip,json,os,tempfile,unittest,runpy
from unittest.mock import patch
from pathlib import Path
from offmenu_review_terminal import canonical,digest
from offmenu_review_terminal_archive import archive_path,publish_archive,ready_scope,working_line

UID='aaaabbbb-cccc-4ddd-8eee-ffffffffffff'; ID='UIF-9001'; RUN='run-'+'2'*16; AUTHOR='run-'+'1'*16; HOST='run-'+'3'*16
STAGE='review:offmenu-reviewer'; SESSION='ses_fixture1'; E='e'*64; V='a'*64; I='b'*64
START='2026-12-23T18:13:21.584Z'; END='2026-12-23T18:15:49.374Z'; UP='2026-12-23T18:13:22.351Z'
LINE=(f'time=2026-12-24T05:13:22.512+11:00 level=INFO msg="orchestrator: issue transitioned" issue_id={UID} issue_identifier={ID} from="In Review" to=Ready').encode()
FAILED=dict(runID=RUN,Identifier=ID,StartedAt=START,FinishedAt=END,Kind='reviewer',Status='failed',nativeOriginalRunID=RUN,nativeClaimStage=STAGE,agentSessionID=SESSION,nativeExitSessionID=SESSION,TurnCount=1,TotalTokens=8)

class Archive(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
    def fresh(self):
        return dict(id=UID,identifier=ID,state='Ready',comments_complete=True,updated_at=UP,
                    comments=[dict(id='fixture-comment',at='2026-12-23T18:12:00.100Z',body_sha256='c'*64,author_sha256='d'*64)])
    def test_exact_ready_metadata_and_later_edit_refusal(self):
        updated,raw=ready_scope(self.fresh(),FAILED,LINE,uid=UID,identifier=ID)
        self.assertEqual(updated,UP);self.assertIn(b'18:12:00.1Z',raw)
        for field,value in (('updated_at','2026-12-23T18:13:22.513Z'),('comments_complete',False),('state','In Review')):
            f=self.fresh();f[field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):ready_scope(f,FAILED,LINE,uid=UID,identifier=ID)
        f=self.fresh();f['comments'][0]['at']='2026-12-23T18:13:22.352Z'
        with self.assertRaises(ValueError):ready_scope(f,FAILED,LINE,uid=UID,identifier=ID)
    def test_complete_reversed_and_tied_timestamp_metadata_only(self):
        f=self.fresh();a=dict(f['comments'][0],id='a',at='2026-12-23T18:12:00.100Z')
        b=dict(a,id='b',at='2026-12-24T05:12:00.1+11:00')
        c=dict(a,id='c',at='2026-12-23T18:13:20Z')
        f['comments']=[c,b,a]
        def observe(value,**kw):return ready_scope(value,FAILED,LINE,uid=UID,identifier=ID,**kw)
        updated,raw=observe(f)
        self.assertEqual(updated,UP)
        self.assertEqual([x['id'] for x in json.loads(raw)],['a','b','c'])
        self.assertEqual(observe(dict(f,comments=[a,b,c])),(updated,raw))
        # Historical monotonic archive ties retain their exact raw order.
        _,old=observe(dict(f,comments=[b,a,c]),archive_order=True)
        self.assertEqual([x['id'] for x in json.loads(old)],['b','a','c'])
        with self.assertRaises(ValueError):observe(f,archive_order=True)
        for comments in ([dict(c,at='2026-12-23T18:13:22.352Z'),a,b],
                         [a,a], [dict(a,at='not-a-time')]):
            with self.subTest(comments=comments),self.assertRaises(ValueError):observe(dict(f,comments=comments))
        with self.assertRaises(ValueError):observe(dict(f,comments_complete=False))
        # Preserve the original admissibility predicate for foreign authors.
        self.assertEqual(len(json.loads(observe(dict(f,comments=[dict(c,at='2026-12-23T18:13:22Z',author_sha256='e'*64),dict(a,author_sha256='e'*64)]))[1])),2)

    def test_rotated_unique_line_and_duplicate_held(self):
        a=self.root/'itervox-2026-12-23T18-20-00.000.log.gz';a.write_bytes(gzip.compress(LINE+b'\n'));a.chmod(0o600)
        b=self.root/'itervox.log';b.write_bytes(b'other complete line\n');b.chmod(0o600)
        self.assertEqual(working_line(self.root,UID,ID,FAILED),LINE)
        b.write_bytes(LINE+b'\n')
        with self.assertRaises(ValueError):working_line(self.root,UID,ID,FAILED)
    def inputs(self):
        route=dict(issue_id=UID,identifier=ID,native_launch={'run_id':AUTHOR},native_stages={STAGE:dict(run_id=RUN,session=SESSION,
                   reviewed_validation_sha=V,reviewed_validation_input_sha=I,reviewed_validation_host_run_id=HOST,reviewed_validation_host_evidence_sha256=E)})
        stage=dict(issue_id=UID,identifier=ID,run_id=AUTHOR,head='a'*40,base='b'*40,tree='c'*40,branch='feature/uif-9001-owner')
        journal=dict(issue_id=UID,run_id=RUN,role_original_run=RUN,phase='reserved',role='review',role_profile='offmenu-reviewer',stage=STAGE,turn=1,session='')
        db,wal=b'synthetic DB actual projector tested separately',b'synthetic WAL'
        packet=dict(session_id=SESSION,error_type='provider.rate-limit',error_status=429,db_sha256=digest(db),wal_sha256=digest(wal))
        p,c,n=b'prepared',b'creation',b'numbered'
        custody=dict(version=1,phase='offmenu-review-terminal-owner-custody',issue_id=UID,identifier=ID,source_run_id=AUTHOR,host_run_id=HOST,host_evidence_sha256=E,
                     operation_key='f'*64,pr_number=363,pr_node='PR_fixture',pr_owner=123,validation_sha256=V,validation_input_sha256=I,
                     head=stage['head'],base=stage['base'],tree=stage['tree'],branch=stage['branch'],live_base=stage['base'],ref_head=stage['head'],
                     state='open',merged=False,draft=False,public_review_count=0,public_review_comment_count=0,merge_intent_count=0,unknown_effect_count=0,
                     controller_observation_sha256='d'*64,create_ref_receipt_sha256='c'*64,prepared_receipt_sha256=digest(p),creation_receipt_sha256=digest(c),numbered_receipt_sha256=digest(n))
        updated,comments=ready_scope(self.fresh(),FAILED,LINE,uid=UID,identifier=ID)
        return dict(route_raw=canonical(route),stage_raw=canonical(stage),journal_raw=canonical(journal),verdict_raw=b'{}\n',branch_before_raw=b'baseline',packet=packet,snapshots=[db,wal],working_raw=LINE,comments_raw=comments,issue_updated_at=updated,prepared_raw=p,creation_raw=c,numbered_raw=n,custody=custody)
    def test_archive_final_exclusive_private_sidecars_idempotent(self):
        kw=self.inputs();sha=publish_archive(self.root,FAILED,**kw);p=archive_path(self.root,UID,RUN)
        self.assertEqual(digest(p.read_bytes()),sha);self.assertEqual(p.stat().st_mode&0o777,0o600)
        receipt=json.loads(p.read_bytes());self.assertEqual(receipt['working_sha256'],digest(LINE))
        self.assertEqual(publish_archive(self.root,FAILED,**kw),sha)
        kw['branch_before_raw']=b'changed baseline'
        with self.assertRaises(ValueError):publish_archive(self.root,FAILED,**kw)
        self.assertEqual(digest(p.read_bytes()),sha)
    def test_failed_or_merged_prior_holds_without_archive(self):
        kw=self.inputs();kw['custody']['merged']=True
        with self.assertRaises(ValueError):publish_archive(self.root,FAILED,**kw)
        self.assertFalse(archive_path(self.root,UID,RUN).exists())
        kw=self.inputs();kw['verdict_raw']=b'{"verdict":"approve"}\n'
        with self.assertRaises(ValueError):publish_archive(self.root,FAILED,**kw)
        self.assertFalse(archive_path(self.root,UID,RUN).exists())

    def test_terminal_successor_shape_and_distinct_original(self):
        from offmenu_review_terminal_archive import selected_terminal_review
        old=dict(run_id=RUN,stage=STAGE,session=SESSION,role_profile='offmenu-reviewer',requested_model='fixture',
                 reviewed_validation_sha=V,reviewed_validation_input_sha=I,
                 reviewed_validation_host_run_id=HOST,reviewed_validation_host_evidence_sha256=E)
        pin=dict(native_launch=dict(run_id=AUTHOR,session='ses_author'),native_stages={STAGE:old})
        self.assertEqual(selected_terminal_review({}),STAGE)
        self.assertEqual(selected_terminal_review(pin),STAGE)
        alias=STAGE+':terminal:'+RUN
        successor=dict(old,run_id='run-'+'4'*16,stage=alias,session='ses_new',
                  reviewed_validation_terminal_run_id=RUN,reviewed_validation_terminal_receipt_sha256='f'*64)
        pin['native_stages'][alias]=successor
        self.assertEqual(selected_terminal_review(pin),alias)
        for k,v in [('run_id',RUN),('session',SESSION),('reviewed_validation_terminal_run_id',HOST),
                    ('reviewed_validation_sha','0'*64),('reviewed_validation_host_run_id',AUTHOR),
                    ('reviewed_validation_terminal_receipt_sha256','bad'),('requested_model','different')]:
            bad=copy.deepcopy(pin);bad['native_stages'][alias][k]=v
            with self.subTest(k=k),self.assertRaises(ValueError):selected_terminal_review(bad)
        bad=copy.deepcopy(pin);bad['native_stages'][STAGE+':terminal:'+HOST]=successor
        with self.assertRaises(ValueError):selected_terminal_review(bad)

    def test_existing_auto_entrypoint_only_terminal_owner_lane(self):
        m=runpy.run_path(str(Path(__file__).parent/'finish-document'));g=m['automatic'].__globals__
        item={'ID':UID,'Identifier':ID,'State':'Ready'};run={'runID':HOST,'Status':'succeeded'};rc=object();calls=[]
        with patch.dict(g,latest=lambda:{ID:run},read=lambda *a:{'Issues':{UID:item}},pending=lambda *a:False,
                        offmenu_ordinary_selected=lambda *a:True,offmenu_terminal_candidate=lambda *a:(FAILED,{},b'route'),
                        produce_offmenu_terminal_archive=lambda i,r,receiver:calls.append((i,r,receiver)) or {'status':'failed-review-owner-archive-retained'},
                        continue_offmenu_original=lambda *a,**k:self.fail('normal PR/validator/settlement reentered'),
                        public_selector=lambda *a:self.fail('other publisher selected')):
            m['automatic'](ID,effect_receiver=rc)
            self.assertEqual(calls,[(item,run,rc)])
        with patch.dict(g,latest=lambda:{ID:run},read=lambda *a:{'Issues':{UID:item}},pending=lambda *a:False,
                        offmenu_ordinary_selected=lambda *a:True,offmenu_terminal_candidate=lambda *a:None,
                        produce_offmenu_terminal_archive=lambda *a,**k:self.fail('no typed terminal candidate'),
                        continue_offmenu_original=lambda *a,**k:self.fail('Ready broad normal publication')):
            m['automatic'](ID,effect_receiver=rc)

    def test_terminal_owner_diagnostics_static_only_and_same_exit(self):
        import contextlib,io
        from offmenu_review_terminal_owner import terminal_owner_diagnostics,prepared_identity
        # Exact allowlist only: no arbitrary message, substring, path or data.
        known=ValueError("terminal original source or develop advanced")
        self.assertEqual(terminal_owner_diagnostics(known)["owner_check"],"pr-source-or-base")
        self.assertEqual(terminal_owner_diagnostics(ValueError("OffMenu validator held: owner enrollment schema"))["owner_check"],"owner-enrollment-schema")
        self.assertEqual(terminal_owner_diagnostics(FileNotFoundError("private path")), {})
        secret="private payload terminal original source or develop advanced"
        self.assertEqual(terminal_owner_diagnostics(ValueError(secret))["owner_check"],"unclassified")
        # A real static check derives its stage from the fixed trusted frame.
        try:
            prepared_identity({}, {}, b"", b"", b"", host_run_id="run-1",host_evidence_sha256="a"*64)
        except ValueError as e:
            self.assertEqual(terminal_owner_diagnostics(e),dict(owner_stage="prepared-original",owner_check="prepared-extent"))
        else:self.fail("expected existing exact refusal")
        m=runpy.run_path(str(Path(__file__).parent/'finish-document'));g=m['automatic'].__globals__
        item={'ID':UID,'Identifier':ID,'State':'Ready'};run={'runID':HOST,'Status':'succeeded'};rc=object();calls=[]
        for error,code in ((known,"pr-source-or-base"),(ValueError(secret),"unclassified")):
            def refuse(i,r,receiver):
                calls.append((i,r,receiver))
                raise error
            capture=io.StringIO()
            with patch.dict(g,latest=lambda:{ID:run},read=lambda *a:{'Issues':{UID:item}},pending=lambda *a:False,
                            offmenu_ordinary_selected=lambda *a:True,offmenu_terminal_candidate=lambda *a:(FAILED,{},b'route'),
                            produce_offmenu_terminal_archive=refuse,
                            continue_offmenu_original=lambda *a,**k:self.fail('normal publication reentered')):
                with contextlib.redirect_stdout(capture),self.assertRaises(SystemExit) as exit:
                    m['automatic'](ID,effect_receiver=rc)
            self.assertEqual(exit.exception.code,1)
            obj=json.loads(capture.getvalue())
            self.assertEqual(obj,dict(issue=ID,run=HOST,held="ValueError",owner_stage="unclassified",owner_check=code))
            self.assertNotIn(secret,capture.getvalue())
        self.assertEqual(calls,[(item,run,rc),(item,run,rc)])

if __name__=='__main__':unittest.main()
