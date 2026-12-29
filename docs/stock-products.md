# Product qualification

The selection test used a new record, an old record edited after enrollment, a projectless record and a record from a different team. The tracker and workers were isolated fixtures. Recheck new upstream releases before changing the selection.

| Product | Observation | Decision |
| --- | --- | --- |
| [Itervox 0.3.4](https://github.com/vnovick/itervox/releases/tag/v0.3.4) | The Linux release started the old record as well as the new and projectless records. It excluded the other team. An empty working state still produced state mutations. It did not associate the missing project. | A post-dispatch hook is too late to protect the boundary. Preserve upstream unchanged. |
| [Symphony 0.0.3](https://github.com/openai/symphony/releases/tag/v0.0.3) | The project filter skipped the projectless record and included the edited old and different-team records in the project. | Requires additional policy before dispatch. |
| [Agent Orchestrator 0.16.3](https://github.com/OrchestratorInc/agent-orchestrator/releases/tag/v0.16.3) | Release CLI smoke test only. | No verified equivalent enrollment and settlement path. |
| [OpenCode 2.6.7](https://opencode.ai/docs/providers/) | Release CLI smoke test. | A worker client needs independent account, scope and spend verification. |
| [LiteLLM 1.115.1](https://docs.litellm.ai/docs/routing) | Routing documentation reviewed. | No verified pre-request proof of native spending limits for the enrolled account. |

The [Itervox configuration](https://github.com/vnovick/itervox/blob/v0.3.4/site/src/content/docs/configuration.mdx) supports tracker filters, a durable store, an outbox, coalescing, backend switches and verification. The release source tests exercised narrowing, cancellation, resume, verification, push and conditional merge behavior. An in-flight run can finish after scope narrows. A successful tracker update does not establish deployment.

## Conditions for replacing local components

- Replace the tracker and journal when a stock coordinator excludes old identities before any mutation, associates missing projects, fences ownership changes and recovers the original operation in the [lifecycle tests](../tests/test_engine.py).
- Replace the inference adapter when supported routing verifies account limits, tool capability and price before each request and passes the [provider tests](../tests/test_worker.py). [OpenRouter limits](https://openrouter.ai/docs/api/reference/limits) and [provider routing](https://openrouter.ai/docs/guides/routing/provider-selection) describe the current inputs.
- Replace the build boundary only after candidate tests demonstrably cannot read service credentials or mutate source. Replace the publisher when native support verifies the exact base, head, workflow and integration identity, resolves uncertain writes and meets the [publication tests](../tests/test_publisher.py).
- Keep independent acceptance until an upstream release can verify the actual requested destination before completing an issue.

No provider, product or workflow gains an operating grant through this comparison.
