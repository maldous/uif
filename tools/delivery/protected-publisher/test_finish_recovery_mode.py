import contextlib
import io
import hashlib
import os
import tempfile
import json
import runpy
from test_pilot_fixtures import with_archived_bindings
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

ROOT=Path(__file__).resolve().parent
HEAD='b'*40
RUN='a'*64
BRANCH='feature/uif-9-repair'
REF='refs/heads/feature/uif-9-'+HEAD[:12]
GITHUB=('github','maldous/uif',RUN,HEAD,BRANCH,'create-ref',REF,HEAD)
LINEAR=('linear-publication','00000000-0000-0000-0000-000000000001','run-abc',
        BRANCH,HEAD,'c'*40,'attachment','https://github.com/maldous/uif/pull/101')
DONE=(*LINEAR[:-2],'state','Done')

class Pending:
    def __init__(self,*keys):
        self.keys=list(keys)
        self.read=[]
        self.offset={}
    def next_recovery_batch(self,keys,*,lane,size):
        if not keys:
            return ()
        n=self.offset.get(lane,0)
        self.offset[lane]=(n+size)%len(keys)
        return tuple(keys[n:n+size])
    def pending_originals_snapshot(self):
        return tuple(self.keys)
    def reconcile(self,key,verify):
        self.read.append(key)
        observed=verify(key)
        if observed==key or observed==(key,"observed"):
            self.keys.remove(key)
            return key
        return None

class RecoveryMode(unittest.TestCase):
    def setUp(self):
        self.m=with_archived_bindings(runpy.run_path(str(ROOT/'finish-document')))
    def test_cli_reads_originals_without_scheduler_or_mutation(self):
        receiver=Pending(GITHUB,LINEAR,DONE)
        enroll=Mock(return_value=receiver)
        auto=Mock(side_effect=AssertionError("ready scan"))
        feel=Mock(side_effect=AssertionError("issue selection"))
        native_api=Mock(return_value={"ref":REF,"object":{"type":"commit","sha":HEAD}})
        with patch.dict(self.m['cli'].__globals__,automatic=auto,finish=feel,
                        pub={"api":native_api}), contextlib.redirect_stdout(io.StringIO()) as output:
            self.m['cli'](["--recover-originals"],enroll_recovery=enroll)
        self.assertEqual(json.loads(output.getvalue()),{"reconciled":1,"held":1,"deferred":1})
        self.assertEqual(receiver.keys,[LINEAR,DONE])
        native_api.assert_called_once_with("repos/maldous/uif/git/ref/heads/feature/uif-9-"+HEAD[:12],timeout=4)
        enroll.assert_called_once_with(ROOT)

    def test_timer_has_only_exact_user_runtime_bus_in_clean_environment(self):
        text=(ROOT/"units/uif-publisher-recovery.service").read_text()
        self.assertIn("ExecStart=:/usr/bin/env -i HOME=%h PATH=/usr/bin:/bin LANG=C.UTF-8 XDG_RUNTIME_DIR=%t",text)
        self.assertNotIn("DBUS_SESSION_BUS_ADDRESS",text)
        self.assertNotIn("EnvironmentFile=",text)
        self.assertIn("finish-document --recover-source-done",text)

    def _recover_source_done(self, receiver, admission, observer):
        enroll=Mock(return_value=receiver)
        auto=Mock(side_effect=AssertionError("automatic scan"))
        with patch.dict(self.m["cli"].__globals__,
                        source_done_admission=admission, automatic=auto), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.m["cli"](["--recover-source-done"],
                           enroll_recovery=enroll,
                           observe_linear_original=observer)
        auto.assert_not_called()
        enroll.assert_called_once_with(ROOT)
        return json.loads(output.getvalue())

    def test_source_done_recovery_excludes_non_done_effects(self):
        receiver=Pending(GITHUB,LINEAR,DONE)
        admission=Mock(return_value=True)
        observer=Mock(side_effect=lambda key:key)
        self._recover_source_done(receiver,admission,observer)
        self.assertEqual(receiver.keys,[GITHUB,LINEAR])
        self.assertEqual(admission.call_args_list,[call(DONE),call(DONE)])
        observer.assert_called_once_with(DONE)

    def test_source_done_admission_error_keeps_effect(self):
        receiver=Pending(DONE)
        admission=Mock(side_effect=RuntimeError("ordinary source unavailable"))
        observer=Mock()
        self._recover_source_done(receiver,admission,observer)
        self.assertEqual(receiver.keys,[DONE])
        observer.assert_not_called()

    def test_source_done_admission_is_rechecked_after_observation(self):
        receiver=Pending(DONE)
        admission=Mock(side_effect=[True,False])
        observer=Mock(return_value=DONE)
        self._recover_source_done(receiver,admission,observer)
        self.assertEqual(receiver.keys,[DONE])
        self.assertEqual(admission.call_args_list,[call(DONE),call(DONE)])
        observer.assert_called_once_with(DONE)
        self.assertEqual(receiver.read,[])

    def test_source_done_mismatched_readback_keeps_effect(self):
        receiver=Pending(DONE)
        admission=Mock(return_value=True)
        observer=Mock(return_value=(*DONE[:-1],"Other"))
        self._recover_source_done(receiver,admission,observer)
        self.assertEqual(receiver.keys,[DONE])
        self.assertEqual(admission.call_count,1)
        observer.assert_called_once_with(DONE)
        self.assertEqual(receiver.read,[])

    def test_source_done_exact_readback_settles_effect(self):
        receiver=Pending(DONE)
        admission=Mock(return_value=True)
        observer=Mock(return_value=DONE)
        self._recover_source_done(receiver,admission,observer)
        self.assertEqual(receiver.keys,[])
        self.assertEqual(admission.call_args_list,[call(DONE),call(DONE)])
        observer.assert_called_once_with(DONE)
        self.assertEqual(receiver.read,[DONE])

    def test_owner_held_timer_observes_only_its_exact_pending_destination(self):
        from custody_receiver import Authority, EnrolledInvocationReceiver

        uid = '4ba16e14-6c37-49ec-8d4e-bc3e0907cce1'
        branch = 'feature/nova-7-source'
        selected = 'original-'+uid
        wanted = ('linear-publication', uid, 'run-abc', branch, 'a'*40, 'b'*40, 'state', 'Done')
        other = (*wanted[:5], 'c'*40, *wanted[6:])
        item = {'ID': uid, 'Identifier': 'NOVA-7'}
        run = {'runID': 'run-abc'}
        binding = {'route': {'key': 'fixture-owner-route'}}
        destination = set()
        with tempfile.TemporaryDirectory() as tmp:
            authority = Authority(Path(tmp), boot_id='fixture-boot')
            sender = EnrolledInvocationReceiver(authority, 'fixture-original', ttl_seconds=20)
            recovery = EnrolledInvocationReceiver(authority, 'fixture-readback', ttl_seconds=20)

            def lose_ack(key):
                if key == wanted:
                    destination.add(key)
                raise TimeoutError('synthetic lost acknowledgement')

            for operation in (wanted, other):
                with self.assertRaises(TimeoutError):
                    sender.perform(operation, lambda op=operation: lose_ack(op))

            def observe(selector, observed_item, observed_run, *, receiver, expected_operation):
                self.assertEqual((selector, observed_item, observed_run), (selected, item, run))
                self.assertIs(receiver, recovery)
                if expected_operation == other:
                    return {'status': 'settled', 'action': 'no replay'}
                self.assertIn(expected_operation, destination)
                self.assertEqual(receiver.reconcile(expected_operation,
                    lambda key: (key, 'observed') if key in destination else None), expected_operation)
                return {'status': 'settled', 'action': 'no replay'}

            observer = Mock(side_effect=observe)
            ordinary = Mock(side_effect=AssertionError('owner route must not use the ordinary observer'))
            with patch.dict(self.m['recover_originals'].__globals__,
                            source_done_admission=lambda _: True,
                            source_done_context=lambda _: (item, run),
                            _PUBLIC_TRANSPORTS={selected: 'fixture'},
                            _REGISTERED_SOURCES={selected: ('NOVA-7', uid, 'project', 'fixture/repository', None)},
                            _GENERIC_ORIGINALS={selected: binding},
                            deferred_owner_descriptor=lambda _:{'schema': 'fixture'},
                            continue_deferred_owner_done=observer), \
                    patch.dict(os.environ, {}, clear=True):
                result = self.m['recover_originals'](recovery, observe_linear_original=ordinary,
                                                    source_done_only=True)
            self.assertEqual(result, {'reconciled': 1, 'held': 1, 'deferred': 0})
            self.assertEqual(recovery.inspect(wanted), 'settled')
            self.assertEqual(recovery.inspect(other), 'sending')
            self.assertEqual(observer.call_args_list, [
                call(selected, item, run, receiver=recovery, expected_operation=op) for op in (wanted, other)])
            ordinary.assert_not_called()
    def test_combined_timer_scans_once_after_original_recovery(self):
        r=Pending();enroll=Mock(return_value=r);auto=Mock()
        recovery=Mock(return_value={"reconciled":0,"held":0,"deferred":0})
        with patch.dict(self.m["cli"].__globals__,automatic=auto,recover_originals=recovery), contextlib.redirect_stdout(io.StringIO()):
            self.m["cli"](["--recover-and-scan"],enroll_recovery=enroll)
        enroll.assert_called_once_with(ROOT)
        recovery.assert_called_once()
        auto.assert_called_once_with()

    def test_combined_timer_preserves_failure_and_scans_existing_state(self):
        r=Pending();auto=Mock()
        with patch.dict(self.m["cli"].__globals__,automatic=auto,recover_originals=Mock(side_effect=RuntimeError("read failure"))):
            with self.assertRaisesRegex(RuntimeError,"read failure"):
                self.m["cli"](["--recover-and-scan"],enroll_recovery=lambda _:r)
        auto.assert_called_once_with()
        auto.reset_mock()
        with patch.dict(self.m["cli"].__globals__,automatic=auto):
            with self.assertRaisesRegex(RuntimeError,"unenrolled"):
                self.m["cli"](["--recover-and-scan"],enroll_recovery=Mock(side_effect=RuntimeError("unenrolled")))
        auto.assert_not_called()

    def test_wrong_git_ref_or_head_keeps_original(self):
        receiver=Pending(GITHUB)
        for bad in ({"ref":REF,"object":{"type":"commit","sha":"d"*40}},
                    {"ref":"refs/heads/other","object":{"type":"commit","sha":HEAD}}):
            with patch.dict(self.m['recover_originals'].__globals__,pub={'api':Mock(return_value=bad)}):
                self.assertEqual(self.m['recover_originals'](receiver),{"reconciled":0,"held":1,"deferred":0})
        self.assertEqual(receiver.keys,[GITHUB])

    def test_mismatched_and_exact_attributed_linear_readback(self):
        r=Pending(LINEAR,DONE)
        original=lambda key: LINEAR if key==LINEAR else (*DONE[:-1],"Other")
        self.assertEqual(self.m['recover_originals'](r,observe_linear_original=original),
                         {"reconciled":1,"held":1,"deferred":0})
        self.assertEqual(r.keys,[DONE])
        self.assertEqual(self.m['recover_originals'](r,observe_linear_original=lambda key:key),
                         {"reconciled":1,"held":0,"deferred":0})

    def test_foreign_source_and_read_failure_are_not_rescheduled(self):
        foreign=(*GITHUB[:1],'other/repo',*GITHUB[2:])
        r=Pending(foreign,GITHUB)
        broken=Mock(side_effect=OSError("timeout"))
        self.assertEqual(self.m['recover_originals'](r,observe_github_ref=broken),
                         {"reconciled":0,"held":2,"deferred":0})
        self.assertEqual(r.read,[])
        broken.assert_called_once_with(GITHUB)

    def test_native_merge_sidecar_only_uses_enrolled_readback(self):
        r=Pending()
        r.readback=Mock()
        snapshot=tuple(f"merge-{i}.json" for i in range(129))
        merge=Mock(return_value=[{"state":"observed"}])
        with patch.dict(self.m["cli"].__globals__,pub={"recover_original_merges":merge,
                                                       "pending_merge_snapshot":lambda:snapshot}), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.m["cli"](["--recover-originals"],enroll_recovery=lambda _:r)
        merge.assert_called_once_with(snapshot=snapshot[:2],limit=2,after=0,readback=r.readback,read_timeout=4)
        report=json.loads(output.getvalue())
        self.assertEqual(report["merge_sidecars"],[{"state":"observed"}])
        self.assertEqual(report["merge_deferred"],127)


    def test_more_than_one_page_of_held_originals_cannot_starve_later_one(self):
        unknown=[(*LINEAR[:2],f"run-held-{n}",*LINEAR[3:]) for n in range(80)]
        r=Pending(*unknown,GITHUB)
        reports=[self.m['recover_originals'](r,observe_github_ref=lambda key:key) for _ in range(41)]
        self.assertEqual(sum(report["reconciled"] for report in reports),1)
        self.assertEqual(r.keys,unknown)

    def test_actual_cli_rejects_unenrolled_source_before_any_operation(self):
        proc=subprocess.run([sys.executable,"-I",str(ROOT/"finish-document"),"--recover-originals"],
                            capture_output=True,text=True,cwd=ROOT,check=False,timeout=10)
        self.assertNotEqual(proc.returncode,0)
        self.assertIn("not the enrolled installed source",proc.stderr)
        self.assertEqual(proc.stdout,"")

    def test_native_linear_reader_requires_existing_binding_and_exact_destinations(self):
        observer=self.m["observe_original_linear"]
        with patch.dict(observer.__globals__,linear=Mock(side_effect=AssertionError("unauthorized read"))):
            with patch.dict("os.environ",{},clear=True):
                self.assertIsNone(observer(LINEAR))
        _,uid,run,branch,stage,merge,_,url=LINEAR
        issue={"id":uid,"identifier":"UIF-9","branchName":branch,"title":"Evidence",
               "description":"bounded scope","team":{"key":"UIF"},
               "project":{"slugId":"21558318e036"},"archivedAt":None,"trashed":False,
               "state":{"name":"Done"},"attachments":{"nodes":[{"url":url}],"pageInfo":{"hasNextPage":False}}}
        identity=hashlib.sha256(json.dumps([("UIF-9",run,uid,issue["description"]),issue["title"]]).encode()).hexdigest()
        saved={"binding":[identity,stage,branch],"node":"pr-original","owner":123,
               "base":"a"*40,"head":stage,"tree":"d"*40}
        repo={"full_name":"maldous/uif"}
        original={"node_id":saved["node"],"user":{"id":123},"head":{"sha":stage,"ref":REF.removeprefix("refs/heads/"),"repo":repo},
                  "base":{"ref":"develop","repo":repo},"state":"closed","merged_at":"at","merge_commit_sha":merge}
        with tempfile.TemporaryDirectory() as d:
            local=Path(d)
            (local/"101.json").write_text(json.dumps(saved))
            gh=Mock(return_value=original)
            read=Mock(return_value=json.dumps({"merge":merge,"head":stage,"tree":saved["tree"]}))
            q=Mock(return_value={"issue":issue})
            fake={"api":gh,"run":read,"READER":"fake-reader","RECEIPTS":local}
            with patch.dict(observer.__globals__,linear=q,pub=fake), patch.dict("os.environ",{"LINEAR_UIF_KEY":"fake"}):
                self.assertEqual(observer(LINEAR),LINEAR)
                self.assertEqual(observer(DONE),DONE)
                gh.assert_called_with("repos/maldous/uif/pulls/101",timeout=4)
                self.assertEqual(q.call_args.kwargs,{"id":uid,"_timeout":4})
                self.assertEqual(read.call_args.kwargs,{"timeout":4})
                original["merge_commit_sha"]="0"*40
                self.assertIsNone(observer(DONE))
                original["merge_commit_sha"]=merge
                issue["attachments"]["nodes"]=[]
                self.assertIsNone(observer(LINEAR))
                self.assertIsNone(observer(DONE))
