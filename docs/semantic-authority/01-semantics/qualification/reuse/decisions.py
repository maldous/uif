"""Materialize the scoped Phase 0 returns and Phase 1 proof ledger."""
import json,sys,gzip,hashlib
from pathlib import Path
out=Path(sys.argv[1])
def read(f):return json.loads((out/f).read_bytes())
def save(f,obj):(out/f).write_text(json.dumps(obj,indent=2,ensure_ascii=False,sort_keys=True)+'\n')
if not __debug__:raise ValueError('assertions disabled')
stats=read('summary.json')
assert stats['lean']=={'prior':587,'smoke':1,'new':83}
assert len(read('lean.json')['modules'])==62
assert sum(x['filteredDifferences'] for x in read('lifecycle.json'))==431
assert read('check_integration.json')['results']['every_not_any']==40
assert read('check_integration.json')['results']['any_not_every']==120
assert read('graph.json')['fieldShapes']==656
assert len(read('policy.json')['early_collapse_mismatches'])==2
gaps=[]
def gap(c,need,alternative,case,decision,evidence):
 gaps.append(dict(id='P0-R%02d'%(1+len(gaps)),contracts=['C%02d'%i for i in c],businessRequirement=need,existingAlternative=alternative,separation=case,action=decision,evidence=evidence,phase=0,necessity='Unresolved',admission=False))
gap([6,20,21],'One worker must satisfy staffing and reference rules.','Join an effective assertion or typed association to Instance.type then take subtype closure.','Two distinct links meet one requirement each without a shared concrete type. A Principal label supplies neither link.','Select shared type versus shared assertion semantics. Prove link authenticity, disjoint kinds, identity, scope and inherited constraints.','Participants.splitAssignmentCounterexample')
gap([38,47],'An approval may require several competent officers.','Separate required quorum from applicability with a complete keyed population and relational division.','Permit plus an inapplicable officer permits under the applicable-only reading and fails unanimity under compulsory participation.','Keep mode identity until the source of the required population and missing-officer outcome are fixed.','Business.compulsorySeparates')
gap([38,47],'Preserve an uncertain approval.','Retain the extended decision tags until combination. Alternative flat companion rules require pure frozen guards.','Permit plus possible-permit indeterminacy differs under early collapse in 2/64 outcome sets.','Reject direct XACML substitution. Qualify advice, obligations, error semantics and every guard before compiler use.','policy.json')
gap([19,39],'Never certify health or completion prematurely.','Apply a decision table to all completions with explicit incompatibility.','Pass true and pending unknown with other inputs false. Filtering incompatible completions can return passed instead of unknown.','Provisional conservative reading returns uncertainty. Confirm completion domain and reachable inputs before admission.','lifecycle.json')
gap([9,17,18,25],'Retain material objections when weighing a claim.','Signed evidence relationships, relational join, FOUR and an explicit qualification predicate.','A two-source counter-link with one qualifying reference disappears under a universal test. 40 additional permits occurred in the finite domain.','Decide sufficiency per sign, treatment of partial objections and independent completeness. Both alternatives preserve their own queries.','Integration.evidenceSeparation')
gap([5,6,26],'Preserve repeated participation, order and role correlation.','Use scoped tuple and occurrence keys with position where ordered.','Two identical RDF arcs collapse. Marginal employee and department lists admit swapped assignments.','Prohibit unkeyed inversion. Determine admissible count units, independent inverse anchors and missing positions.','Correlation.lean and graph.json')
gap([20,33,36],'Admit mutually referring declarations atomically without circular support.','Use set union and reference closure over the batch. Keep authority, import and warrant graphs separate.','Neither singleton closes a reciprocal pair. Taking both closes references only.','Prove admissible batch validation, concurrent conflict handling, no self-authority, and change and deletion semantics.','Reduction.atomic and Reduction.twoCycle')
gap([34,38,44],'Reproduce approvals after a later correction.','Preserve exact revision, valid instant, recorded instant and journal watermark.','A later sequence at the same timestamp changes the revocation decision.','No silent cross-journal order. Require a qualified cut and eligibility universe.','policy.json and composition.json')
gap([18,40,48],'Preserve conflict during inference.','Use FOUR with separate completion status. Evaluate qualification outside positive recursion.','Positive only increases to both, while qualification is lost.','Require stratification and evidence completion before using the decision filter.','Four.unsafeRecursion')
gap([14,27,51],'Release only agreed observations.','Factor the public observer through permitted equivalence classes.','A count or error can disclose a hidden member when the visible payload is constant.','Retain R508 open. Prove equality for diagnostics, counts, derived labels and existence across related states.','composition.json and process.md')
gap([1,9,17,25],'Integrate claims without empty common worlds.','Use the fibre product of models agreeing on exact shared keys.','Local satisfaction with opposite required Boolean keys admits no joint witness.','Provide nonempty models and expansion on each claimed signature, with independent warrants.','Integration.modelExpansion and composition.json')
gap([3,31],'Preserve the status and evaluation of an unresolved conditional.','Use explicit tagged domains and a total case analysis.','The grouped if description refers to equal branches. E67TypedScalar.select yields unknown for an unknown guard even for equal known branches.','C31 and the detailed signature explicitly prohibit the shortcut. Follow C31 and correct the stale group description in a future candidate. No erratum silently applied.','operator/if and E67TypedScalar.lean')
save('gaps.json',gaps)
save('necessity.json',dict(acceptedExtensions=[],acceptedInventions=[],claim='Neither global impossibility nor sufficiency established.',requirements=['business need','best existing encoding','profile, composition and derivation alternatives','residual formula','separating model','minimal proposed change','adequacy','preservation','joint consistency','minimality criterion and proof','new ambiguity, complexity and assurance costs'],candidates=[dict(gap=g['id'],alternative=g['existingAlternative'],scope=g['separation'],proposal=None,missing='No demonstrated residual against all investigated alternatives. No proposed new primitive eligible for admission.') for g in gaps]))
save('redundancy.json',[
 dict(item='component/WriteIntent.logicalId',action='Derive',expression='subject.logicalId',proof='Reduction.writeRecovery',limit='Admissible tuples only. Reject conflicting raw input.'),
 dict(item='component/RuleDependency.negative',action='Derive',expression='kind = absence',proof='Reduction.dependencyRecovery',limit='Retain kind. Explicit negative support is independent.'),
 dict(item='literal/CombiningPolicy.allPermit',action='Unresolved',expression='same outcome as denyOverrides on applicable-only reading',proof='Business.allApplicableAgrees',limit='Compulsory population differs. Preserve mode identity.'),
 dict(item='field/Policy.precedence',action='Unresolved',expression='ignore for core C47 aggregation',proof=None,limit='Cannot recover declaration or other profiles.'),
 dict(item='operator/qualifies',action='Unresolved',expression='D(x) and not D(neg x)',proof='Four.admission',limit='Completed support only. Expression, frame and status interpretation open.')])
axes=[
 ('Mathematical consistency','Joint admissible model for all contracts and intended witnesses is missing.'),
 ('Semantic expressibility','Prove full typed catalogue interpretation and both directions on required observations.'),
 ('Business requirement coverage','52 parent comparisons, 69 of 128 provisional discovery rows linked to scenarios. Validate independent business sources.'),
 ('Normative correspondence','Discharge the 52 parent implications under all refinements.'),
 ('Standards reuse','Three scoped results. Complete individual comparisons and hierarchy challenges.'),
 ('Cross-standard interoperability','One integrated decision query. Qualify all shared keys, assumptions and admissible models.'),
 ('Semantic preservation','Prove round trips or explicit observation equivalence for all required projections.'),
 ('Extension necessity','No admitted new primitive. Adequacy of composition remains open.'),
 ('Construct minimality','Two coordinates derivable. No whole-model irredundancy result.'),
 ('Enterprise process correctness','Synthetic scenarios do not prove actual process execution.'),
 ('Standards conformance','Clause text, edition and applicability checks incomplete. No certification.'),
 ('Implementation refinement','Decoders, validator correspondence, end-to-end Lean and SMT correspondence unproved. Operational implementation deferred.'),
 ('Independent assurance','Independent challenges conducted. No independent acceptance authority receipt.')]
save('ledger.json',dict(source=stats['revision'],candidate=stats['candidate'],phase0='HOLD',phase1='HOLD',admit=False,standardsOnly='OPEN',integrated={'jointSatisfiability':'OPEN','normativeEntailment':'OPEN','generalProof':'OPEN'},qualification=[dict(id=i+1,axis=a,status='HOLD',remaining=b) for i,(a,b) in enumerate(axes)],parentWarrantsComplete=0,operatorDenotationsComplete=0,discoveriesAdmitted=0,findings=[x['id'] for x in gaps],replay=stats))
