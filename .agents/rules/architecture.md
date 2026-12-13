# Architectural decisions

Check requirements, current decisions, and actual system boundaries. Record the rationale for significant choices and revisions to accepted decisions in the project registry. For a local, reversible change, a test and a brief explanation where needed will suffice. See [when and how to write an ADR](../guides/adr.md).

## Risk assessment

- Who owns the data and business rules? If there are multiple sources, how do you resolve conflicts, update derived views, and maintain version compatibility?
- Which consumers depend on the contract you plan to change? How will you maintain compatibility or carry out an agreed migration?
- Where are the transaction and snapshot boundaries? How can you test concurrent reads and failed updates to caches, indexes, or replicas?
- How do background operations limit resource use and handle cancellation, retries, idempotency, and recovery?
- If extensibility is a requirement, which independent consumers or extensions demonstrate the need?

## Supporting evidence

Compare options against requirements and maintenance costs. Verify disputed capabilities in the source code, documentation for the exact version, or a reproducible experiment. Check dependency licenses and compatibility. Keep third-party benchmarks out of the project SLA.

Enforce verifiable invariants through types, tests, and dependency constraints. Link to those checks from the decision record. See [choosing controls](../guides/harness.md).
