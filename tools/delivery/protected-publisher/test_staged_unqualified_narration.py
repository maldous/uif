"""Exact completed old staged-review log: requalify, never infer approval."""
import runpy,unittest
from pathlib import Path
H=Path(__file__).parent
class StagedNarration(unittest.TestCase):
    def setUp(self):
        self.match=runpy.run_path(str(H/'finish-document'))['staged_unqualified_bound_narration'];self.paths=['rust/cix-native/example.go'];self.old=dict(StartedAt='2026-01-02T03:04:05.123Z',FinishedAt='2026-01-02T03:05:05.123Z');self.valid='- 2026-01-02T03:04:05Z | approve | scoped error paths correctly distinguished and tests present; no correctness/security issue found | alternative: block on dead helper (not a functional defect)\n\n**Verdict file confirmed:** `/work/.itervox/review/UIF-100/cix-reviewer/verdict.json` now contains `{"verdict": "approve", "reasons": [], "comments": []}`.'
    def check(self,text,paths=None,source=None):return self.match(text,'UIF-100','cix-reviewer',self.paths if paths is None else paths,self.old if source is None else source)
    def test_exact_visible_completion_log_bounds_and_noninteractive_only(self):
        self.assertTrue(self.check(self.valid)); self.assertTrue(self.check(self.valid.replace('03:04:05Z','03:05:05Z',1)))
        for bad in (self.valid.replace('03:04:05Z','03:04:04Z',1),self.valid.replace('03:04:05Z','03:05:06Z',1),self.valid.replace('03:04:05Z','03:04:05+00:00',1),self.valid.replace(' | approve | ',' | block | ',1),self.valid.replace('tests present;','tests present?;',1),self.valid.replace('tests present;','please confirm tests;',1),self.valid.replace('tests present;','Please,confirm tests;',1),self.valid.replace('dead helper','need your permission',1),self.valid.replace('not a functional defect','functional defect',1),self.valid.replace('UIF-100','UIF-101',1),self.valid.replace('cix-reviewer','other-reviewer',1),self.valid.replace('"reasons": []','"reasons": ["approve"]',1),self.valid+'\nAdditional request','<!-- itervox:needs-input -->\n'+self.valid,self.valid.replace('dead helper','**dead helper**',1),self.valid.replace('dead helper','dead\thelper',1)):
            with self.subTest(bad=bad):self.assertFalse(self.check(bad))
        self.assertFalse(self.check(self.valid,paths=[]));self.assertFalse(self.check(self.valid,source=dict(self.old,FinishedAt='2026-01-02T03:04:04Z')))
    def test_existing_exact_review_summary_form_preserved(self):
        text='- Reviewed change: `rust/cix-native/example.go` exact file\n- Findings: none\n- Verdict written and verified at: `/work/.itervox/review/UIF-100/cix-reviewer/verdict.json` (`approve`).'
        self.assertTrue(self.check(text));self.assertFalse(self.check(text,paths=['other.go']));self.assertFalse(self.check(text.replace('Findings: none','Findings: please reply')))
    def test_prior_exact_hook_generation_remains_readable_after_upgrade(self):
        m=runpy.run_path(str(H/'finish-document'))
        plan=dict(runtime_manifest_sha256='b146f2d53bdd9b3ebccdb236a5b575433df2831cde96317d434192e8dee1f777',script_sha256='df1ea518c2b53b1fc755ddbcc16618dd4a7f9f6e866064c5cc25c737b355f9aa',**m['_RETAINED_HOOK_DEPENDENCIES'])
        m['verify_retained_hook_generation'](plan)
        m['verify_retained_hook_generation'](dict(plan,runtime_manifest_sha256='081960ed9be8f506f82269891b8abde0a6e2661d4e31cedeb8798b02aaca3195'))
        for edited in (dict(script_sha256='0'*64),dict(runtime_manifest_sha256='0'*64),dict(historical_launcher_sha256='0'*64)):
            with self.assertRaises(SystemExit):m['verify_retained_hook_generation'](dict(plan,**edited))
if __name__=='__main__':unittest.main()
