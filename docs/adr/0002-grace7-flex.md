# ADR-0002. Add an optional GRACE requirement, context, and log model

- Status: accepted
- Date: 2026-12-19
- Implementation: VERIFIED
- Verified SHA: 07710c78d0902da203a8d74bd0ab54d65b3bd5c9e5affe485f4c1a0815be2951
- Evidence: docs/plans/grace7-flex/ACCEPTANCE.md
- Owner: Project owner
- Approval: Approved by the project owner at software-factory Gates 1-4 on 2026-12-19
- Supersedes: -
- Superseded by: -

## Context

`poteto-grace` enforces policy v2, playbooks, scope, machine evidence,
measurement, replay, and separate review, but it starts from a trusted policy
and checks a final commit. It does not connect business requirements to
module-level code links, generated agent context, structured runtime logs,
semantic contracts, or end-to-end scenario evidence. A clean `PASS` could
therefore coexist with a wrong business rule or an unlinked requirement.
GRACE-7-class mechanisms add semantic traceability and context, but should
remain optional and lighter than a formal proof assistant or heavy registry.

## Alternatives

- Keep policy v2 and evidence gates only: rejected because the product needs
  requirement-to-code/log/contract traceability and reviewable semantic proof.
- Make every GRACE feature mandatory for all projects: rejected because small
  projects and existing policy-v2 users need opt-in adoption and selectable
  rigor.
- Clone a full formal verifier or proof assistant: rejected because the goal
  is business-requirement traceability and semantic checks, not machine-code
  proof terms or a dependent type theory.
- Put GRACE in a separate service/database: rejected because local files,
  Git, Python stdlib, and hash-bound artifacts suffice and preserve the KIT's
  offline workflow.

## Decision

Add an optional trusted `.agents/grace/` model next to the policy. It contains
JSON config, requirements, contracts, log schema, and scenario bindings, plus
XML-like module headers in tracked source files and generated managed context
blocks in per-directory `AGENTS.md`. Four runtime modules (`grace_logs.py`,
`grace_context.py`, `grace_model.py`, `grace.py`) implement validation,
semantic assertions, context generation, graph/trace projections, and the
CLI. `verify.py run` checks static graph/source/context gates and validates
JSONL scenario logs and semantic contracts after scenario-bound checks;
`replay.py` revalidates them; `measure.py` and `verify.py` use an effective
`runner_sha256` that folds in the trusted GRACE file digest when enabled.
Existing report/evidence schemas and policy-v2 behavior stay unchanged when
the grace directory is absent. Profiles `light`, `standard`, and `strict`
select how much completeness is required.

## Consequences

Projects gain requirement-to-module-to-check-to-scenario-to-contract-to-log
traceability, generated per-directory context, structured JSONL log
validation with classifiers and semantic assertions, and observable
profiles. Trusted GRACE model changes stale evidence through
`runner_sha256`; candidate headers, prototypes, and context stale through
`code_sha256`. Costs are module header maintenance, generated context
updates, and the requirement that scenario-bound checks emit pure JSONL.
Semantic contracts are only as strong as the trusted requirements and log
schema; this is still not formal verification, not cryptographic reviewer
identity, and still requires isolated execution of untrusted project
commands. See the [GRACE guide](../../.agents/guides/grace.md).

## Verification and implementation

Regression coverage in `tests/test_grace.py` proves clean light, standard,
and strict flows, graph/trace binding, context update/preservation, log and
classifier validation, semantic assertion failures, trusted-model stale
evidence, replay semantic revalidation, prototype/source checks, planted
violations, and guarded artifact publication/cleanup. The
[program design](../../docs/plans/grace7-flex/03-program-design.md) and
[slice plan](../../docs/plans/grace7-flex/04-slices.md) record the full
implementation and test plan. Three independent reviewer sessions
(requirements, adversarial security, and documentation/installation) returned
ACCEPT with zero remaining findings at any severity on accepted code revision
`2e520629c219d5586514d8bd4d32158801c727d805577b11817ab3a12b871c5f`; the final verification suite is
302 tests OK with checksum, ADR structure, and draft validation checks
passing. The `Verified SHA` above is the docs-only acceptance-record commit
carrying [ACCEPTANCE.md](../plans/grace7-flex/ACCEPTANCE.md) on top of that
accepted code revision, with identical code and test trees.

## Sources and references

- [GRACE guide](../../.agents/guides/grace.md)
- [Verification guide](../../.agents/guides/verification.md)
- [Playbooks and evidence guide](../../.agents/guides/playbooks.md)
- [Product plan](../plans/grace7-flex/01-product.md)
- [Architecture plan](../plans/grace7-flex/02-architecture.md)
- [Program design plan](../plans/grace7-flex/03-program-design.md)
- [ADR-0001](0001-poteto-grace-discipline.md)
