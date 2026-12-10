# Private stock model-set owner, version 2

The [end-to-end gap and go-live plan](stock-model-set-go-live.md) records the
source/live boundary, selected stage coverage and remaining operating work.

This follow-up adds a versioned sender recipe without changing the selected
single-model canary, its issue grants or its account. Source preparation and
synthetic qualification do not install or qualify additional live senders.

`tools/delivery/stock_author_models_v2.py` consumes the already protected private
account metadata and an independently pinned `uif.foo-stock-author-model-policy/2`
record. The record contains the existing provider enrollment, exact private
policy hash and per-model qualifications. Each model explicitly declares its
capabilities, `included_only: true` and `fallback_disabled: true`. Public model
visibility never supplies these qualifications. A model missing from the
protected policy has no sender, even if the account advertises it.

The recipe rebuilds the actual existing Control grant reader and private-policy
verifier for each exact route. It retains the same authenticated user, account,
credential epoch, build, socket, owner PID and thread-tool policy. Each route has
its own exact model, qualification and effective private-policy identity. Its
identity does not include unrelated rows or the whole model-policy file hash,
so adding another qualified model preserves existing original routes. The installed sender still verifies
included allowance, actual login/epoch, effective permission source, requested
model, isolated thread and tool restrictions immediately before the turn. No
new credential, account, provider, spending or issue write authority is created.

`build_private_stock_author_models` prepares the genuine ports and supplies one
rolling `FooStockModelOwner` to Native. One bounded authenticated catalogue read
observes the complete model set and same-account included allowance. Only the
intersection of that set and the protected per-model senders is advertised.
Missing model names withdraw immediately; a returned name restores the same
route. An explicit quota hold withdraws every model together. Unknown metadata
never renews a previous snapshot; its existing freshness limit expires normally.

All models in that account owner share one local invocation place and any
stock cooldown. Selecting another model cannot invoke another sender while
that local callback is active or escape the shared cooldown. The place is not
a cross-process claim, provider-terminal fence or quota reservation. In
particular, callback cancellation or an unknown result is not proof that an
accepted remote turn ended. The original outcome remains unresolved under the existing
reconciliation guards; this mutex cannot authorize replay or claim strict
one-physical-turn serialization after an unknown outcome. Existing Native
ownership, original-operation reconciliation, shared-host admission and live
provider allowance checks still apply.

The owner retains every protected port recipe independently of the current
catalogue. Review, publication and Control continuation use
`bind_stock_model_lineage`, which checks the original stock proof and candidate
against an unambiguous exact enrolled port. These readers do not ask today's
model catalogue to authorize recovery. A disappeared model is not replaced by
another model, and a malformed or ambiguous original remains held. A process
restart rebuilds the same protected recipes before discovery, preserving old
route identity while withdrawing missing models from new admission. An unrelated
model-policy addition also reconstructs the unchanged original route after a
restart. Changing that model's own qualification, effective private policy or
account creates a new identity: the unresolved original must keep its existing
owner/source recipe. This code does not migrate it or reconstruct a removed
old policy from an untrusted receipt. Catalogue withdrawal alone never removes
the protected recipe.

The same authenticated account/catalogue primitive supports separately enrolled
read-only Assess sources. `bind_catalogued_stock_owner` and
`compose_stock_catalogued_assessment` offer an explicit
`require_included_allowance=True` opt-in: proven quota closure withdraws the
whole model set. Existing defaults remain unchanged. Each Assess model still
needs its own approved port/capability evidence. Stock Author credentials are
not repurposed for independent Review; that role keeps its separately enrolled
account and qualification.

A private `stock_sender_owner.v2.py` bridge can be staged beside the current
owner. Its protected loader must source-pin the versioned recipe and actual
private policy module. The bridge checks the declared policy hash against that
module's real constant, then calls its existing verifier for each model. It
returns the same sender/lineage interface as the original owner. Its selector,
policy and source have separate installation/readback evidence; the frozen
canary is not edited as part of this follow-up.

Tests cover two-model construction and selection, unknown models, model-list
changes, quota withdrawal, stale metadata, foreign accounts/PIDs/policies,
shared capacity and cooldown, exact retired-model lineage, and refusal to
reinterpret malformed or cross-issue originals. They create no live thread or
turn and make no claim of deployed multi-model delivery.
