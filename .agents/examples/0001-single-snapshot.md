# ADR-0001. Keep a single catalog snapshot

- Status: superseded
- Date: 2026-01-10
- Implementation: IMPLEMENTED
- Owner: Module owner (fictional)
- Approval: Approved by the owner on 2026-01-10 (fictional)
- Supersedes: -
- Superseded by: ADR-0002

## Context

The example service originally used the catalog only during scheduled imports. Readers did not need access during updates, and ease of operation was a priority.

## Alternatives

A single snapshot uses less space and simplifies cleanup. Versioned snapshots allow reads during preparation but require version tracking and cleanup.

## Decision

Keep one snapshot and suspend reads during a full import. This works only for the original use case with a maintenance window.

## Consequences

The service tracks less state. The catalog is unavailable during imports, and failed imports must restart.

## Verification and implementation

Check that the service rejects reads during imports and never returns partial results. The example status IMPLEMENTED makes no claim that anyone ran these tests.

## Sources and references

The original requirement for periodic updates is fictional. [ADR-0002](0002-versioned-publication.md) supersedes this decision because readers now need continuous access. This record preserves the original rationale.
