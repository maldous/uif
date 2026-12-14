# Optional-provider Assess successor

`uif.stokowski_assessment_site_release` renders a complete successor to the
selected protected `ordinary_assessment_site.assess-author-v8.py`. The dated
deployment snapshot remains a reference and is deliberately refused as input
because it redacts private owner values. The renderer does not change selected
configuration, restart a service, make provider calls or enroll an account.

The existing owner supplies the actual predecessor and its independently
accepted SHA-256. For the recorded v8 selection these are
`/opt/uif-stokowski/uif1359-local-maintenance-7d054c2/ordinary_assessment_site.assess-author-v8.py`
and `9973269b43287c3387602c10f9673dea04bffd6cd20cfbb62171ad0bae1efe29`.
Render under the existing release custodian into a new private staging path:

```bash
PYTHONPATH=src python -m uif.stokowski_assessment_site_release \
  --predecessor /opt/uif-stokowski/uif1359-local-maintenance-7d054c2/ordinary_assessment_site.assess-author-v8.py \
  --predecessor-sha256 9973269b43287c3387602c10f9673dea04bffd6cd20cfbb62171ad0bae1efe29 \
  --output /private/existing-release-staging/ordinary_assessment_site.optional-v9.py
```

The output is exclusive-created with mode 0600 and the command prints its
SHA-256 only. It contains existing protected owner metadata and stays in that
custody. Its `install_assessment` interface and existing author-runtime seam
are unchanged. The successor launcher must select these exact bytes through
its protected `_module_bytes` loader using that digest, replacing the v8
filename and expected pin together. Preserve the launcher's other source,
selector, claim, publisher, review and installation bindings. Use the existing
guarded installation/restart procedure; this renderer grants none of those
effects. The rendered output does not import the renderer at runtime. It does
require `uif.stokowski_native_workflow_policy` in the successor's existing
pinned package closure.

When the proposed package changes an internally pinned module, the enclosing
release renderer calls `render_site(..., successor_sources={basename: bytes})`
with exact immutable package members. Supported names are `provider_pool.py`,
`stokowski_mixed_routing.py`, `stokowski_foo_openai_assess_feed.py`,
`stokowski_foo_stock_catalogue.py` and `stokowski_native_assess_recovery.py`.
Only explicitly supplied pins change, to their member SHA-256; omitted members
retain their accepted pins. This preserves authenticated OpenAI recovery and
feed composition with a qualified successor package.

At `install_assessment` entry the successor closes UIF worker admission and
wraps Core's actual `_load_workflow`. On every reload it validates the parsed
inline states and all alternative workflows, including alternatives pinned
to existing issues, against explicit managed model policies. Unknown agent
states refuse the reload and retain the prior accepted view. Core retains
gates and terminal behavior. Defaults declare `assess`, `investigate`,
`independent-review` and `publish`; aliases require an explicit
`native_stage_policies` argument with role/capability declarations. This
managed release refuses legacy policies. Other projects keep their existing
owner-controlled execution contracts.

The final mixed release receives those policies. UIF admission opens only
after its real mixed/author roster installation returns successfully. Failed
optional composition cannot silently leave a legacy stock runner selected.
Missing sender enrollment or capabilities hold the affected managed stage.

OpenRouter's initial catalogue read/derivation and its protected account
authority are isolated from the other enrolled routes. A failed account check
withdraws its hosted assessment routes. A verified stock assessor can supply
the existing project scope if OpenRouter lineage cannot be read. Independently
of all provider callbacks, the enclosing protected launcher also supplies
`project_scope` from its existing verified Native/Linear projection. This is
an exact dictionary of `workspace_id`, `project_id` and `repository` only.
When both OpenRouter lineage and stock inputs are unavailable, this scope
allows separately enrolled Workers/OpenAI feeds to mount. It supplies no
account identity, credentials, OpenRouter authority or provider enrollment.
Any available provider lineage must match the supplied project scope.

Workers source loading and feed mounting are optional. A failed mount retains
the independently pinned original observer if its source loaded, while source
absence leaves that observer unavailable. OpenAI likewise retains its pinned
original observer independently of a new-route feed failure. Missing observers
leave prior originals held under the existing recovery semantics; they never
authorize a resend. The recovery module and its source pin remain mandatory.
Stock catalogue diagnostics may fail without withdrawing the enrolled static
stock sender. Successful-feed messages are emitted only for mounted feeds.

Verify with:

```bash
PYTHONPATH=src python -m unittest discover -s tests/delivery -p test_stokowski_assessment_site_release.py -v
PYTHONPATH=src python -m unittest discover -s tests/delivery -p test_stokowski_foo_assessment_site.py -v
PYTHONPATH=src:<installed-Core-python>:<installed-dependencies> python -m unittest discover -s tests/delivery -p test_stokowski_native_workflow_policy.py -v
```

The tests execute the rendered startup with absent provider files and failed
metadata, prove preservation of the stock owner and mandatory recovery binding,
and distinguish unavailable Workers source from a failed feed with a retained
original observer. They do not establish installed service behavior or claim
authority. After supported installation, read back the selected site digest,
actual enrolled healthy routes and same-original recovery through the existing
native operation receipts.
