"""Synthetic owner observation through incumbent private lock; no external calls."""
import base64
import copy
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import unittest

from custody_receiver import Authority, Receiver
from report_author_terminal import PHASE, _compact, sha, terminal_archive_proof
from report_author_terminal_observe import observe
from test_report_owner import ReportOwner, UID, KEY, BRANCH


class OwnerObservation(unittest.TestCase):
    def setUp(self):
        x=ReportOwner();x.setUp();self.addCleanup(x.doCleanups);self.x=x
        root=Path(x.temp.name);self.publisher=root/'publish-next';self.publisher.mkdir(mode=0o700)
        self.receipts=self.publisher/'pr-receipts';self.receipts.mkdir(mode=0o700);self.auth=Authority(self.receipts,boot_id='fixture')
        x.svc.chmod(0o700);x.logs.chmod(0o700);x.work.chmod(0o700)
        # The failed original produced no report, verdict, or source stage.
        x.evidence.unlink();x.verdict.unlink()
        self.run='run-'+('1'*16);self.session='ses_fixtureAuthor'
        route=copy.deepcopy(x.run['repositoryRoute']);route.pop('native_stages',None);route['native_launch'].update(run_id=self.run,session=self.session)
        r=route['route'];launcher=root/'launcher';launcher.mkdir(mode=0o700);(launcher/'create-only').mkdir(mode=0o700)
        rawfiles={'opencode':b'fixture reviewed launcher','local-provider.json':b'{}','native-launcher-routes.json':b'{}','entry':b'fixture entry','create-only/server.js':b'fixture plugin'}
        for n,raw in rawfiles.items():self.put(launcher/n,raw)
        r['trusted_launcher']=str(launcher/'opencode');r['trusted_inputs']=[]
        import hashlib
        config=hashlib.sha256()
        for n in ('local-provider.json','native-launcher-routes.json','entry','create-only/server.js'):config.update(n.encode()+b'\0'+sha(rawfiles[n]).encode())
        head=x.git('rev-parse','HEAD');tree=x.git('rev-parse','HEAD^{tree}');desc='Read only exact pinned public source '+head+' tree '+tree
        route['source_authority']['description_sha256']=sha(desc.encode());self.route=route
        x.write(x.routepath,route);x.item.update(Description=desc,State='Ready');x.write(x.state/'tracker_store.json',dict(Issues={UID:x.item}))
        self.old=dict(x.run,runID=self.run,nativeOriginalRunID=self.run,agentSessionID=self.session,nativeExitSessionID=self.session,Status='failed',StartedAt='2026-12-23T00:59:55Z',FinishedAt='2026-12-23T01:00:00Z',repositoryRoute=route)
        self.old.pop('evidencePending');x.write(x.history,[self.old]);ih=sha(UID.encode())
        for p in x.reg.glob('model-turn-'+ih+'-*.json'):p.unlink()
        journal=dict(issue_id=UID,run_id=self.run,role_original_run=self.run,role='read',stage='evidence',role_profile=route['native_launch']['profile'],phase='reserved',turn=1,session='',launcher_sha256=sha(rawfiles['opencode']),config_sha256=config.hexdigest(),prompt_sha256='e'*64)
        self.journal=x.reg/('model-turn-'+ih+'-'+sha((self.run+'\0'+'1').encode())+'.json');x.write(self.journal,journal)
        birth=subprocess.check_output(['/usr/bin/stat','-c','%w','.'],cwd=x.work,env={}).strip()
        locator=sha(f'hosted:{x.work}:{x.work.stat().st_ino}'.encode()+birth+b'\0read\0evidence\0'+self.run.encode())
        d=x.work.parent.parent/'agent-state/home/.local/share/uif-wrapper/sessions'/locator;d.mkdir(parents=True,mode=0o700);d.chmod(0o700);self.dbpath=d/'opencode.db'
        db=sqlite3.connect(self.dbpath);self.addCleanup(db.close);self.db=db
        db.execute('PRAGMA journal_mode=WAL');db.execute('PRAGMA wal_autocheckpoint=0')
        db.executescript('''CREATE TABLE session_v2(id TEXT, directory TEXT,path TEXT,parent_id TEXT,fork_session_id TEXT,fork_boundary TEXT,workspace_id TEXT,summary_additions INTEGER,summary_deletions INTEGER,summary_files INTEGER,time_busy INTEGER,time_idle INTEGER,idle_outcome TEXT,resume_attempts INTEGER,time_created INTEGER,time_updated INTEGER,time_archived INTEGER,time_suspended INTEGER,time_compacting INTEGER,revert TEXT,share_url TEXT);
CREATE TABLE session_message(id TEXT,session_id TEXT,type TEXT,seq INTEGER,time_created INTEGER,time_updated INTEGER,data TEXT);
CREATE TABLE session_part(session_id TEXT); CREATE TABLE job(session_id TEXT); CREATE TABLE event(aggregate_id TEXT); CREATE TABLE event_sequence(aggregate_id TEXT,seq INTEGER); CREATE TABLE session_inbox(id TEXT); CREATE TABLE automation(id TEXT); CREATE TABLE workspace(id TEXT); CREATE TABLE worktree(id TEXT);''')
        ms=lambda val:int(dt.datetime.fromisoformat(val.replace('Z','+00:00')).timestamp()*1000)
        busy=ms('2026-12-23T00:59:56Z');idle=ms('2026-12-23T00:59:59Z')
        db.execute('INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(self.session,'/work','',None,None,None,None,0,0,0,busy,idle,'failed',0,busy-1,idle-1,None,None,None,None,None))
        db.execute('INSERT INTO event_sequence VALUES (?,?)',(self.session,57))
        error=dict(type='provider.rate-limit',status=429,message='synthetic rate limit')
        messages=[('user',dict(files=[],text='synthetic report',time={})),('assistant',dict(finish='tool-calls',content=[dict(type='tool',name='read',executed=False,state=dict(status='completed',input={'path':'/work/source.md'},content=[],metadata={}))])),('assistant',dict(finish='error',error=error,content=[])),('idle',dict(outcome='failed',error=error,time={}))]
        for i,(typ,data) in enumerate(messages):
            t=busy+i*100 if i!=3 else idle;db.execute('INSERT INTO session_message VALUES (?,?,?,?,?,?,?)',('row-'+str(i),self.session,typ,i+4,t,t, _compact(data).decode()))
        db.commit()
        for p in (self.dbpath,Path(str(self.dbpath)+'-wal'),Path(str(self.dbpath)+'-shm')):
            if p.exists():p.chmod(0o600)
    def put(self,p,raw):p.write_bytes(raw);p.chmod(0o600)
    def test_owner_packet_exact_archive_consumer(self):
        result=observe(self.publisher,UID,self.run);packet_raw=base64.b64decode(result['packet'],validate=True);journal_raw=base64.b64decode(result['journal'],validate=True)
        self.assertEqual(journal_raw,self.journal.read_bytes());p=json.loads(packet_raw);hraw=_compact(self.old)
        self.assertEqual(p['tools'],[{'name':'read','status':'completed','count':1}]);self.assertEqual(p['receiver_intent_count'],0)
        receipt=dict(version=1,phase=PHASE,issue_id=UID,identifier=KEY,original_run_id=self.run,base=p['base'],tree=p['tree'],history_sha256=sha(hraw),journal_sha256=sha(journal_raw),packet_sha256=sha(packet_raw))
        b64=lambda v:base64.b64encode(v).decode();wire=_compact(dict(receipt=receipt,history=b64(hraw),journal=b64(journal_raw),packet=b64(packet_raw)))
        terminal_archive_proof(self.route,self.old,wire,journal_raw)
    def test_lock_contention_and_ambiguous_receiver_hold(self):
        lock=os.open(self.receipts/'custody.lock',os.O_RDONLY)
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):observe(self.publisher,UID,self.run)
        finally:os.close(lock)
        tok=self.auth.acquire('fixture',eligible=True,ttl_seconds=120);r=Receiver(self.auth,tok);r.reserve(('github','cix-project/cix',self.run,'a'*40,BRANCH,'create-ref','refs/heads/'+BRANCH,'a'*40))
        with self.assertRaises(ValueError):observe(self.publisher,UID,self.run)
    def test_inherited_exact_lock_description_remains_owned(self):
        installed=self.publisher/'report_author_terminal_observe.py';self.put(installed,(Path(__file__).parent/installed.name).read_bytes())
        fd=os.open(self.receipts/'custody.lock',os.O_RDONLY)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            code="import os,sys,runpy;os.dup2(int(sys.argv[1]),3);sys.argv=sys.argv[2:];runpy.run_path(sys.argv[0],run_name='__main__')"
            result=subprocess.run([sys.executable,'-I','-c',code,str(fd),str(installed),UID,self.run],pass_fds=(fd,),capture_output=True,text=True,check=True,timeout=5)
            self.assertEqual(json.loads(result.stdout)['version'],1)
            separate=os.open(self.receipts/'custody.lock',os.O_RDONLY)
            try:
                with self.assertRaises(BlockingIOError):fcntl.flock(separate,fcntl.LOCK_EX|fcntl.LOCK_NB)
            finally:os.close(separate)
            wrong=os.open(self.journal,os.O_RDONLY)
            try:
                rejected=subprocess.run([sys.executable,'-I','-c',code,str(wrong),str(installed),UID,self.run],pass_fds=(wrong,),capture_output=True,text=True,timeout=5)
                self.assertNotEqual(rejected.returncode,0);self.assertEqual(rejected.stdout,'')
            finally:os.close(wrong)
        finally:os.close(fd)

    def test_changed_session_or_source_holds(self):
        self.db.execute("UPDATE session_v2 SET parent_id='forked'");self.db.commit()
        with self.assertRaises(ValueError):observe(self.publisher,UID,self.run)
        self.db.execute('UPDATE session_v2 SET parent_id=NULL');self.db.commit()
        (self.x.work/'unexpected.txt').write_text('synthetic unretained file')
        with self.assertRaises(ValueError):observe(self.publisher,UID,self.run)

    def test_hidden_event_or_unsafe_tool_holds(self):
        self.db.execute("INSERT INTO event VALUES (?)",(self.session,));self.db.commit()
        with self.assertRaises(ValueError):observe(self.publisher,UID,self.run)
        self.db.execute("DELETE FROM event");self.db.commit()
        raw=self.db.execute("SELECT data FROM session_message WHERE seq=5").fetchone()[0]
        for variant in ("path","executed","write"):
            obj=json.loads(raw);part=obj["content"][0]
            if variant=="path":part["state"]["input"]["path"]="/outside/private"
            elif variant=="executed":part["executed"]=True
            else:part["name"]="write"
            self.db.execute("UPDATE session_message SET data=? WHERE seq=5",(_compact(obj).decode(),));self.db.commit()
            with self.subTest(variant=variant),self.assertRaises(ValueError):observe(self.publisher,UID,self.run)
        self.db.execute("UPDATE session_message SET data=? WHERE seq=5",(raw,));self.db.commit()
        self.assertEqual(observe(self.publisher,UID,self.run)["version"],1)

if __name__=='__main__':unittest.main()
