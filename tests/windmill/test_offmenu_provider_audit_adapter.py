"""Synthetic port conformance, not a host implementation or operational grant."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
import os
import tempfile
import threading
import unittest
from unittest.mock import patch
from tools.windmill import offmenu_provider_audit_adapter as a

WAVE=(Path(__file__).resolve().parents[2]/'docs/windmill/offmenu-provider-stat-wave.json').read_bytes()
H=lambda s:a.digest([s])
REG=a.Registration(*(H(k) for k in ['descriptor','policy','same-authority','worker','prior-index','sandbox']))
CTX=object()


class Port:
    def __init__(self):
        self.lock=threading.Lock();self.active=0;self.limit=2;self.third_party=0
        self.by_domain={};self.retired=set();self.completed={};self.jobids={}
        self.peak=0;self.neffect=0;self.nbegin=0;self.now=10;self.generation=7
        self.cgroups_enforced=True;self.test_hook=lambda *_:None
        self.claims=0;self.allow=True;self.barrier=None

    def authorize(self,context,reg,scope,action):
        self.claims+=1
        if context is not CTX or reg!=REG or not self.allow or not self.cgroups_enforced:
            raise ValueError
        return a.Claim(scope.domain,self.generation,H('synthetic metadata operation'),H('old-decisions'),
                       H(scope.issue),H('frozen'),H('boot'),getattr(self,'known_stat',a.ExpectedFile(1,1,scope.original_size,2,2)),0,30_000_000_010)

    def authorize_disclosure(self,context,reg,s,req,binding,claim,projection):
        self.test_hook('before-disclosure',None)
        return context is CTX and self.allow and reg==REG and self.generation==claim.generation and self.now<claim.valid_until_ns

    def observe_only(self,reg,domain,job,req,key,claim):
        self.test_hook('during-lookup',None)
        with self.lock:
            r=self.completed.get(domain)
            return self.historical(r) if r and r.binding!=key else r

    def historical(self,r):
        return a.PriorObservation(r.domain,REG.prior_index,r.request,r.binding,r.reference)

    @contextmanager
    def begin(self,reg,domain,job,req,key,claim,resources):
        with self.lock:
            self.nbegin+=1
            if domain in self.completed:state='terminal' if self.completed[domain].binding==key else 'historical'
            elif domain in self.retired:state='prior-reserved'
            elif domain in self.by_domain or job in self.jobids:state='uncertain'
            elif self.active+self.third_party>=self.limit:state='busy'
            else:
                state='fresh';self.by_domain[domain]=key;self.jobids[job]=domain;self.active+=1
                self.peak=max(self.peak,self.active)
        cap=a.Reservation(domain,req,key,resources,H('lease'+domain),30_000_000_010)
        host=self
        class Guard:
            def reservation(self):
                return host.test_hook('reservation',cap) or cap
            def assert_fenced(self,phase,r,c):
                host.test_hook(phase,cap)
                return host.allow and host.cgroups_enforced and host.generation==c.generation and host.by_domain.get(domain)==key
            def receipt(self):
                r=host.completed[domain]
                return host.historical(r) if self.state=='historical' else r
            def run_confined_stat(self,s,c,r):
                if host.barrier:host.barrier.wait(timeout=3)
                host.neffect+=1
                host.test_hook('worker',cap)
                out=host.worker(s,c) if hasattr(host,'worker') else 'metadata-match-only'
                return a.Observation(key,cap.reference,out,H('synthetic-reaped'))
            def commit_if_current(self,r,c,o):
                host.test_hook('commit',cap)
                with host.lock:
                    if not host.allow or not host.cgroups_enforced or host.now>=r.deadline_ns or host.generation!=c.generation:
                        raise ValueError
                    if host.by_domain.get(domain)!=key or domain in host.completed:raise ValueError
                    receipt=a.Receipt(domain,req,key,H('receipt'+key),o.status)
                    host.completed[domain]=receipt;host.active-=1
                host.test_hook('after-persist-before-reply',cap)
                return receipt
        g=Guard();g.state=state
        yield g  # Crash reservations deliberately remain blocked.
        host.test_hook('during-guard-exit',cap)


class AdapterChecks(unittest.TestCase):
    def setUp(self):
        self.p=Port();self.ad=a.Adapter(WAVE,REG,self.p,lambda:self.p.now)
        self.s=self.ad.scopes['UIF-439'];self.other=self.ad.scopes['UIF-447']

    def req(self,s=None,action='start'):
        s=s or self.s;job,req=self.ad.identity(s.issue)
        return dict(action=action,job_id=job,issue=s.issue,request_sha256=req,descriptor_sha256=REG.descriptor)

    def test_existing_route_protected_and_no_unconfigured_or_forged_authority(self):
        for wave,reg,auth in [(WAVE+b' ',REG,self.p),(WAVE,replace(REG,authority='missing'),self.p),(WAVE,REG,None)]:
            with self.assertRaises(ValueError):a.Adapter(wave,reg,auth)
        for field,value in [('job_id',a.OLD_PROBE),('issue','UIF-unknown'),('path','/tmp'),('action','run'),
                            ('command','echo'),('descriptor_sha256','0'*64),('request_sha256','0'*64),('uid',1000)]:
            self.assertEqual(self.ad.handle(CTX,{**self.req(),field:value}),a.HOLD)
        self.assertEqual(self.ad.handle({'user':'user','rights':True},self.req()),a.HOLD)
        self.p.cgroups_enforced=False
        self.assertEqual(self.ad.handle(CTX,self.req()),a.HOLD)
        self.assertEqual((self.p.nbegin,self.p.neffect),(0,0))

    def test_two_disjoint_scopes_reserve_concurrently_and_share_host_budget(self):
        self.p.third_party=1
        self.p.barrier=threading.Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as exe:
            first=exe.submit(self.ad.handle,CTX,self.req())
            self.p.barrier.wait(timeout=3)
            self.assertEqual(first.result()['status'],'observed')
        self.setUp();self.p.barrier=threading.Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as exe:
            fs=[exe.submit(self.ad.handle,CTX,self.req(s)) for s in (self.s,self.other)]
            self.assertTrue(all(f.result()['status']=='observed' for f in fs))
        self.assertEqual(self.p.peak,2);self.assertEqual(self.p.active,0)
        self.setUp();self.p.third_party=2
        self.assertEqual(self.ad.handle(CTX,self.req())['status'],'capacity-busy');self.assertEqual(self.p.neffect,0)

    def test_semantic_key_prior_held_cross_epoch_and_unknown_status_no_replay(self):
        self.assertEqual(self.ad.handle(CTX,self.req(action='observe')),a.UNKNOWN)
        self.assertEqual(self.p.nbegin,0)
        self.p.retired.add(self.s.domain)
        self.assertEqual(self.ad.handle(CTX,self.req())['status'],'prior-reserved')
        self.assertEqual(self.ad.handle(CTX,{**self.req(),'job_id':'new-alias'}),a.HOLD)
        self.assertEqual(self.p.neffect,0)
        self.assertEqual(self.ad.handle(CTX,self.req(self.other))['status'],'observed')

    def test_no_duplicate_during_concurrent_or_uncertain_or_completed_attempt(self):
        entered=threading.Event();leave=threading.Event()
        def hook(stage,_):
            if stage=='worker':entered.set();leave.wait(timeout=3)
        self.p.test_hook=hook
        with ThreadPoolExecutor() as e:
            f=e.submit(self.ad.handle,CTX,self.req());self.assertTrue(entered.wait(timeout=3))
            self.assertEqual(self.ad.handle(CTX,self.req()),a.UNKNOWN);leave.set();done=f.result()
        self.assertEqual(self.ad.handle(CTX,self.req()),done)
        self.assertEqual(self.ad.handle(CTX,self.req(action='observe')),done);self.assertEqual(self.p.neffect,1)
        self.p.generation+=1
        prior=self.ad.handle(CTX,self.req())
        self.assertEqual(prior,{'status':'prior-terminal-reference','bodyReadApproved':False,'receipt':done['receipt']})
        self.assertEqual(self.ad.handle(CTX,self.req(action='observe')),prior);self.assertEqual(self.p.neffect,1)

    def test_gate_loss_resource_or_deadline_mismatch_and_commit_reply_loss(self):
        for when in ('before-worker','before-commit','commit'):
            with self.subTest(when=when):
                self.setUp()
                def changed(phase,_):
                    if phase==when:self.p.allow=False
                self.p.test_hook=changed
                self.assertEqual(self.ad.handle(CTX,self.req()),a.UNKNOWN)
                self.assertEqual(self.p.neffect,0 if when=='before-worker' else 1)
                self.assertFalse(self.p.completed)
                self.p.allow=True;self.p.test_hook=lambda *_:None
                self.assertEqual(self.ad.handle(CTX,self.req()),a.UNKNOWN)
        self.setUp()
        for resource in [(True,*a.LIMITS[1:]),(*a.LIMITS[:-1],50)]:
            self.setUp()
            self.p.test_hook=lambda phase,r:replace(r,resources=resource) if phase=='reservation' else None
            self.assertEqual(self.ad.handle(CTX,self.req()),a.UNKNOWN);self.assertEqual(self.p.neffect,0)
        self.setUp()
        def gone(phase,r):
            if phase=='after-persist-before-reply':raise RuntimeError('synthetic lost response')
        self.p.test_hook=gone;self.assertEqual(self.ad.handle(CTX,self.req()),a.UNKNOWN)
        recovered=self.ad.handle(CTX,self.req(action='observe'))
        self.assertEqual(recovered['status'],'observed');self.assertEqual(self.p.neffect,1)
        self.assertEqual(set(recovered),{'status','bodyReadApproved','result','receipt'})
        self.setUp()
        def expires(phase,r):
            if phase=='worker':self.p.now=r.deadline_ns
        self.p.test_hook=expires;self.assertEqual(self.ad.handle(CTX,self.req()),a.UNKNOWN);self.assertFalse(self.p.completed)

    def test_adapter_to_actual_fd_worker_on_an_independently_authored_sparse_fixture(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'synthetic';p.touch();os.truncate(p,self.other.original_size)
            st=p.stat();self.p.known_stat=a.ExpectedFile(st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
            fd=os.open(p,os.O_PATH|os.O_NOFOLLOW)
            try:
                def leaf(scope,claim):
                    self.assertEqual(scope.issue,'UIF-447')
                    with patch.object(a.os,'getresuid',return_value=(1000,1000,1000)),patch.object(a.os,'getresgid',return_value=(1000,1000,1000)),patch.object(a.os,'getgroups',return_value=[1000]),patch('tools.windmill.offmenu_stat_asset.NORMAL_FOO_USER',os.getuid()):
                        return a.qualified_worker(fd,claim.exact_file)
                self.p.worker=leaf
                self.assertEqual(self.ad.handle(CTX,self.req(self.other))['result'],'metadata-match-only')
            finally:os.close(fd)

    def test_terminal_non_observations_never_count_as_file_observed_even_after_recovery(self):
        for outcome,meaning in [('handle-unavailable','terminal-unavailable'),('worker-identity-refused','terminal-refused'),('readable-handle-refused','terminal-refused'),
                                ('type-owner-or-alias-refused','terminal-refused'),('binding-refused','terminal-refused'),('metadata-mismatch','observed')]:
            with self.subTest(outcome=outcome):
                self.setUp();self.p.worker=lambda *_:outcome
                result=self.ad.handle(CTX,self.req())
                self.assertEqual((result['status'],result['result']),(meaning,outcome))
                self.assertEqual(self.ad.handle(CTX,self.req(action='observe')),result)
                self.assertEqual(self.ad.handle(CTX,self.req()),result)
                self.p.generation+=1
                old=self.ad.handle(CTX,self.req(action='observe'))
                self.assertEqual(old,{'status':'prior-terminal-reference','bodyReadApproved':False,'receipt':result['receipt']})
                self.assertEqual(self.ad.handle(CTX,self.req()),old);self.assertEqual(self.p.neffect,1)

    def test_revocation_expiry_or_session_rotation_on_blocked_disclosure_leaks_no_receipt(self):
        for action in ('start','observe'):
            for mode in ('revoked','expires','changes-epoch'):
                with self.subTest(action=action,mode=mode):
                    self.setUp();self.assertEqual(self.ad.handle(CTX,self.req())['status'],'observed')
                    def delay(phase,_):
                        if phase==('during-lookup' if action=='observe' else 'before-disclosure'):
                            if mode=='revoked':self.p.allow=False
                            if mode=='expires':self.p.now=30_000_000_010
                            if mode=='changes-epoch':self.p.generation+=1
                    self.p.test_hook=delay
                    self.assertEqual(self.ad.handle(CTX,self.req(action=action)),{'status':'scope-unavailable','bodyReadApproved':False})
                    self.assertEqual(self.p.neffect,1)
        self.setUp();self.assertEqual(self.ad.handle(CTX,self.req())['status'],'observed');self.p.generation+=1
        def gone(phase,_):
            if phase=='before-disclosure':self.p.allow=False
        self.p.test_hook=gone
        self.assertEqual(self.ad.handle(CTX,self.req(action='observe')),{'status':'scope-unavailable','bodyReadApproved':False})
        self.assertEqual(self.p.neffect,1)

    def test_disclosure_after_broker_exit_rechecks_fresh_and_prior_results(self):
        for state in ('fresh','existing','historical','capacity-busy'):
            with self.subTest(state=state):
                self.setUp()
                if state in ('existing','historical'):
                    self.assertEqual(self.ad.handle(CTX,self.req())['status'],'observed')
                if state=='historical':self.p.generation+=1
                if state=='capacity-busy':self.p.third_party=self.p.limit
                def revoke(phase,_):
                    if phase=='during-guard-exit':self.p.allow=False
                self.p.test_hook=revoke
                self.assertEqual(self.ad.handle(CTX,self.req()),{'status':'scope-unavailable','bodyReadApproved':False})
                self.assertEqual(self.p.neffect,0 if state=='capacity-busy' else 1)

    def test_normal_user_child_rejects_group_and_saved_id_drift_before_leaf(self):
        h=a.ExpectedFile(1,1,0,0,0)
        with patch.object(a.os,'getresuid',return_value=(1000,1000,0)),patch.object(a,'compare_open_file',side_effect=AssertionError):
            self.assertEqual(a.qualified_worker(1,h),'worker-identity-refused')
        with patch.object(a.os,'getresuid',return_value=(1000,1000,1000)),patch.object(a.os,'getresgid',return_value=(1000,1000,1000)),patch.object(a.os,'getgroups',return_value=[1000,977]),patch.object(a,'compare_open_file',side_effect=AssertionError):
            self.assertEqual(a.qualified_worker(1,h),'worker-identity-refused')
