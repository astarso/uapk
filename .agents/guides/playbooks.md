# Playbooks, principles, and evidence

Playbooks turn task discipline into machine-checkable expectations. A workplan task names one playbook, the workflow follows its steps, and [verification policy v2](verification.md) checks that the task produced the evidence the playbook requires. The six cross-cutting rules are in [engineering principles](../rules/principles.md).

## Routing

Choose the playbook that matches the task type before writing code and record it in the workplan task:

| Task type | Playbook | Required target evidence |
|---|---|---|
| Existing behavior is wrong | [`bug-fix`](../playbooks/bug-fix.json) | `regression` PASS on target and FAIL on an ancestor commit for the same check |
| New observable behavior | [`feature`](../playbooks/feature.json) | `acceptance` PASS on target |
| Structure changes, behavior unchanged | [`refactoring`](../playbooks/refactoring.json) | `behavior_pin` PASS and `equivalence` PASS on target |

The selected workplan task in a verified change declares a playbook (other tasks in the plan may omit it):

```json
{
  "version": 1,
  "base": "<full base commit SHA>",
  "tasks": [
    {"id": "T-01", "title": "Fix duplicate submit", "depends_on": [],
     "writes": ["src/submit.py", "tests/test_submit.py"], "resources": [],
     "playbook": "bug-fix"}
  ]
}
```

If no playbook fits, ask the owner before changing policy or adding a playbook under `.agents/playbooks/`. Playbooks are protected baseline inputs and are validated by `verify.py validate`.

## Playbook format

Each playbook is a JSON file named `<id>.json`:

```json
{
  "version": 1,
  "id": "bug-fix",
  "title": "Bug fix",
  "applies_when": "...",
  "steps": [{"id": "reproduce", "action": "...", "evidence": ["repro_failed"]}],
  "required_evidence": [
    {"id": "repro_failed", "kind": "regression", "outcome": "FAIL", "subject": "ancestor"},
    {"id": "regression_passes", "kind": "regression", "outcome": "PASS", "subject": "target", "same_check": "repro_failed"}
  ],
  "review_criteria": ["..."]
}
```

- `steps` is the ordered sequence shown to the agent. A step may reference evidence rule IDs.
- `required_evidence` defines the machine rules checked by `verify.py run --profile full`. `kind` is one of `regression`, `acceptance`, `behavior_pin`, `equivalence`, or `general`; `outcome` is `PASS` or `FAIL`; `subject` is `target` or `ancestor`. `same_check` links two rules that must be satisfied by the same check ID.
- Checks in `verification.json` declare which `evidence_kind` they produce. `general` checks still prove requirements but do not satisfy a playbook-specific evidence rule.
- `review_criteria` lists what a separate reviewer must judge. Non-mechanical principles such as root-cause quality and subtraction remain here instead of pretending a script can prove them.

## Evidence and gates

`verify.py run` writes `evidence.json` next to `report.json` in `--out`. Each record contains machine facts only:

- `observation`: check arguments, cwd, status, exit code, duration, log name and log SHA-256 matching the record and policy check;
- `defeater`: the structural replay condition (`kind: replay_differs`, check ID, expected status and exit code);
- `hashes`: commit SHA, base SHA, `code_sha256`, `policy_sha256`, `runner_sha256`, and `playbook_sha256`.

There is no free-text agent observation; `status` and `exit_code` must agree with `observation` and with status semantics (`PASS` exits 0, `FAIL` non-zero, `BLOCKED` null with a reason). Optional measurements are referenced by artifact SHA-256 in `evidence.json`. An immutable evidence file can also be passed with `--evidence PATH` (repeatable); if it lies inside the repository, its literal path is recorded in `excluded_paths` and excluded from `code_sha256` when it is a tracked evidence/measurement artifact at the subject commit, and `replay` applies the same validated exclusions. The input file itself must be a regular file that is not a symbolic link.

Policy v2 gates check:

- `SCOPE_VIOLATION`: real `git diff base..target` contains paths outside the selected task's `writes`;
- `PLAYBOOK_EVIDENCE_MISSING`: the selected playbook's required evidence rules are not satisfied;
- `STALE_EVIDENCE`: supplied evidence or measurement hashes do not match the current subject;
- `UNPROVED_REQUIREMENT`: a machine requirement has no fresh passing evidence in `full`;
- `ORPHANED_EVIDENCE`: evidence references an unknown or unlinked requirement or check, or a measurement references a check without a measure configuration;
- `MISSING_OBSERVATION`, `MISSING_DEFEATER`, `EVIDENCE_INVALID`: malformed or incomplete evidence;
- `SELF_ACCEPTANCE_FORBIDDEN`: agent-controlled input declares `acceptance` or `accepted`;
- `MEASUREMENT_MISSING`, `INVALID_MEASUREMENT`, `LOW_KILL_RATE`: measure gate failures for checks with `measure` configured.

Gate findings are recorded as structured findings entries. Gate-only failures yield `BLOCKED` (exit code 2) with the first finding code as `reason`; early run blocks (`POLICY_DRAFT`, `DIRTY_WORKTREE`, `PROTECTED_CHANGE_REQUIRES_POLICY_REVIEW`, `WORKTREE_CHANGED`, `VERIFICATION_INPUT_CHANGED`, `EVIDENCE_INTEGRITY_FAILURE`, `CHECK_BLOCKED`) may report status and `reason` without findings entries. If an executed check itself fails, the report keeps `FAIL` (exit code 1) while findings are still recorded. The ancestor evidence exemption applies only in `full`, when the selected playbook has ancestor rules, and to artifacts containing matching ancestor evidence; otherwise older-commit artifacts are `STALE_EVIDENCE`. `fast` remains partial: it enforces scope, schema, and drift checks that apply, but skips full-profile coverage, playbook evidence rules, and measurements. `fast` never grants acceptance, and `review` rejects any report whose profile is not `full`.

## Bug-fix chain

`bug-fix` needs proof that the defect existed before the fix and is gone after it. Commit the failing regression check on an intermediate commit between the plan base and the fix, then record evidence at that failing commit with the same policy, runner, and playbook as the final run. A failing run still writes `evidence.json` once checks are collected.

```sh
# On the failing intermediate commit, with the same plan base:
python3 .agents/tools/verify.py run --profile full --base "$BASE_SHA" \
  --plan ../workplan.json --task T-01 --out ../failing-evidence

# After the fix, pass the failing evidence to the final full run:
python3 .agents/tools/verify.py run --profile full --base "$BASE_SHA" \
  --plan ../workplan.json --task T-01 \
  --evidence ../failing-evidence/evidence.json --out ../final-evidence
```

The final run checks that the failing artifact's commit is an ancestor of the target and a descendant-or-equal of the base, that its code hash matches that ancestor tree (using the artifact's `excluded_paths`), that policy/runner/playbook hashes match current values, and that the same check passes on the target. Requiring matching policy/runner/playbook hashes means a failure recorded before editing the policy, runner, or playbook is stale; rerun the failing check in that case. Trusted policy, runner, playbook, and bench files are rechecked during the run; changing them mid-run yields `BLOCKED` with `VERIFICATION_INPUT_CHANGED`.

## Measure

A check can be measured against planted defects by adding a measure configuration to the check in `verification.json`:

```json
"measure": {"bench": "bench/unit.json", "min_kill_rate": 0.75}
```

The bench file lives relative to the policy directory (for example `.agents/bench/unit.json`), is confined to that directory, and has this shape:

```json
{
  "version": 1,
  "target": "src/example.py",
  "clean": "clean/example.py",
  "mutants": [
    {"id": "m1", "class": "boundary", "file": "mutants/m1_example.py"}
  ]
}
```

`target` is a literal repository path; `clean` is optional; `mutants` is a nonempty list (at most 1024) of objects with case-insensitively unique `id`, identifier `class`, and literal `file`. Mutant IDs `acceptance` and `accepted` (case-insensitive) are reserved and rejected because they become measurement hash keys subject to the self-acceptance key scan. Clean and mutant files are relative to the bench file, must be regular files without symlinks, and must stay inside the policy directory. A complete example is shipped in `.agents/examples/measure-bench/`. Run measurement separately:

```sh
python3 .agents/tools/verify.py measure --check unit --out ../measure-unit
```

The command stages tracked files in a temporary copy for the clean run and each mutant (submodule gitlinks are skipped; symlinked temp directories are resolved). A mutant is `KILLED` when the check exits non-zero (timeout counts as failure), `SURVIVED` when it exits zero, and `INVALID` when the check cannot run normally. Clean failure is `BLOCKED` with `CLEAN_FAILED`; any `INVALID` mutant blocks the measurement. Measurement rechecks HEAD, worktree, policy, runner, bench, clean, and mutant hashes around runs; changes block with `WORKTREE_CHANGED`, `VERIFICATION_INPUT_CHANGED`, or `EVIDENCE_INTEGRITY_FAILURE`. Valid measurements pass at or above `min_kill_rate` and fail otherwise. `full` requires a fresh `PASS` measurement artifact for every check with `measure`, passed via `--evidence`. Any supplied measurement artifact is validated in both profiles: `sha` must resolve to an existing target-or-ancestor commit whose full tree digest equals the recorded `hashes.code_sha256` (otherwise `EVIDENCE_INVALID`), and the code tree digest, policy, runner, bench, clean fixture, and mutant hashes are compared with the current subject (excluding tracked supplied evidence/measurement artifact paths from the current `code_sha256`), so committing a tracked measurement artifact alone does not stale it when its path is excluded while any other input change does.

## Replay and review

`replay` re-runs checks recorded in a run-evidence artifact against a clean checkout of the same commit and compares status and exit code, ignoring log bytes:

```sh
python3 .agents/tools/verify.py replay --evidence ../final-evidence/evidence.json --out ../replay-01
```

Mismatches, stale subject hashes, a `base` that is not an existing ancestor commit of the target, non-object or malformed evidence, missing fields, contradictory observations, and acceptance keys block with exit code 2 and a report; replay also rechecks policy, runner, playbook, and effective GRACE integrity, applies the artifact's validated `excluded_paths` when recomputing `code_sha256`, and revalidates scenario logs/contracts when the optional [GRACE model](grace.md) is configured.

Only a separate reviewer records acceptance. `run` never writes `accepted` and keeps `integration_authorized: false`. Review accepts only a complete `full`-profile `PASS` report (version 2, no findings or protected changes, all checks PASS with integer exit 0 and per-check `reason: null`, full check fields, valid `evidence_sha256`, report `reason: null`); malformed reports fail `REVIEW_INVALID` and `fast`/partial reports fail `REPORT_NOT_PASS`. The reviewer creates a decision JSON bound to the report:

```json
{
  "version": 1,
  "kind": "review-decision",
  "reviewer": "reviewer-id",
  "decision": "accepted",
  "report_sha256": "<sha256 of report.json>",
  "sha": "<report sha>",
  "base": "<report base>",
  "policy_sha256": "<report policy hash>",
  "runner_sha256": "<report runner hash>",
  "manual_requirements": [{"id": "R-2", "decision": "accepted", "note": "reviewed"}]
}
```

```sh
python3 .agents/tools/verify.py review --report ../final-evidence/report.json \
  --decision ../review-decision.json --out ../review-01
```

`accepted` requires every manual requirement in the report to be decided `accepted`; unknown or duplicate manual IDs are rejected. The `--out` directory must be new and outside the repository root. `--root` must be an existing Git repository root: it is required for the Python API, defaults in the CLI to the repository containing `verify.py`, and must be passed explicitly as `--root "$CANDIDATE"` when a trusted KIT checkout reviews another repository. Local identity is procedural, not cryptographic: the command binds and validates the artifact, but cannot prove who ran it. Keep the decision file and evidence in protected storage.
