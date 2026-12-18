# Playbooks, principles, and evidence

Playbooks turn task discipline into machine-checkable expectations. A workplan task names one playbook, the workflow follows its steps, and [verification policy v2](verification.md) checks that the task produced the evidence the playbook requires. The six cross-cutting rules are in [engineering principles](../rules/principles.md).

## Routing

Choose the playbook that matches the task type before writing code and record it in the workplan task:

| Task type | Playbook | Required target evidence |
|---|---|---|
| Existing behavior is wrong | [`bug-fix`](../playbooks/bug-fix.json) | `regression` PASS on target and FAIL on an ancestor commit for the same check |
| New observable behavior | [`feature`](../playbooks/feature.json) | `acceptance` PASS on target |
| Structure changes, behavior unchanged | [`refactoring`](../playbooks/refactoring.json) | `behavior_pin` PASS and `equivalence` PASS on target |

Every workplan task in a verified change declares a playbook:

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

- `observation`: check arguments, cwd, status, exit code, duration, log name and log SHA-256;
- `defeater`: the structural replay condition (`kind: replay_differs`, check ID, expected status and exit code);
- `hashes`: commit SHA, base SHA, `code_sha256`, `policy_sha256`, `runner_sha256`, and `playbook_sha256`.

There is no free-text agent observation. Optional measurements are referenced by artifact SHA-256 in `evidence.json`. An immutable evidence file can also be passed with `--evidence PATH` (repeatable); if it lies inside the repository, its path is excluded from `code_sha256`.

Policy v2 blocks acceptance (`BLOCKED`, exit code 2) when any gate finds:

- `SCOPE_VIOLATION`: real `git diff base..target` contains paths outside the selected task's `writes`;
- `PLAYBOOK_EVIDENCE_MISSING`: the selected playbook's required evidence rules are not satisfied;
- `STALE_EVIDENCE`: supplied evidence or measurement hashes do not match the current subject;
- `UNPROVED_REQUIREMENT`: a machine requirement has no fresh passing evidence in `full`;
- `ORPHANED_EVIDENCE`: evidence references an unknown or unlinked requirement, check, or playbook input;
- `MISSING_OBSERVATION`, `MISSING_DEFEATER`, `EVIDENCE_INVALID`: malformed or incomplete evidence;
- `SELF_ACCEPTANCE_FORBIDDEN`: agent-controlled input declares `acceptance` or `accepted`;
- `MEASUREMENT_MISSING`, `INVALID_MEASUREMENT`, `LOW_KILL_RATE`: measure gate failures for checks with `measure` configured.

`fast` remains partial: it enforces scope, schema, and drift checks that apply, but does not require full-profile coverage or measurements. `fast` never grants acceptance.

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

The final run checks that the failing artifact's commit is an ancestor of the target and a descendant of the base, that its code hash matches that ancestor tree, that policy/runner/playbook hashes match current values, and that the same check passes on the target. Requiring matching policy/runner/playbook hashes means a failure recorded before editing the policy, runner, or playbook is stale; rerun the failing check in that case.

## Measure

A check can be measured against planted defects by adding a measure configuration to the check in `verification.json`:

```json
"measure": {"bench": "bench/unit.json", "min_kill_rate": 0.75}
```

The bench file lives relative to the policy directory (for example `.agents/bench/unit.json`) and references a repository `target` plus optional `clean` and `mutants` files relative to the bench file. Run measurement separately:

```sh
python3 .agents/tools/verify.py measure --check unit --out ../measure-unit
```

The command stages tracked files in a temporary copy for the clean run and each mutant. A mutant is `KILLED` when the check exits non-zero (timeout counts as failure), `SURVIVED` when it exits zero, and `INVALID` when the check cannot run normally. Clean failure is `BLOCKED` with `CLEAN_FAILED`; any `INVALID` mutant blocks the measurement. Valid measurements pass at or above `min_kill_rate` and fail otherwise. `full` requires a fresh `PASS` measurement artifact for every check with `measure`, passed via `--evidence`. Measurements are bound to the full code tree hash, so rerun `measure` after code changes.

## Replay and review

`replay` re-runs checks recorded in a run-evidence artifact against a clean checkout of the same commit and compares status and exit code, ignoring log bytes:

```sh
python3 .agents/tools/verify.py replay --evidence ../final-evidence/evidence.json --out ../replay-01
```

Mismatches, stale subject hashes, malformed evidence, missing fields, and acceptance keys block with exit code 2.

Only a separate reviewer records acceptance. `run` never writes `accepted` and keeps `integration_authorized: false`. The reviewer creates a decision JSON bound to a `PASS` report:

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

`accepted` requires every manual requirement in the report to be decided `accepted`; unknown or duplicate manual IDs are rejected. Local identity is procedural, not cryptographic: the command binds and validates the artifact, but cannot prove who ran it. Keep the decision file and evidence in protected storage.
