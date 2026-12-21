# Publication handoff metadata and receipt binding

This UIF-1472 account for [UIF-249](https://linear.app/maldous/issue/UIF-249)
traces the checked-out [module](../../../src/uif/publication_handoff.py) and
[delivery tests](../../../tests/delivery/test_publication_handoff.py). It adds
no rules to the D1 or H1 counts. The focused test module passed on the updated base. Both project spellings,
`CircularQuay` and `Circular Quay`, preserve the supplied value in each digest.
[Project tests](../../../tests/delivery/test_publication_handoff.py#L46-L64)
cover both forms, unknown projects and rejection on Cloud-only routes.

## `normalize(value)`: input to plan state

[`normalize`](../../../src/uif/publication_handoff.py#L28-L54), also reached
through `main('plan', handoff)`, takes the raw handoff dictionary
(see [`Tests.setUp`](../../../tests/delivery/test_publication_handoff.py#L6-L7)).
It checks these guards in order before returning a state:

| Guard | Refusal and test evidence |
| --- | --- |
| Exact keys: `schema`, `project`, `route`, `operation_id`, `source`, `artifact`, `destination_ref`, `publisher_ref`, `evidence_refs`. Schema must be `native-publication-handoff/1`; project and route must be listed in `PROJECTS` and `ROUTES`, and both Cloud routes require `Cloud`. | [`exact` and `normalize`](../../../src/uif/publication_handoff.py#L14-L32) refuse extra or missing fields, unsupported values and route/project mismatches. [`Tests.test_unexpected_credential_field` and `Tests.test_project_route_mismatch`](../../../tests/delivery/test_publication_handoff.py#L31-L36) exercise extra `token` and `ANQR` on a Cloud route. |
| `operation_id`, `destination_ref` and `publisher_ref` use `ref`: 1–160 characters, starting with an ASCII alphanumeric, then only ASCII alphanumerics or `_./:-`, without `://`. | [`ref`](../../../src/uif/publication_handoff.py#L17-L20) refuses malformed references; [`Tests.test_normalize_invalid_https_evidence`](../../../tests/delivery/test_publication_handoff.py#L19-L21) exercises this helper through an evidence entry. |
| `source` has exactly `kind`, `identity` and `tree`: 40 lowercase hex digits for both pins with `git`, or 64 with `generated_snapshot`. `artifact` has exactly `sha256` (64 lowercase hex digits) and `size_bytes` (integer from 1 through 2,147,483,648, excluding booleans). | [`sha` and `normalize`](../../../src/uif/publication_handoff.py#L22-L39) refuse unsupported kinds, invalid pins/digest and invalid sizes. [`Tests.test_short_source_pin` and `Tests.test_boolean_size`](../../../tests/delivery/test_publication_handoff.py#L37-L42) cover an abbreviated Git pin and `True` as size. |
| `evidence_refs` is a list of 1–32 distinct strings that each pass `ref`. The whole handoff is encoded as compact JSON with sorted keys and a 12,000-byte cap. | [`normalize`](../../../src/uif/publication_handoff.py#L40-L47) refuses invalid lists, repeated references and oversized metadata. [`Tests.test_normalize_nested_list_evidence`](../../../tests/delivery/test_publication_handoff.py#L26-L28) covers a nested list entry. |

After validation, `normalize` returns the schema, the canonical handoff's
SHA-256 as `handoff_sha256`, a deep copy of the handoff, a copy of the route's
`native_tools` list and `publication_executed=False`.
[`Tests.test_plan_is_not_effect`](../../../tests/delivery/test_publication_handoff.py#L17)
checks the flag and [`Tests.test_immutable_copy`](../../../tests/delivery/test_publication_handoff.py#L81-L82)
checks that editing the returned artifact metadata does not change the input.

| Valid handoff route | Returned state |
| --- | --- |
| `cloud_worker_assets` or `cloud_site_source` | `native_verification_required`: the route lists native tools, but does not invoke them or verify current access. |
| `project_release` | `unsupported_release_route`: the route lists no native tools. The result includes `project`, `publisher_ref` and the unqualified route's `capability`, as checked by [`Tests.test_normalize_unqualified_release_exposes_capability`](../../../tests/delivery/test_publication_handoff.py#L65-L73). |

The explicit validation refusals above raise `ValueError` and do not produce a state. The cited tests cover selected examples, not every guard; the fixture is not an assertion for every valid input.

```mermaid
stateDiagram-v2
    [*] --> Refused: normalize guard fails
    [*] --> NativeVerificationRequired: valid handoff / native tools listed
    [*] --> UnsupportedReleaseRoute: valid handoff / no native tools
    NativeVerificationRequired --> Refused: receipt guard fails
    NativeVerificationRequired --> ReportedSucceeded: outcome=succeeded
    NativeVerificationRequired --> ReportedFailed: outcome=failed
    NativeVerificationRequired --> ReportedUnknown: outcome=unknown
    UnsupportedReleaseRoute --> Refused: receipt guard fails or outcome=succeeded
    UnsupportedReleaseRoute --> ReportedFailed: outcome=failed
    UnsupportedReleaseRoute --> ReportedUnknown: outcome=unknown
```

## `bind_receipt(handoff, receipt)`: outcome and refusal

[`bind_receipt`](../../../src/uif/publication_handoff.py#L56-L63), also reached
as `main('bind_receipt', handoff, receipt)`, runs `normalize(handoff)` first.
It then validates the receipt:

| Guard | Refusal and test evidence |
| --- | --- |
| Receipt must have `handoff_sha256`, `operation_id`, `destination_ref`, `artifact_sha256`, `native_receipt_ref`, `readback_ref` and `outcome`. | [`exact` (`bind_receipt`)](../../../src/uif/publication_handoff.py#L58) and [`Tests.receipt`](../../../tests/delivery/test_publication_handoff.py#L75) define this shape. |
| Receipt values for `handoff_sha256`, `operation_id`, `destination_ref` and `artifact_sha256` must match the output of `normalize` for the input handoff; any change is refused. | [`bind_receipt`](../../../src/uif/publication_handoff.py#L59); [`Tests.test_changed_destination_refusal`](../../../tests/delivery/test_publication_handoff.py#L78-L80) changes `destination_ref` and expects refusal. |
| `native_receipt_ref` and `readback_ref` must pass `ref`. | [`ref`](../../../src/uif/publication_handoff.py#L60); [`Tests.test_bind_receipt_invalid_url`](../../../tests/delivery/test_publication_handoff.py#L22-L25) tries a URL in `native_receipt_ref`, which is refused. |
| `outcome` is one of `succeeded`, `failed` or `unknown`. | [`bind_receipt`](../../../src/uif/publication_handoff.py#L61) enforces the terminal or unknown status. |
| `succeeded` is refused for unsupported release routes. | [`bind_receipt`](../../../src/uif/publication_handoff.py#L62) refuses success for routes with no native tools; tested by [`Tests.test_no_generic_release_success`](../../../tests/delivery/test_publication_handoff.py#L43-L45). |

On acceptance, returns: schema, handoff_sha256, a deep copy of the receipt, state `reported_<outcome>`, independently_verified=False, and an authority warning that binding is not attestation. [`Tests.test_receipt_binding_not_attestation`](../../../tests/delivery/test_publication_handoff.py#L77) checks the flag.

All test and code evidence confirms: no effect, no credential, no execution, no outcome attestation, no publisher, provider, admission, live artifact, or deployment results from this logic or contract state. Receipt binding is a verification of the input structure and reference keys, not an authentic record of publication. The route and its tested states do not validate real execution, remote side effects or live deployments.
