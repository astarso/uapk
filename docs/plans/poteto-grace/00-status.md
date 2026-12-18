# Status: poteto-grace

- Gate 1 — Product: APPROVED 2026-12-19
- Gate 2 — Architecture: APPROVED 2026-12-19
- Gate 3 — Program Design: APPROVED 2026-12-19
- Gate 4 — Slice plan: APPROVED 2026-12-19

## Slices
- [x] Slice 1 — tracer bullet: v2 policy, playbook catalog, scope, evidence on clean feature task
- [x] Slice 2 — playbook evidence rules and drift gates (STALE/UNPROVED/ORPHAN, self-acceptance, bug-fix chain)
- [ ] Slice 3 — measure command and full-profile measure gate
- [ ] Slice 4 — replay subcommand
- [ ] Slice 5 — review/acceptance subcommand
- [ ] Slice 6 — docs, examples, principles, installer, checksums, ADR
- [ ] Slice 7 — hardening, full suite, handoff evidence

## Notes for a fresh session

Decisions agreed with the owner in chat before Gate 1:

- Evidence supports both modes: an immutable run artifact in `--out` (`evidence.json` next to `report.json`) and validation of an existing artifact passed via `--evidence`. If an evidence file is inside the repository, its path is excluded from `code_hash`.
- Observation contains machine facts only (check id, argv, cwd, exit code, status, duration, log SHA-256, commit SHA, code/policy/runner hashes). Free-text agent observations are not evidence.
- Defeater is structural only, with no free-text portion, and must be checkable by replay.
- Scope gate uses `--plan` and `--task`: `plan.base` equals `--base`; the real `git diff --name-only --no-renames base..target` must be fully contained in the selected task's `writes`.
- Playbooks define required machine evidence kinds; principles that cannot be checked mechanically remain reviewer criteria. Start with three JSON playbooks: bug-fix, feature, refactoring. Steps and evidence kinds live in JSON only, without a duplicate Markdown copy.
- `bug-fix` evidence that failed before the fix comes from an artifact recorded at a failing intermediate commit; final verification checks the base -> failing -> fix chain.
- Measure is a separate `verify.py measure` command; `full` verification checks measurement freshness and kill rate for checks where measure is enabled.
- Replay is a separate `verify.py replay` subcommand that re-runs checks against the recorded evidence and compares consistency.
- New gates are mandatory in a new policy version; old policies require explicit migration.
- Acceptance is structurally separate: `verify.py` never writes `accepted`; agent-supplied acceptance fields are blocked with a dedicated finding; the reviewer decision is a separate artifact bound to `report_sha256`, `sha`, and `base`. No cryptographic identity; the limitation is documented.
