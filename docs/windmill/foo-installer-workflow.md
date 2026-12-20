# Foo transport and OffMenu release evidence

Use the [current Windmill workspace guidance](../agents/windmill-workspace.md)
for shared Foo operations. Check the workspace, job ID, target host, caller and
original operation together. A missing response leaves the outcome unknown.
Read back the same job before considering any further action. Keep protected
requests and credential material in their existing custody.

The [original UIF-1348 record](https://github.com/maldous/uif/blob/de84a1decacf0d56761c7ce704e6d2eef18fee9e/docs/windmill/foo-installer-workflow.md#uif-1348-rollout-evidence-distinctions)
preserves dated receipts for audit only. Its installation and restart procedures
are withdrawn. Do not replay those jobs or repurpose a past grant.

## Check the UIF worker before pickup

Compare the installed Itervox version and binary digest with the selected
upstream release and its verified checksum. From the service working directory,
run `itervox config show --json` under the service environment. Check which
layer supplies the Linear filter, workspace, model command and slot limit.
Keep the output private.

Installation establishes which software is present. Check the running
service and its latest tracker poll to confirm it can see the intended work.
For an eligible Ready issue in the authorised Linear project, standing
permission covers the ordinary checkout and edit. Respect existing owners,
dependencies and holds. The [operating procedure](../operating-procedure.md)
covers publication and destination checks. A running worker grants no
release authority.

## OffMenu release boundary

Follow the [OffMenu release runbook](https://github.com/maldous/offmenu/blob/develop/docs/development/native-runtime-release-runbook.md)
within that project's existing permissions and holds. The [draft transport](reviewed-release-contract.md)
is unavailable. Neither generic shell access nor a root identity receipt
authorizes a release. Keep dependent work on hold if its protected route is
unavailable. No project settings, schedules or services change under this guide.

## Forward the protected application release

1. Keep one accountable, authenticated release owner on the existing
   protected application route. Use the accepted source head/tree and the
   actual owner and publisher roles. Retain existing review evidence and
   release authorization for that scope. Source review is advisory. Do not
   wait for a reviewer or treat advice as a protected release grant.
2. Reserve one immutable application original to the reviewed source and
   authenticated evidence for each input's source, role, digest and approved
   custody. The verified owner supplies the exact preflight, current
   quiescence, existing lock custody and recovery preimages. A tool
   identity, staged file, source review or caller assertion cannot supply
   these facts.
3. Check the original and its fixed destination, then prepare the package
   once under that original, using the existing protected owner-local or
   split-role composition as applicable. Keep snapshots and packet bytes
   in their approved custody. Pass only the allowed digest receipt to
   operators outside that custody. Do not reuse a verifier provisioning
   receipt or its operation for an application.
4. Check the prepared receipt and bind its resulting package digest, the
   reviewed verifier release and the exact protected request to the same
   original through existing admission. Perform only that admitted
   application operation. If preparation or commit is interrupted, observe
   the same original and compare its retained intent, effects and canonical
   completion. Preserve evidence and fix forward through the established
   owner path. Do not create a new original, redo the review, or repeat the
   effect to manufacture a successful receipt. A canonical stopped install
   and subsequent activated runtime are separately recorded outcomes.

## Historical application and verifier evidence

The [installed application receipt](https://windmill.aldous.info/run/01a20d73-afb5-a077-96cb-dc15cb247ef6?workspace=foo)
and [later projection](https://windmill.aldous.info/run/01a217a4-8a35-3593-6940-734266fede54?workspace=foo)
refer to distinct observations. Only the first establishes its original
installation. Verify the current selection against its own operation and role
digests. Do not reinstall to obtain a duplicate receipt.

[OffMenu #346](https://github.com/maldous/offmenu/pull/346) merged at
`d5314d18b2cb2b69011bd15d48d3baf7537bc78e`. Its detached V2 verifier
stage had 176 verified members, with 175 unchanged byte-for-byte and in mode.
The [original stage](https://windmill.aldous.info/run/01a21934-f7a3-4e28-38a2-f56ee70fe62a?workspace=foo)
and [terminal readback](https://windmill.aldous.info/run/01a21935-3b09-1367-6af1-a62813c5f56c?workspace=foo)
establish that staged closure only. They are not an installed V2 receipt,
application acceptance or a current release selection.

Later independent [installed shelf readback](https://windmill.aldous.info/run/01a2193c-5eff-7d43-cb2b-e7a3fd9e1932?workspace=foo)
verified both 176-member root-controlled shelves and the unchanged V1, with
the exact V2 release digest. A separate [loader readback](https://windmill.aldous.info/run/01a2193d-ecb1-caf1-0c48-294c69b39097?workspace=foo)
verified the expected V2 module origins and dependency resources without
application effects. [Installed module pin readback](https://windmill.aldous.info/run/01a21942-9923-5a74-5b09-f5f9f3f33aed?workspace=foo)
matched the selected application-preparation and upgrade modules. These are
dated installed **verifier** and compatibility facts, not an application
packet, acceptance, replacement receipt, or current service health.
