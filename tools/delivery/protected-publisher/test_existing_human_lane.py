"""Existing human push lane: exact PR remains open until human merge."""
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch
import test_publish as fixture
import test_rebase as whole

class HumanLane(unittest.TestCase):
    def setUp(self):
        whole.TestNativeRebase.setUp(self)
        self.enterContext(patch.dict(fixture.scope, PUBLIC_SELECTOR="cix-public", OWNER_PROFILE={"prepare_only_publication":True},
            destination_readback=self.readback, wait_checks=lambda n:self.checked.append(n),
            check_publisher=lambda:None, ALLOW_REBASE=False))
        self.receiver=None
    work=whole.TestNativeRebase.work
    verify_tree=whole.TestNativeRebase.verify_tree
    api_fake=whole.TestNativeRebase.api_fake
    run_fake=fixture.TestPublication.run_fake

    def readback(self, phase, number, public, base, head, path, digest):
        self.assertEqual((number,public,base,head,digest),("17",self.public,self.base,self.head,self.args[-1]))
        self.assertEqual(self.git("--git-dir="+str(self.remote),"rev-parse",self.public),self.head)
        receipt=dict(pr=17,base=base,head=head,tree=digest,paths=[fixture.DOC])
        if phase=="after":
            self.assertEqual(self.pr["state"],"closed")
            self.assertEqual(self.work("rev-parse","develop^{tree}"),digest)
            receipt["merge"]=self.work("rev-parse","develop")
        self.reads.append(phase)
        return receipt

    def invoke(self):
        return fixture.publish(*self.args,run_identity="a"*64,prepare_only=True,check_scope=lambda:None)

    def test_exact_pr_open_then_human_git_merge_no_publisher_merge(self):
        self.assertTrue(self.invoke()["awaiting_human_merge"])
        self.assertTrue(self.invoke()["awaiting_human_merge"])
        self.assertEqual(self.effects,["push","create"])
        self.assertFalse((fixture.scope["RECEIPTS"]/"merge-17.json").exists())
        self.work("switch","develop")
        self.work("merge","--no-ff",self.head,"-m","human merge")
        self.work("push",str(self.remote),"develop")
        self.pr.update(state="closed",merged_at="now")
        self.assertEqual(self.invoke()["merge"],self.work("rev-parse","develop"))
        self.assertEqual(self.effects,["push","create"])
        self.assertFalse((fixture.scope["RECEIPTS"]/"merge-17.json").exists())

    def test_existing_merge_intent_is_held(self):
        self.invoke()
        (fixture.scope["RECEIPTS"]/"merge-17.json").write_text("{}")
        with self.assertRaisesRegex(SystemExit,"existing merge intent"):
            self.invoke()
        self.assertEqual(self.effects,["push","create"])

    def test_changed_head_held(self):
        self.invoke()
        self.pr["head"]["sha"]="b"*40
        with self.assertRaises(SystemExit):
            self.invoke()
        self.assertEqual(self.effects,["push","create"])

if __name__=="__main__":
    unittest.main()
