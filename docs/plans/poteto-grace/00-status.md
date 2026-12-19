# Status: poteto-grace

- Gate 1 — Product: APPROVED 2026-12-19
- Gate 2 — Architecture: APPROVED 2026-12-19
- Gate 3 — Program Design: APPROVED 2026-12-19
- Gate 4 — Slice plan: APPROVED 2026-12-19

## Slices
- [x] Slice 1 — tracer bullet: v2 policy, playbook catalog, scope, evidence on clean feature task
- [x] Slice 2 — playbook evidence rules and drift gates (STALE/UNPROVED/ORPHAN, self-acceptance, bug-fix chain)
- [x] Slice 3 — measure command and full-profile measure gate
- [x] Slice 4 — replay subcommand
- [x] Slice 5 — review/acceptance subcommand
- [x] Slice 6 — docs, examples, principles, installer, checksums, ADR
- [x] Slice 7 — hardening, full suite, handoff evidence

## Notes for a fresh session

Decisions agreed with the owner in chat before Gate 1:

- Evidence supports both modes: an immutable run artifact in `--out` (`evidence.json` next to `report.json`) and validation of an existing artifact passed via `--evidence`. A literal tracked schema-valid supplied evidence/measurement artifact inside the repository at the subject commit is recorded in `excluded_paths` and excluded from `code_sha256`; other paths are not excluded.
- Observation contains machine facts only (`argv`, `cwd`, `status`, `exit_code`, `duration_seconds`, `log`, `log_sha256`). Check id, requirement, evidence kind, status, exit code, reason, and the `sha`/`base`/`code_sha256`/`policy_sha256`/`runner_sha256`/`playbook_sha256` hashes are record fields. Free-text agent observations are not evidence.
- Defeater is structural only, with no free-text portion, and must be checkable by replay.
- Scope gate uses `--plan` and `--task`: `plan.base` equals `--base`; the real `git diff --name-only --no-renames base..target` must be fully contained in the selected task's `writes`.
- Playbooks define required machine evidence kinds; principles that cannot be checked mechanically remain reviewer criteria. Start with three JSON playbooks: bug-fix, feature, refactoring. Steps and evidence kinds live in JSON only, without a duplicate Markdown copy.
- `bug-fix` evidence that failed before the fix comes from an artifact recorded at a failing intermediate commit; final verification checks the base -> failing -> fix chain.
- Measure is a separate `verify.py measure` command; `full` verification checks measurement freshness and kill rate for checks where measure is enabled.
- Replay is a separate `verify.py replay` subcommand that re-runs checks against the recorded evidence and compares consistency.
- New gates are mandatory in a new policy version; old policies require explicit migration.
- Acceptance is structurally separate: `verify.py` never writes `accepted`; agent-supplied acceptance fields are blocked with a dedicated finding; the reviewer decision is a separate artifact bound to `report_sha256`, `sha`, `base`, `policy_sha256`, and `runner_sha256`. No cryptographic identity; the limitation is documented.
