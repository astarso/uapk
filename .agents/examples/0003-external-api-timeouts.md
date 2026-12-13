# ADR-0003. Limit the wait for external operations

- Status: proposed
- Date: 2026-02-02
- Implementation: NOT_STARTED
- Owner: TBD
- Approval: TBD
- Supersedes: -
- Superseded by: -

## Context

The example application calls an external service while handling a user request. A network failure can tie up resources indefinitely. The latency target is still unknown.

## Alternatives

Waiting indefinitely is simple but makes resource use hard to control. A shared deadline with bounded retries requires cancellation support. A background operation works only if the contract allows asynchronous results.

## Decision

We propose a single deadline for the request. Pass the remaining time to each external call and retry only idempotent operations. Set the deadline once the requirements are known.

## Consequences

A deadline limits how long the service holds resources, but some slow operations will fail. Define a clear, typed error and verify behavior after cancellation.

## Verification and implementation

Test slow and unavailable services. Verify cancellation and ensure the application never repeats a non-idempotent write. Revisit this decision if the user contract becomes asynchronous. Limit work to an investigation until approval.

## Sources and references

The external integration is fictional. The exact target is TBD.
