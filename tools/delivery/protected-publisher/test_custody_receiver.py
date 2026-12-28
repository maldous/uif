from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import threading
import unittest

from custody_receiver import Authority, CustodyError, EnrolledInvocationReceiver, Receiver
from opened_pr_correction import CorrectionCandidate, OpenedPRCorrection, OriginalPublication, correction_operation


class TestReceiver(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp)
        self.now = 0
        self.auth = Authority(self.root, clock=lambda: self.now, boot_id="boot-a")
        self.a = self.auth.acquire("owner-A", eligible=True, ttl_seconds=5)
        self.key = ("UIF-9", "run-original", "head-1", "merge", "PR/17")

    def successor(self):
        self.now = 5
        return self.auth.acquire("owner-B", eligible=True, ttl_seconds=5)

    def test_lingering_old_owner_cannot_send_and_only_successor_uses_unsent(self):
        owner_a = Receiver(self.auth, self.a)
        self.assertTrue(owner_a.reserve(self.key))
        self.assertFalse(self.auth.renew(self.a, eligible=False, ttl_seconds=5))
        self.now = 5
        contenders = threading.Barrier(2)
        def elect(actor):
            contenders.wait(2)
            return self.auth.acquire(actor, eligible=True, ttl_seconds=5)
        with ThreadPoolExecutor(2) as pool:
            elected = [t for t in pool.map(elect, ("owner-B", "owner-C")) if t]
        self.assertEqual(len(elected), 1)
        self.assertEqual(elected[0].epoch, 2)
        owner_b = Receiver(self.auth, elected[0])
        sends = []
        with self.assertRaisesRegex(CustodyError, "stale owner"):
            owner_a.perform(self.key, lambda: sends.append("old"))
        observe = lambda key: key
        self.assertEqual(owner_b.perform(self.key, lambda:sends.append("winner"), verify=observe), self.key)
        self.assertEqual(owner_b.perform(self.key, lambda:sends.append("again"), verify=observe), self.key)
        self.assertEqual(sends, ["winner"])

    def test_unknown_send_retained_and_boot_change_advances_epoch(self):
        sends = []
        def lost():
            sends.append(self.key)
            raise TimeoutError
        with self.assertRaises(TimeoutError):
            Receiver(self.auth, self.a).perform(self.key, lost)
        restarted = Authority(self.root, clock=lambda: 0, boot_id="boot-b")
        b = restarted.acquire("owner-B", eligible=True, ttl_seconds=5)
        self.assertEqual(b.epoch, 2)
        receiver = Receiver(restarted, b)
        self.assertEqual(receiver.inspect(self.key), "sending")
        self.assertIsNone(receiver.perform(self.key, lost, verify=lambda _:None))
        self.assertIsNone(receiver.reconcile(self.key, lambda k:k[:-1]+("wrong",)))
        self.assertEqual(receiver.reconcile(self.key, lambda k:k), self.key)
        self.assertEqual(receiver.inspect(self.key), "settled")
        self.assertEqual(sends, [self.key])

    def test_lease_transition_waits_for_actual_mutation_egress(self):
        entered, release, contender_started = (threading.Event() for _ in range(3))
        posted = []
        def send():
            entered.set()
            self.assertTrue(release.wait(3))
            posted.append("original")
        def take_over():
            contender_started.set()
            return self.successor()
        with ThreadPoolExecutor(2) as pool:
            original = pool.submit(Receiver(self.auth,self.a).perform,self.key,send)
            try:
                self.assertTrue(entered.wait(2))
                successor = pool.submit(take_over)
                self.assertTrue(contender_started.wait(2))
                with self.assertRaises(TimeoutError):
                    successor.result(timeout=0.1)
            finally:
                release.set()
            self.assertIsNone(original.result(3))
            token = successor.result(3)
        self.assertEqual(token.epoch, 2)
        receiver = Receiver(self.auth, token)
        self.assertIsNone(receiver.perform(self.key,lambda:posted.append("replay"),verify=lambda _:None))
        unrelated=("UIF-10","separate-run","separate-head","state","Done")
        self.assertEqual(receiver.perform(unrelated,lambda:posted.append("unrelated"),verify=lambda k:k),unrelated)
        self.assertEqual(posted,["original","unrelated"])

    def test_pending_conflict_is_checked_under_egress_lock(self):
        receiver = Receiver(self.auth, self.a)
        other = (*self.key[:-1], "competing-operation")
        entered = threading.Event()
        release = threading.Event()

        def lost_response():
            entered.set()
            self.assertTrue(release.wait(3))
            raise TimeoutError("lost original response")

        competing_started = threading.Event()

        def competing_send():
            competing_started.set()
            return receiver.perform(other, lambda: self.fail("competing send"),
                                    conflicts_with=lambda pending: pending[:-1] == other[:-1])

        with ThreadPoolExecutor(2) as pool:
            original = pool.submit(receiver.perform, self.key, lost_response)
            try:
                self.assertTrue(entered.wait(2))
                competing = pool.submit(competing_send)
                self.assertTrue(competing_started.wait(2))
                with self.assertRaises(TimeoutError):
                    competing.result(timeout=0.1)
            finally:
                release.set()
            with self.assertRaisesRegex(TimeoutError, "lost original response"):
                original.result(3)
            with self.assertRaisesRegex(CustodyError, "conflicting original operation"):
                competing.result(3)

        self.assertIsNone(receiver.inspect(other))
        self.assertEqual(receiver.inspect(self.key), "sending")
        self.assertEqual(receiver.reconcile(self.key, lambda key: key), self.key)
        self.assertEqual(receiver.perform(other, lambda: None, verify=lambda key: key,
                                          conflicts_with=lambda pending: True), other)

    def test_conflict_sensitive_send_refuses_malformed_pending_identity(self):
        with self.auth.transaction() as db:
            db.execute("INSERT INTO intent VALUES (?,'sending',1,NULL)", ('{"bad":"operation"}',))
        receiver = Receiver(self.auth, self.a)
        with self.assertRaisesRegex(CustodyError, "invalid pending original operation"):
            receiver.perform(self.key, lambda: self.fail("sent"),
                             conflicts_with=lambda pending: False)
        self.assertIsNone(receiver.inspect(self.key))

    def test_send_preflight_refuses_without_intent_and_never_repeats_during_readback(self):
        receiver = Receiver(self.auth, self.a)

        def stale_original():
            raise CustodyError("original head changed")

        with self.assertRaisesRegex(CustodyError, "original head changed"):
            receiver.perform(self.key, lambda: self.fail("sent"), before_send=stale_original)
        self.assertIsNone(receiver.inspect(self.key))

        def lost_response():
            raise TimeoutError("lost reply")

        with self.assertRaisesRegex(TimeoutError, "lost reply"):
            receiver.perform(self.key, lost_response)
        self.assertEqual(receiver.inspect(self.key), "sending")
        self.assertEqual(receiver.perform(self.key, lambda: self.fail("resent"),
                                          verify=lambda key: key, before_send=stale_original), self.key)

    def test_receiver_does_not_send_if_scope_check_expires(self):
        def stale():
            self.now=5
        with self.assertRaisesRegex(CustodyError, "expired before actuation"):
            Receiver(self.auth,self.a).perform(self.key,lambda:self.fail("sent"),authorize=stale)
        self.assertIsNone(Receiver(self.auth,self.successor()).inspect(self.key))

    def test_private_custody_rejects_symlink_and_group_permissions(self):
        target=self.root/"loose"
        target.mkdir()
        target.chmod(0o750)
        with self.assertRaisesRegex(CustodyError,"not private"):
            Authority(target,clock=lambda: self.now,boot_id="boot-a")
        alias=self.root/"alias"
        alias.symlink_to(self.root,target_is_directory=True)
        with self.assertRaisesRegex(CustodyError,"not private"):
            Authority(alias,clock=lambda: self.now,boot_id="boot-a")

    def test_release_never_regresses_epoch_or_releases_successor(self):
        self.assertTrue(self.auth.release(self.a))
        b = self.auth.acquire("owner-B",eligible=True,ttl_seconds=5)
        self.assertEqual(b.epoch,self.a.epoch + 1)
        self.assertFalse(self.auth.release(self.a))
        self.assertTrue(self.auth.current(b))

    def test_invocations_retain_no_ownership_between_effects(self):
        from custody_receiver import EnrolledInvocationReceiver
        self.assertTrue(self.auth.release(self.a))
        a=EnrolledInvocationReceiver(self.auth,"unit-A",ttl_seconds=5)
        b=EnrolledInvocationReceiver(self.auth,"unit-B",ttl_seconds=5)
        sends=[]
        def lost():
            sends.append(self.key)
            raise TimeoutError
        with self.assertRaises(TimeoutError):
            a.perform(self.key,lost)
        self.assertIsNone(b.perform(self.key,lost,verify=lambda _:None))
        self.assertEqual(b.pending_originals(), (self.key,))
        other=("UIF-10","other-run","attach","PR/18")
        self.assertEqual(b.perform(other,lambda:sends.append(other),verify=lambda k:k),other)
        self.assertEqual(a.reconcile(self.key,lambda k:k),self.key)
        self.assertEqual(sends,[self.key,other])
        with self.auth.transaction() as db:
            epoch,expires=db.execute("SELECT epoch,expires FROM lease WHERE slot=1").fetchone()
            self.assertEqual((epoch,expires),(5,0))

    def test_observed_receipt_is_not_claimed_as_attributable_acknowledgement(self):
        import json
        sent = []
        receiver=Receiver(self.auth,self.a)
        self.assertEqual(receiver.perform(self.key,lambda:sent.append(self.key),
                                          verify=lambda k:(k,"observed")),self.key)
        with self.auth.transaction() as db:
            encoded,receipt=db.execute("SELECT op,receipt FROM intent").fetchone()
            self.assertEqual(json.loads(receipt), {"operation":encoded,"evidence":"observed"})
        self.assertEqual(receiver.reconcile(self.key,lambda _:None),self.key)
        self.assertEqual(receiver.perform(self.key,lambda:self.fail("replay")),self.key)
        self.assertEqual(sent,[self.key])

    def test_pending_linear_snapshot_keeps_later_originals_after_settlement(self):
        from custody_receiver import EnrolledInvocationReceiver
        receiver=EnrolledInvocationReceiver(self.auth,"unit-A",ttl_seconds=5)
        self.assertTrue(self.auth.release(self.a))
        keys=tuple(("UIF",str(i),"Done") for i in range(66))
        for key in keys:
            self.assertIsNone(receiver.perform(key,lambda:None))
        snapshot=receiver.pending_originals_snapshot()
        self.assertEqual(snapshot,keys)
        self.assertEqual(receiver.reconcile(keys[0],lambda key:(key,"observed")),keys[0])
        self.assertEqual(snapshot[64:],keys[64:])
        self.assertEqual(receiver.pending_originals_snapshot(),keys[1:])


    def test_timed_out_batch_and_mutating_snapshot_do_not_starve_later_original(self):
        from custody_receiver import EnrolledInvocationReceiver
        receiver=EnrolledInvocationReceiver(self.auth,"recovery",ttl_seconds=5)
        keys=tuple(("UIF",f"{i:03}","Done") for i in range(66))
        self.assertEqual(receiver.next_recovery_batch(keys,lane="effects",size=64),keys[:64])
        # Native timer timeout after durable selection, before any destination
        # observation. Some originals settle independently before next wake.
        reopened=EnrolledInvocationReceiver(Authority(self.root,clock=lambda:self.now,boot_id="boot-a"),
                                            "recovery",ttl_seconds=5)
        self.assertEqual(reopened.next_recovery_batch(keys[2:],lane="effects",size=2),keys[64:])
        self.assertEqual(reopened.next_recovery_batch(keys[2:],lane="effects",size=2),keys[2:4])
        selected=reopened.next_recovery_batch(("merge-1.json","merge-2.json"),lane="merge-sidecars",size=1)
        self.assertEqual(selected,("merge-1.json",))


class TestSourceObservation(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        authority = Authority(root, boot_id="fixture-observation")
        self.receiver = EnrolledInvocationReceiver(authority, "fixture", ttl_seconds=5)
        self.original = OriginalPublication(
            "example/new-project", "11111111-1111-4111-8111-111111111111", "a" * 64,
            "pr-node", "1", "owner", "feature/example-public", "b" * 40, "develop",
            "c" * 40, "d" * 40, "e" * 64,
        )

    def observe(self, *, issue_id=None, identity=None, head=None, ref=None):
        original = self.original
        return self.receiver.source_observation(
            original.repository, identity or original.publication_identity,
            issue_id or original.issue_id, head or original.original_head,
            "feature/example-original", ref or "refs/heads/" + original.branch,
        )

    def test_fresh_source_observation_preserves_ordinary_create_ref_custody(self):
        with self.observe():
            pass
        original = self.original
        ref = "refs/heads/" + original.branch
        operation = ("github", original.repository, original.publication_identity, original.original_head,
                     "feature/example-original", "create-ref", ref, original.original_head)
        self.assertTrue(self.receiver.reserve(operation))
        with self.assertRaisesRegex(CustodyError, "original source effect already has protected custody"):
            with self.observe():
                self.fail("observation ignored an existing ordinary source intent")
        self.assertEqual(self.receiver.inspect(operation), "unsent")

    def test_fresh_source_observation_respects_opened_pr_intent_without_blocking_disjoint_work(self):
        candidate = CorrectionCandidate("f" * 40, "1" * 40, "2" * 64, "3" * 64, "owner")
        operation = correction_operation(OpenedPRCorrection(self.original, candidate))
        self.assertIsNone(self.receiver.perform(operation, lambda: None))
        distinct = dict(issue_id="22222222-2222-4222-8222-222222222222", identity="4" * 64, head="5" * 40)
        with self.assertRaisesRegex(CustodyError, "original source effect already has protected custody"):
            with self.observe(**distinct):
                self.fail("observation ignored an uncertain append to the same public ref")
        with self.observe(**distinct, ref="refs/heads/feature/unrelated"):
            pass
        self.assertEqual(self.receiver.inspect(operation), "sending")

    def test_fresh_source_observation_refuses_unknown_opened_pr_intent(self):
        operation = ("github-opened-pr-append-v2", self.original.repository, self.original.issue_id)
        self.assertIsNone(self.receiver.perform(operation, lambda: None))
        with self.assertRaisesRegex(CustodyError, "opened pull request intent cannot be authenticated"):
            with self.observe():
                self.fail("observation ignored an unrecognized append record")
        self.assertEqual(self.receiver.inspect(operation), "sending")
