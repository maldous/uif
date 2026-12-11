# Dynamic model selection: delivery gaps and go-live plan

Canary evidence through **11 December 2026, 00:17 UTC** (11:17 AEDT).
The original writer correction was published at `dee29e6` on
`feature/uif-1359-dynamic-stock-models`. This is the continuation plan for that
feature, alongside its [model-set contract](stock-model-set-v2.md). Linear
remains the work/ownership authority. This document creates no intake queue,
claim, provider entitlement, release approval or service-control instruction.

## Intended behavior and present boundary

Native Stokowski selects an appropriate qualified provider/account/model for
**each model-using stage in the selected workflow**, using its existing discovery,
roster, pool, claim and original-operation machinery. Model visibility is a
candidate observation. The protected role/model qualification, included-cost
allowance, current issue grant and effect-time sender checks determine whether
it can actually run. One route's loss withdraws its new admissions; it does not
rewrite an in-flight attempt to another model.

| Workflow work | Supported selection and boundary |
| --- | --- |
| `assess` | Read-only enrolled Assess sources use the existing roster. The stock catalogue/allowance primitive can filter separately qualified Assess ports; v2 does not automatically enroll every visible stock model for Assess. |
| `investigate` / Author | The v2 recipe constructs exact per-model private Stock Author ports from the independently pinned qualification policy. Only their intersection with the authenticated same-peer model list and included allowance is advertised. General coding requires `author-general-coding`; an independently approved bounded edit retains its proved shape. A one-file grant or issue prose does not establish that narrower qualification. |
| `independent-review` | The existing separately enrolled reviewer selects an eligible model with independent actual lineage and reviews the exact retained Author candidate. Stock Author credentials do not become Review credentials. Model withdrawal must preserve original candidate/proof recovery. |
| `publish` and tracker/Control effects | These use the existing protected deterministic Git publisher, custody transfer, authenticated report/terminal settlement and owner fences. They need no inference model. Deterministic progress can continue when reasoning capacity is unavailable, subject to its own current authority. |
| Other selected agent states | `NativeStagePolicy` declares the role and any additional capabilities; every parsed agent state must be covered. A role declaration alone does not qualify a new sender, tool path or receipt schema. Qualify the names/aliases actually selected by that workflow, including rework, before claiming their delivery path. Gates, terminal states and deterministic actions remain Core work. |

The [provider-pool contract](provider-pool-selection.md) describes changing
catalogues and shared account limits. The earlier [AI Gateway guide](stokowski-ai-gateway.md)
describes an optional provider-specific edition, including historical mode
choices; its Cloudflare gateway and readiness-attestation configuration are not
prerequisites for this local model-set path. Foo Native, local Control and the
Foo Unix authority coordinate it. **Morgan and Cloudflare control-plane services
are not runtime dependencies.** Existing explicitly admitted provider routes may
remain available without making any particular provider mandatory.

The [semantic state-machine accounts](../architecture/state-machines/README.md)
and [native dispatch/receipt account](../architecture/state-machines/native-quota-publication-receipts.md)
remain bounded source accounts, not deployment certificates. Their useful
separation still applies: selection is not admission; a timer is not resumed
work; construction is not a mounted hook; an acknowledgment is not a verified
effect; publication metadata is not terminal acceptance. Follow those existing
boundaries without reopening their whole-area documentation work as a new gate.

## Installed, staged and unproven

The private restoration journal records the successful second
coupled operation `b31b984c030f2c825b0c8e3b2317deef5fcff4c2938dbf2652a87f08cf6242e0`
(manifest `300b8cbc…`), after the first operation was conclusively rolled back.
It records a single-model Stock Author (`gpt-6.2-sol`), three independently
qualified free Review models, protected delivery hooks, and the local standing
source services. These observations describe the bounded canary installation;
they do not install the broader v2 Stock Author policy.

On 10 December Foo's Native scheduler authenticated its Linear identity and
selected UIF-1382 from the Ready queue. It acquired generation one against the
approved checkout and dispatched the `investigate` stage at 14:54:38 UTC.
The first worker exited before the provider call. The authority check at worker
entry could only resolve the static assignment or a completed Author's
continuation. The newly enrolled writable assignment lived in the Author
runtime. A check against the deployed source and retained checkout reproduced
the failed precondition. The five-minute lease expired at 14:59:37 UTC.
[Native installation receipt](https://windmill.aldous.info/run/01a26073-49c5-9b82-b168-2d7198132450?workspace=foo)

Two owner observations established that the first worker stopped before model
entry and retained its checkout. Control attested that result. The local
authority initially failed the Native status read, then failed to retain its
release receipt under the service's read-only configuration directory. Once
the authority used its existing writable state directory, Native released
generation one at 16:11 UTC. The protected receipt records `accepted=false`.
The standing source producer still waits for the successful delivery of
UIF-1382 before preparing UIF-1383.
[Native status repair](https://windmill.aldous.info/run/01a260ac-eea7-c367-ecac-596bd50c5992?workspace=foo) · [Stopped original release](https://windmill.aldous.info/run/01a260bb-16a7-a566-d726-f9639b5071d8?workspace=foo)

At 16:18 UTC Foo installed the successor plan against the same checkout and
predecessor receipt. Its original two-hour window ends at 18:18:09 UTC.
The installation preserves the original five authorized request packets and
adds the four successor packets. The independent Linear read at 16:20 UTC
still returned Ready for both issues, with UIF-1382 blocking UIF-1383. One UIF
slot was open. The next observable events are Control's successor grant,
Native's claim and the first actual model entry.
[Successor installation](https://windmill.aldous.info/run/01a260c1-00b9-94df-1128-3a9dbfd1e508?workspace=foo) · [UIF-1382](https://linear.app/maldous/issue/UIF-1382) · [UIF-1383](https://linear.app/maldous/issue/UIF-1383)

The selected default workflow and its docs-candidate variant both use
`assess`, `investigate`, `independent-review` and `publish`. The first three use inference. The fourth selects the protected Git publisher.
Core supports returning to investigation after a reviewer requests changes.
The selected reviewer currently emits `approve` or `blocked`, and its grant
contains one Author, Review and Publish attempt. Delivering a rejected
candidate through rework requires Control to authenticate the negative review
and authorize distinct, bounded successor attempts for the changed candidate.
The existing blocked outcome holds the original until that path is qualified.
Adding another name in workflow configuration also requires a compatible
sender and retained receipt reader for that name.

| Artifact | Evidence and remaining boundary |
| --- | --- |
| This feature's v2 model owner and lineage readers | Initial source committed at `e4bd25f…`. In its first qualification, 71 focused offline tests ran, 70 passed and one pinned-Foo-Codex-fixture test was skipped. No live multi-model delivery was established. |
| Foo v2 owner and protected model policy | The source-qualified companion uses the selected Foo private policy, its enrolled writer and the same included account. Its separate retained reader can resolve an existing v1 Author original by its exact receipt identity. Foo selected the candidate-aware coding-class owner at 18:00 UTC. The current service roster reports five coding models. |
| Catalogue and coding capability | A same-peer metadata read observed eight available models. Five had provider-declared coding capability, text input and a supported reasoning effort. The prepared Author policy includes `gpt-6-sol`, `gpt-6-astra`, `gpt-6.1-sol`, `gpt-6.2-sol` and `gpt-6.2-astra`. Runtime discovery and included quota still determine availability on each admission. This observation started zero model turns. |
| Full normal delivery | Native and Control released the first three stopped attempts. The fourth acquired the UIF slot, persisted its selected coding-model invocation and entered settlement with an unknown provider outcome. Recover that invocation before independent review, publication, deployed revision verification and terminal settlement. |

A further Stock owner can admit a newly appearing coding model from the
authenticated account catalogue without editing a name table. It checks text
input, provider-declared coding capability, supported reasoning effort, the
enrolled private interpreter and included account allowance. On withdrawal it
retains the exact port for existing originals. At 16:29 UTC the reader queried
the actual enrolled Foo service and found the same five coding models with
included usage available. The read exercised account, catalogue and quota
metadata and started zero model turns. At 17:19 UTC the release builder rendered the coding-class package from the
installed Native role and its protected files. The combined package subsequently passed its file and role checks on Foo.
An actual model result remains to be verified for the first writable issue.

The model-set branch includes the normal delivery changes through bootstrap
revision `a83bee5`. Its joined delivery suite ran 2,498 tests with 55 environment skips.
These results qualify the source combination. The operating record below
tracks its deployment separately.

The current private evidence continues in
`/home/user/operations/uif-restoration/UIF-1359-2026-12-08/RUNBOOK.md` and its
`canary-20261210/` operation artifacts. Retain that existing ledger and originals;
do not copy their private contents or create a competing tracker here. The
[BAU contract](business-as-usual.md#bringing-ordinary-uif-delivery-online)
already supplies the end-to-end operating objective and status vocabulary.

At 16:53 UTC the ordinary scheduler reclaimed UIF-1382 and dispatched it from
the same checkout. Core refreshed the issue from Linear before calling the
coding model. A permission check compared the two Python objects and stopped
the worker. Both had the same issue identity and authorized scope. The scoped
permission correction reached the stock sender in an offline Core exercise.
Foo independently verified the failure and the preserved checkout, then stopped
Native for the repair at 17:13 UTC. At 17:17 UTC both issues remained Ready in
Linear, with UIF-1383 blocked by UIF-1382. The two observed attempts stopped
before making a model call.
[Foo successor installation](https://windmill.aldous.info/run/01a260df-07a8-4c78-b931-077a246dd4e3?workspace=foo) · [UIF-1382](https://linear.app/maldous/issue/UIF-1382/enforce-three-consecutive-stokowski-launches-per-issue-stage-and)

The repaired Native service started at 18:00 UTC. The live roster
listed five coding models, four assessment candidates and four independent
review candidates. Each real attempt checks its selected model and allowance
again at dispatch. Foo reopened the single UIF slot at 18:02 UTC. The local
authority retained the second stopped release with `accepted=false`; the new
attempt uses the same checkout. The integrated test exercised an actual Core
and a simulated model result through Git candidate creation and recovery. The
next live milestones are the coding result, independent review, publication,
deployment and verified Linear transition.
[Native installation](https://windmill.aldous.info/run/01a2611e-0b13-1ab9-5977-8705f7d6b562?workspace=foo) · [Second stopped release](https://windmill.aldous.info/run/01a26121-52a7-b804-b5ff-cc3390361026?workspace=foo)

At 18:06 UTC Native selected `gpt-6.2-sol` for UIF-1382. Its first
settlement save compared an earlier claim object with the authority client's
latest authenticated read. The service stopped before sending a model turn.
Foo preserved the pending settlement and all three admission markers. The
generation-three lease expired at 18:11 UTC. Native stopped at 18:12 UTC with
one occupied UIF slot. The installed repair authenticates a fresh read and
requires the original project, attempt and fence. Control and Native must
record the stopped outcome and release before an ordinary successor can run.
At the last direct Linear read, both issues were Ready and UIF-1383 still
depended on UIF-1382.
[Native stop](https://windmill.aldous.info/run/01a26128-57d7-7ff1-cd64-ec9682fa6658?workspace=foo) · [Claim-check installation](https://windmill.aldous.info/run/01a2612d-1a03-93e0-af69-be82d1491dd6?workspace=foo)

The second issue's checkout also needs the `refs/heads/develop` reference in
the source bundle. The producer used only `refs/remotes/canary/develop`.
The prepared correction emits both references at the same commit. An isolated
exercise reproduced the refusal and placed the second checkout using Native's
actual preparation code. Foo installed the producer and matching reader at
18:42 UTC. The real pickup requires the scheduler to read the first issue's
accepted release and Done state.
[Source and Native installation](https://windmill.aldous.info/run/01a26144-9128-0419-08de-38cabb217a8b?workspace=foo)

At 18:51 UTC Control recorded the third stopped outcome. Native verified the
authority’s release, archived the original settlement and freed its single UIF
slot. At 18:55 UTC ordinary polling claimed UIF-1382 again. Its worker saved
the selected `gpt-6.2-sol` invocation before entering the sender. At 18:55:58
the worker reported an unknown provider outcome. The settlement retains that
invocation. As of 18:58 UTC it has no verified terminal result or candidate.
At the direct 18:56 UTC Linear read both issues were Ready and UIF-1383
depended on UIF-1382. The immediate recovery task belongs to the existing
provider and Native owners. Correlate the original receiver evidence before
deciding whether it can advance or retire. The one slot stays occupied during
reconciliation.
[Fourth attempt release plan](https://windmill.aldous.info/run/01a2614e-c8f0-c1a1-fe1d-c5097b933878?workspace=foo) · [UIF-1382](https://linear.app/maldous/issue/UIF-1382) · [UIF-1383](https://linear.app/maldous/issue/UIF-1383)

At 19:05 UTC the enrolled provider identified the exact turn. It ran four
local tool requests. All four returned interrupted. The provider later recorded
thread teardown with no active turn and its exact-history API reported that
the thread had unloaded. Native retained the invocation but has no final answer
or candidate. A direct execution of `/bin/true` through the same provider
workspace profile also failed. The sandbox could not initialize its isolated
loopback interface. That reproduces a tool-runner fault independently of model
selection. The exact provider terminal outcome remains unknown.

The enrolled writer later ran the same command successfully in a disposable
workspace when the command explicitly selected the system helper search path.
A file write in that workspace succeeded. An attempted sibling write and
outbound network access were denied. The child had zero effective capabilities
under the distribution bubblewrap profile. This test used zero model turns.
The prepared Foo coding-owner revision supplies that search path only to
new writer threads. Its regression test exercises the normal sender entry.
Production subsequently selected the corrected writer and recorded a full qualified Author result for generation five.

## Deliver UIF-1382 and pick up UIF-1383

Foo resumed the single UIF slot at 21:29 UTC. Native released generation four
and kept its unknown outcome, checkout and one actual model launch. At 21:31
the scheduler admitted generation five. The provider acknowledged the selected
`gpt-6.2-sol` turn and returned a qualified result. The author ran tests,
changed the provider readiness runbook and reported the issue blocked. Two
UIF-1382 Author launches have been verified. The previous 110 and 87 counts
refer to other issues.

The first writable grant covered selection and invocation and omitted the Stock
submission code. The author requested the deployed launch policy and revision.
The checkpoint guard also mistook Core's own `.stokowski/report.json` for an
extra product edit. The corrected guard authenticates that report against the
retained settlement frame. At 21:57 UTC Foo selected the protected record of
the completed, blocked author turn. The amended grant decision names 21
source, test and documentation paths at the same canonical source. One named
test can be created. At 22:18 UTC Native released generation five with the
blocked verdict and retired its local frame. Foo preserved the complete old
checkout and exchanged it with a clean checkout at the same commit. By
22:20 the protected author context and successor inputs were installed.
The slot was paused during successor qualification. [Native release](https://windmill.aldous.info/run/01a26209-086d-f602-7d5d-7246657c0662?workspace=foo) · [Retained checkout](https://windmill.aldous.info/run/01a26209-a34c-b926-cce2-fc3ee4fdf532?workspace=foo) · [Successor inputs](https://windmill.aldous.info/run/01a2620b-48ad-c015-e535-09ea705c73b1?workspace=foo)

At 22:46 UTC Native claimed generation six. The Author stopped while reading
its amended prompt, before the provider call. The five-minute lease expired
before the corrected worker could resume. Foo preserved both workspace
journals and the exact claim. The independent provider inventory found no
generation-six send. The registered authority then recorded Native's release
of that original. Two actual launches remain attributable to this issue.
[Preserved evidence](https://windmill.aldous.info/run/01a2622d-2974-d8e6-8964-c4d125dd2f61?workspace=foo) · [Native release](https://windmill.aldous.info/run/01a2624e-958e-21ba-9163-bd2202602d5e?workspace=foo)

By 23:36 UTC Foo had opened one UIF slot, installed the corrected prompt
reader and issued generation seven against the same protected source and
expanded file scope. The Native reader held before taking the claim. The
grant carries two authenticated records that the reader omitted from its
expected fields. The runtime owner is checking the reader against the actual
issued grant before activation. At 23:39 UTC Linear showed both issues Ready.
[Controlled start](https://windmill.aldous.info/run/01a2624e-70f2-6b83-86e2-02523748c230?workspace=foo) · [Author context](https://windmill.aldous.info/run/01a2624f-d09e-edad-66a2-fd7237a3d4cd?workspace=foo) · [Generation-seven plan](https://windmill.aldous.info/run/01a2624f-f9e7-850f-4855-dc56c326fb63?workspace=foo)

At 23:49 UTC the corrected scheduler automatically claimed UIF-1382. The
provider acknowledged the third Author launch on the selected `gpt-6.2-sol`
route. The Author returned a complete result with 12 changed files. Native
staged those files on its review branch. Its local Git commit failed because
the managed checkout had no commit identity. Foo now supplies the existing
publisher identity only to managed UIF checkouts. An independent run on a
copy of the exact staged patch passed all 101 affected tests with Foo’s
installed Core library. [Activated scheduler](https://windmill.aldous.info/run/01a2625d-546b-aaaf-c9f6-0e4213bf4f19?workspace=foo)

The generation-seven lease expired at 00:01:46 UTC during checkpoint recovery.
The completed result and all 12 staged file hashes remain verified. The next
owner must use that result to finish the local checkpoint, run an independent
review and publish. Native was stopped at 00:13 UTC while retaining its one
occupied UIF slot. Two test subprocess groups survived the completed turn and
wrote a fixture after staging. Foo retained the fixture separately and reaped
both groups. The receipt and staged patch still match. Control acknowledgement
and automatic subprocess cleanup are tracked separately in the backlog.
[Retained checkout and slot](https://windmill.aldous.info/run/01a26273-2c60-c1c4-4b57-4fd8132aab26?workspace=foo) · [Control acknowledgement](https://linear.app/maldous/issue/UIF-1391) · [Test process cleanup](https://linear.app/maldous/issue/UIF-1392)

Delivery requires an enforced limit, an independent review of the resulting
implementation, its deployed readback, and an automatic second pickup.
[Original release](https://windmill.aldous.info/run/01a261dd-a6b3-7888-3229-5184aea2d4f0?workspace=foo) · [Production retry](https://windmill.aldous.info/run/01a261dd-ed26-3275-de75-3a6c390f0e8f?workspace=foo)

| Owner | Work now | Acceptance |
| --- | --- | --- |
| Provider and source owners | Supply the worker with the active launch policy, its revision, and the actual submission and persistence boundaries. Bind those paths and associated tests to the revised grant. | The worker can read the protected facts and make the issue-required changes on source that corresponds to the deployed code. |
| Existing operator, Control and Native | Authenticate the exact Core report file, preserve the completed blocked Author result, and record the legitimate scope change and new attempt through the existing owners. | Both prior launches and the approved document change remain attributable. The new grant carries the revised scope and preserves the per-route limit. |
| Delivery and release owners | Prepare verification against the eventual candidate while the provider work proceeds. Deploy each changed runtime module from the reviewed, published revision and exercise the recorded submission boundaries. Preserve existing bootstrap-only changes in the effective installation. | The source receipt identifies the merged revision. The deployed process reads the same revision, and the bounded verification supplies the issue’s required launch, concurrency, restart, recovery and historical evidence. |
| Source producer and Linear owner | Keep the second issue’s standing source reader and terminal observer ready. Verify source, permissions and dependency status at the next poll. | Native observes the accepted first release and Linear Done, prepares UIF-1383 from current source, and records a distinct automatic second claim. |

After the scope correction, the existing owners complete delivery in this order.

1. Complete the existing review checkpoint from the retained Author result.
   Bind the receiving owner to the exact source, staged changes and prompt
   receipt. All three Author launches on this route are accounted for.
2. Have the existing independent Review owner select an eligible model and
   review exactly that candidate. An adverse verdict remains attached to its
   candidate. Any repair needs a bounded successor and a new independent review.
3. The Git publisher verifies the accepted candidate, required checks, merge
   and canonical revision. The release owner applies the accepted change and
   verifies the deployed revision and the issue-specific behaviors. Preserve
   the original for any ambiguous Git or deployment effect.
4. Native’s terminal owner submits the report under its original and reads back
   the Linear transition to Done. Record the accepted release against the same
   fence. Read UIF-1382 directly from Linear.
5. Observe automatic pickup of UIF-1383 by the same scheduler. Record its fresh
   issue, source, claim and stage. Check the single-slot limit on both sides of
   the handoff.

The previous scheduler counts of 110 and 87 concern UIF-1359 and UIF-1381.
Report verified provider launches and attributable quota usage separately.
A result from this canary cannot establish those historical measures. This
milestone establishes normal delivery for the named pair. Unattended service
qualification additionally requires a demonstrated restart and automatic
recovery of ordinary work under the standing service. [Service contract](business-as-usual.md)
