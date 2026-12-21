# ADR-0001. Enforce playbooks and evidence gates in verification policy v2

- Status: accepted
- Date: 2026-12-19
- Implementation: VERIFIED
- Verified SHA: 2dec63560ae2cd180d1123e33ad2fa67c4caa4a09cbf09c57360060d68f0a928
- Evidence: docs/plans/poteto-grace/ACCEPTANCE.md
- Owner: Project owner
- Approval: Approved by the project owner at architecture and program-design gates on 2026-12-19
- Supersedes: -
- Superseded by: -

## Context

Verification policy version 1 ran configured commands and reported commit-specific results, but a `PASS` could still rest on the agent's self-report. An agent could reuse evidence from an older revision, edit paths outside the agreed task, rely on checks that do not detect defects, or claim acceptance itself. Task types such as bug fixes, features, and refactorings also had no enforced route for the evidence they require. The owner asked to combine poteto/pstack discipline with functional analogues of Vector GRACE mechanisms inside the existing `.agents` tools, without cloning the GRACE span/jsonl registry.

## Alternatives

- Keep policy version 1 and add optional flags: rejected because discipline would stay opt-in and old configured policies would keep passing without evidence gates.
- Clone the GRACE requirements registry with byte spans, `req_hash` from raw text, and jsonl ledgers: rejected as unnecessary weight that duplicates the existing policy and workplan.
- Add gate logic as separate manual scripts: rejected because gates would not affect the main `verify.py` exit code.
- Chosen: a new mandatory policy version with JSON playbooks, machine evidence artifacts, gates inside `verify.py run`, and separate `measure`, `replay`, and `review` subcommands.

## Decision

Verification policy format version 2 is required; version 1 is rejected with `POLICY_VERSION_MIGRATION_REQUIRED`. Every check declares an `evidence_kind`, every verified workplan task declares a `playbook`, and the three initial JSON playbooks (`bug-fix`, `feature`, `refactoring`) define steps, required evidence rules, and reviewer criteria. `verify.py run` records machine-only observation, a structural replay defeater, and code/policy/runner/playbook hashes in `evidence.json`, and blocks on scope violations, playbook evidence gaps, stale/orphaned/unproved evidence, missing observation or defeater, acceptance keys in agent-controlled inputs, and invalid or low-rate measurements in `full`. `verify.py measure` measures checks against clean and mutant copies; `verify.py replay` re-runs recorded checks and compares status and exit code; `verify.py review` validates a separate reviewer decision artifact bound to a passing report. Playbooks, playbook directory, and bench files are trusted baseline inputs resolved next to the policy.

## Consequences

Machine requirements now need fresh evidence tied to the actual run, and agents cannot mark their own work accepted. The cost is migration work for policy version 1 projects, a mandatory workplan task and base for both profiles, and a strict bug-fix chain whose failing artifact must share policy/runner/playbook hashes with the final run. Measurements record a generation commit and its full Git tree digest; validation requires the recorded commit to resolve to the target or an ancestor whose full tree digest matches the recorded code digest and compares the code tree digest, policy, runner, bench, clean fixture, and mutant hashes with the current subject (excluding tracked supplied evidence/measurement artifact paths from the current `code_sha256`). They must be rerun after those inputs change; committing a tracked measurement artifact alone does not stale it when its own path is excluded; `fast` remains partial without granting acceptance. Reviewer identity is procedural rather than cryptographic because local commands cannot authenticate a separate person. Commands and mutants still execute untrusted project code, so CI isolation remains necessary. These limits are documented in the verification and playbooks guides.

## Verification and implementation

The implementation adds `kit_common.py`, `playbooks.py`, `evidence.py`, `measure.py`, and `replay.py`, extends `verify.py` and `workplan.py`, and updates the installer and checksum manifest. Regression tests cover policy v1 rejection, scope violations, stale/orphan/unproved evidence, missing observation/defeater, self-acceptance keys, playbook rules including the bug-fix ancestor chain, measure outcomes, replay mismatches, reviewer decision binding, measurement generation tree-digest provenance, locale/encoding handling, deep JSON/acceptance-scan bounds, and bytecode-free CLI execution. A fresh independent audit revoked the earlier acceptance and identified remaining defects; remediation on branch `fix/audit-round2` resolved all findings, and three independent reviewer sessions confirmed code revision `2dec63560ae2cd180d1123e33ad2fa67c4caa4a09cbf09c57360060d68f0a928` with ACCEPT and zero remaining findings at any severity. Reviewer verdicts and verification results (234 tests OK; checksum, ADR structure, draft validation) are recorded in [ACCEPTANCE.md](../plans/poteto-grace/ACCEPTANCE.md).

## Sources and references

- [Playbooks and evidence guide](../../.agents/guides/playbooks.md)
- [Project verification guide](../../.agents/guides/verification.md)
- [Engineering principles](../../.agents/rules/principles.md)
- [Architecture plan](../plans/poteto-grace/02-architecture.md)
- [Program design plan](../plans/poteto-grace/03-program-design.md)
- poteto/pstack: <https://github.com/cursor/plugins/tree/main/pstack>
- Vector GRACE: <https://github.com/Osmosy/vector-grace>
