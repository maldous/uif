# ADR 0001: Separate UIF foundation repository

Status: current

## Context

UIF is the shared physical and virtual infrastructure parent. It is accountable
for Stokowski, Windmill, LangChain/LangGraph, GitHub and Linear integration across
Foo-local and durable Cloud execution. OffMenu, CIX, ANQR and Circular Quay retain
their product source, local contracts and delivery ownership.

UIF must function without requiring product-specific assets. Each product must
be self-contained for its own operation without UIF implementation being
mandatory. Supported optional parent orchestration remains valid when selected.
Use the [environment profiles](../agents/environment-profiles.json) for repository assignments.

## Decision

Use maldous/uif for common architecture, methodology, shared implementation
contracts, applicability and references to durable UIF requirements. Use the
actual authorized checkout for its executor; Cloud checkouts are independent of Foo. The five project Cloud roles and sixth
Cloud infrastructure role follow the current local policy. The Cloud role owns
only the explicitly assigned maldous/aldous-info-platform repository and remains
outside the five-product delivery matrix. Provider and publisher permissions require separate authority.

UIF owns corrections to the shared parent implementation. Reconcile the current
source writer, rights and consumers before a reviewed adoption or extraction.
Do not copy private product histories, credentials, runtime payloads or datasets
into this repository, or create a competing scheduler, queue, schema or shadow
dispatcher. Preserve exact historical contracts and readers for their original
records. A required current correction uses the existing owner and review flow.

Product records retain their own scope, source, rights and acceptance. Logical
parent governance does not manufacture an unsupported Linear API hierarchy or
authorize moving issue history. Reusable infrastructure lessons flow through
existing UIF obligations with explicit project/profile applicability.

Use bounded task branches and the established Git flow: develop for reviewed
integration and main for accepted releases. Local source, push, merge, deployment,
acknowledgment and runtime adoption are separate facts.

## Consequences

Integrate shared code independently of any individual product. Apply the
[operating policy](../agents/uif-worker-policy.md) and observe current holds.
Require [service acceptance evidence](../operations/business-as-usual.md)
before claiming autonomous operation. Preserve pending and uncertain effects.
