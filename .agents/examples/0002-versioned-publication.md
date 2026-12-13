# ADR-0002. Publish matching versions of the catalog and its index

- Status: accepted
- Date: 2026-02-01
- Implementation: NOT_STARTED
- Owner: Module owner (fictional)
- Approval: Approved by the owner on 2026-02-01 (fictional)
- Supersedes: ADR-0001
- Superseded by: -

## Context

Readers now need continuous access to the catalog. A separate indexing job can fail. Publishing new entries before the index is ready would leave search results incomplete. EX-01 requires that readers never see a release if preparation fails. EX-02 requires each response to use compatible catalog and index versions. Building the index must not block reads for extended periods.

We assume the storage system can atomically switch a pointer to a prepared release. We still need to verify the exact API. This decision leaves the database mechanism open.

## Decision criteria

The design must satisfy EX-01 and EX-02 and avoid holding a transaction open while an external process builds the index. Compare ease of recovery, extra storage, and operational effort. The example specifies no numerical SLA.

## Alternatives

| Option | EX-01/02 | Consequences |
|---|---|---|
| Single snapshot with a maintenance window | Interrupts reads | Simpler operation at the cost of downtime |
| One transaction for the entire process | External indexing takes too long | Prolonged locks and uncertain external results |
| Staging with an atomic pointer switch | Meets both requirements if the invariants hold | Two versions, cleanup, and fencing |

## Decision

Build the catalog and index under a new release ID. Check that the manifest is complete, then atomically switch the active release pointer. Each reader pins a consistent snapshot for the duration of its operation. A staging failure leaves the published pointer intact. Delete old versions only after readers finish and the agreed retention period expires. If the required atomic operation is unavailable, suspend implementation until we revisit the decision.

## Consequences

Readers retain access to a reproducible version even if preparation fails. The service needs extra storage, cleanup, and coordination among active readers and competing publishers. A worker could publish after losing authority, so publication requires fencing or a conditional update. A separate freshness policy governs how long readers may use an older release.

## Verification and implementation

| Invariant | Check | Status |
|---|---|---|
| G1 remains available while G2 is in preparation | Read live data during staging | NOT_RUN |
| An incomplete G2 stays unpublished | Interrupt indexing halfway through | NOT_RUN |
| Readers never mix versions | Issue a concurrent request during the switch | NOT_RUN |
| A stale worker cannot change the pointer | Expire its authority and attempt a late publication | NOT_RUN |

Build the first versioned release from existing data, verify reader compatibility, and switch the active pointer. Roll back to a compatible release that is still current enough. If the schema is incompatible, agree on a forward fix. Implementation has yet to begin. Add the command and evidence to the task once the team selects a storage system.

## When to revisit

Write a new ADR if the storage system lacks an atomic conditional switch, measurements show unacceptable storage costs, or availability or consistency requirements change.

## Sources and references

The context describes fictional requirements EX-01 and EX-02. This decision supersedes [ADR-0001](0001-single-snapshot.md). The approval and data are illustrative. No experiments have run.
