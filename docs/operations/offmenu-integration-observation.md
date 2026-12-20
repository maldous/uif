# OffMenu integration evidence

UIF-127 inspected OffMenu revision
`51ad2b27a226f097dcaa9a27db5fade33d9ef4dd`. The SHA-256 of
`src/offmenu/delivery/integration.py` was
`7f30e531e6a992d30c6a1a4bf35213c7ecedf5d620e579e1f99875d0cf428178`.

The repository journal and the protected publisher hold distinct records.
The journal's owner lock, selected pointer, binding and state must agree for
the same transaction. A missing or inconsistent selection leaves the outcome
unknown. A locally recorded status cannot independently establish a remote
merge, publication, release or current authority.

UIF-242 recorded a denied local HTTP read. Preserve that denial. It gives no
permission to inspect private files by another route. The prior source review
established no real-store access. Keep private reports and original transaction
records in OffMenu custody and follow its existing release rules.
