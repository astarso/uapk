# Architecture: poteto-grace

## Fit

The feature extends the existing KIT tools and data instead of adding a separate
registry or service:

- `.agents/tools/verify.py` remains the main entry point: policy validation,
  `run`, and the new `replay`, `measure`, and `review` subcommands.
- `.agents/tools/workplan.py` keeps dependency/resource conflict validation,
  gains an optional `playbook` field on tasks, and exposes the scope check used
  by `verify.py`.
- New stdlib-only modules next to them:
  - `kit_common.py` — validation, JSON, hashing, and Git helpers shared by
    `verify.py` and `workplan.py` (removes the current `workplan -> verify`
    import direction).
  - `playbooks.py` — loads and validates JSON playbooks and checks required
    evidence rules.
  - `evidence.py` — evidence/measurement schemas, hash calculations, drift
    classification, self-acceptance detection, reviewer decision validation.
  - `measure.py` — staged copies, bench validation, mutation runs, measurement
    artifact.
  - `replay.py` — re-runs recorded checks and compares consistency.
- `.agents/playbooks/{bug-fix,feature,refactoring}.json` — the three initial
  playbooks. Steps and evidence kinds live in JSON only; there is no duplicate
  Markdown copy.
- `.agents/rules/principles.md` — six principles with trigger, rule, and
  enforcement type (`evidence`, `measure`, or `review`). Playbook JSON encodes
  the machine-enforceable part; the rest is reviewer criteria.
- `.agents/guides/verification.md`, a new playbook/evidence guide, README files,
  `CHANGELOG.md`, examples, tests, and `SHA256SUMS.txt` are updated.

`runner_sha256` becomes a SHA-256 over the sorted runtime module files
(`kit_common.py`, `workplan.py`, `playbooks.py`, `evidence.py`, `measure.py`,
`replay.py`, `verify.py`) located next to `verify.py`; `adr.py` is excluded.
Playbook files are hashed separately into evidence. Playbooks are loaded from
`policy_path.parent / "playbooks"` so a trusted baseline policy also supplies
trusted playbooks in CI.

No network endpoints. CLI surface:

- `verify.py validate`
- `verify.py run --profile fast|full --base SHA --plan PLAN --task ID --out DIR [--evidence PATH ...]`
- `verify.py replay --evidence PATH --out DIR`
- `verify.py measure --check ID --out DIR`
- `verify.py review --report PATH --decision PATH --out DIR`
- `workplan.py PLAN` (unchanged CLI)

In policy version 2, `run` requires `--base`, `--plan`, and `--task` for both
profiles. Policy version 1 is rejected with an explicit migration message
instead of silently keeping the old behavior.

## Data

### Policy version 2 (`verification.json`)

Same top-level fields as today: `version`, `state`, `requirements`, `checks`,
`protected_paths`. `version` must be `2`. Requirements are unchanged.

Each check keeps existing fields and adds:

- `evidence_kind` (required): one of `regression`, `acceptance`,
  `behavior_pin`, `equivalence`, `general`.
- `measure` (optional): `{"bench": "<literal path>", "min_kill_rate": 0.8}`.
  `bench` is relative to the policy's directory (`policy_path.parent`), so the
  bench files come from the same trusted baseline as the policy. `min_kill_rate`
  is a number with `0 < min_kill_rate <= 1`.

`state`, coverage, protected paths, IDs, cwd, timeout, and argv rules stay as
in version 1. `validate` also validates the playbook directory.

### Playbook JSON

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

- Step IDs and required-evidence IDs are unique identifiers; actions and
  review criteria are nonempty strings; every step evidence reference exists.
- `kind` is one of the five check evidence kinds; `outcome` is `PASS` or
  `FAIL`; `subject` is `target` or `ancestor`.
- `same_check` links two rules: the same check ID must satisfy both (used for
  bug-fix failing/passing regression pair).
- Initial rules:
  - `bug-fix`: `regression` FAIL on an ancestor and PASS on target, same check.
  - `feature`: `acceptance` PASS on target.
  - `refactoring`: `behavior_pin` PASS on target and `equivalence` PASS on
    target.

### Workplan (`workplan.json`)

Plan format stays `version: 1`; each task may declare an optional `playbook`
identifier. Existing plans remain valid for standalone `workplan.py`. A v2
verification requires the selected task to declare a known playbook.

### Bench and measurement artifact

Bench JSON lives next to the policy (for example `.agents/bench/unit.json`),
with mutant files referenced relative to the bench file:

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

`target` is the repository path replaced in a staged copy; `clean` is optional
(if present, it replaces `target` for the clean run). Mutant paths are literal,
regular files without symlinks. `measure` copies the tracked worktree to a
temporary directory outside the repository for the clean run and for each
mutant, then runs the check command.

`measurement.json` (written to `--out`):

```json
{
  "version": 1,
  "kind": "measurement",
  "check": "unit",
  "sha": "<commit>",
  "hashes": {"code_sha256": "...", "policy_sha256": "...", "runner_sha256": "...",
             "bench_sha256": "...", "clean_sha256": null, "mutants": {"m1": "..."}},
  "observation": {"clean": {"status": "PASS", "exit_code": 0, "reason": null, "log": "clean.log", "log_sha256": "..."},
                  "results": [{"id": "m1", "class": "boundary",
                               "status": "KILLED", "exit_code": 1,
                               "reason": null, "log": "mutant-m1.log", "log_sha256": "..."}],
                  "counts": {"killed": 1, "survived": 0, "invalid": 0},
                  "kill_rate": 1.0},
  "defeater": {"kind": "measurement_replay_differs", "check": "unit",
               "expected_kill_rate": 1.0},
  "min_kill_rate": 0.8,
  "status": "PASS|FAIL|BLOCKED",
  "reason": null
}
```

- Clean check must PASS; otherwise measurement is `BLOCKED` with
  `CLEAN_FAILED` (false reject).
- A mutant is `KILLED` when the check exits nonzero (timeout counts as FAIL as
  in `verify.py`), `SURVIVED` when it exits zero, `INVALID` when the check
  cannot start/complete normally (missing command, blocked setup). Any
  `INVALID` mutant makes the measurement `BLOCKED`.
- `kill_rate = killed / total_mutants` for completed runs. For an interrupted
  `BLOCKED` observation with partial results, `kill_rate` is informational
  `killed / executed_results` (or null when none executed); it never grants
  acceptance. Valid measurement with `kill_rate >= min_kill_rate` is `PASS`;
  below threshold is `FAIL` with `LOW_KILL_RATE`.
- The artifact records the generation commit in `sha` and its full Git tree
  digest in `hashes.code_sha256`; every supplied artifact is validated in both
  profiles and rejected with `EVIDENCE_INVALID` if its `sha` does not resolve
  to an existing target-or-ancestor commit with that tree digest. `full`
  additionally requires a fresh `PASS` measurement for each measure-configured
  check.

### Run evidence artifact

`run` always writes `evidence.json` next to `report.json` when policy v2 is
active and record collection was reached (including a failing run), so a
failing-commit run can produce ancestor evidence.

```json
{
  "version": 1,
  "kind": "run-evidence",
  "task": "T-01",
  "playbook": {"id": "bug-fix", "sha256": "..."},
  "base": "<base sha>",
  "sha": "<target sha>",
  "hashes": {"code_sha256": "...", "policy_sha256": "...", "runner_sha256": "..."},
  "records": [
    {
      "requirement": "R1",
      "check": "regression",
      "evidence_kind": "regression",
      "status": "PASS",
      "exit_code": 0,
      "reason": null,
      "observation": {"argv": ["..."], "cwd": ".", "status": "PASS", "exit_code": 0,
                      "duration_seconds": 0.12, "log": "regression.log", "log_sha256": "..."},
      "defeater": {"kind": "replay_differs", "check": "regression",
                   "expected_status": "PASS", "expected_exit_code": 0},
      "hashes": {"sha": "<target sha>", "base": "<base sha>",
                 "code_sha256": "...", "policy_sha256": "...",
                 "runner_sha256": "...", "playbook_sha256": "..."}
    }
  ],
  "measurements": [
    {"check": "unit", "artifact_sha256": "...", "status": "PASS",
     "min_kill_rate": 0.8, "kill_rate": 1.0}
  ],
  "excluded_paths": []
}
```

One record exists per `(requirement, check)` for every check that ran.
`observation` and `defeater` are always machine-generated from the run;
there is no free-text agent field. Defeater is structural: it states the
recorded outcome that `replay` must reproduce. Supplied evidence with missing
`observation` or `defeater` is rejected with a dedicated finding.

### Reviewer decision artifact

`verify.py review` validates a reviewer-authored decision file against a fresh
`report.json` and writes a bound `review.json` to its own `--out` directory:

```json
{
  "version": 1,
  "kind": "review-decision",
  "reviewer": "reviewer-id",
  "decision": "accepted|rejected",
  "report_sha256": "...",
  "sha": "<report sha>",
  "base": "<report base>",
  "policy_sha256": "...",
  "runner_sha256": "...",
  "manual_requirements": [{"id": "R2", "decision": "accepted|rejected", "note": "..."}]
}
```

The report must be a complete `full`-profile `PASS` report; when `decision` is
`accepted`, every manual requirement from the report must be marked
`accepted`. Reviewer identity and manual notes are the only free-text fields;
all comparison and report-check fields are validated. `run` never writes
`accepted`, never changes `integration_authorized: false`, and rejects any
`acceptance`/`accepted` keys in agent-controlled inputs (plan/evidence) with
`SELF_ACCEPTANCE_FORBIDDEN`.
Local identity is procedural, not cryptographic, and this limitation is
documented.

### Hash definitions

- `policy_sha256`: SHA-256 of raw policy bytes (existing).
- `runner_sha256`: SHA-256 over sorted `name\0sha256(module)` lines for the
  runtime modules listed in Fit.
- `code_sha256`: SHA-256 over `path\0mode\0type\0git-object-id\n` for every
  entry returned by `git ls-tree -r -z --full-tree <commit>`, excluding tracked
  supplied evidence/measurement paths inside the repository recorded in the
  artifact's `excluded_paths`. This is computable for the target and for any
  ancestor commit without a checkout. Measurement artifacts record the full
  tree digest of their generation commit and are validated against that
  commit. Commit SHAs accept 40 or 64 hex digits.
- `playbook_sha256`: SHA-256 of the playbook JSON file.
- `bench_sha256`, `clean_sha256`, and mutant hashes cover the trusted bench
  files; bench, clean, and mutant paths are validated as literal regular files
  under the policy directory, while `--evidence` artifacts are regular JSON
  files that may lie outside it.

## Flow

### `verify.py run` (policy v2)

1. Load and validate policy v2 and the playbook directory. Reject policy v1
   with `POLICY_VERSION_MIGRATION_REQUIRED`.
2. Require `--base`, `--plan`, `--task`. Validate the plan; selected task must
   exist and declare a known playbook. `plan.base` must equal `--base`.
3. Reject self-acceptance keys in plan and all supplied evidence inputs
   (`SELF_ACCEPTANCE_FORBIDDEN`).
4. Load supplied `--evidence` artifacts (run evidence and/or measurements).
   Validate schemas; missing `observation`/`defeater` or malformed fields are
   blocking findings.
5. Scope gate: compute the real `git diff --name-only -z --no-renames
   --ignore-submodules=none base target`; every changed path must fall under
   the selected task's `writes` (exact match or a parent directory prefix of
   the changed path, directional containment). Violations yield
   `SCOPE_VIOLATION`. Existing protected-change and clean-worktree checks
   remain in force.
6. Execute the selected checks in the clean target tree exactly as today,
   recording logs, exit codes, durations, and hashes; build fresh run evidence
   records with machine observation, structural defeater, and hashes.
7. Playbook gate: verify the playbook's `required_evidence` rules are met.
   Target rules are satisfied by fresh PASS records. Ancestor rules are
   satisfied by a supplied run-evidence artifact whose `sha` is an ancestor of
   target and descendant-or-equal of `base`, whose `policy_sha256`,
   `runner_sha256`, and `playbook_sha256` equal current values and whose
   `code_sha256` equals the computed tree hash of that ancestor commit, with
   the required check kind and FAIL outcome (and same check ID when
   `same_check`). Missing rules yield `PLAYBOOK_EVIDENCE_MISSING`.
8. Drift gate over supplied artifacts:
   - `STALE_EVIDENCE`: hashes do not match current target/policy/runner/
     playbook. The ancestor exemption applies only in `full` when the selected
     playbook declares ancestor-subject rules and the artifact contains
     matching ancestor evidence; otherwise an older-commit artifact is stale.
     Supplied measurement artifacts (in either profile) must match current code
     tree/policy/runner/bench/clean/mutant hashes, and their recorded
     generation `sha` must resolve to an existing target-or-ancestor commit
     whose full tree digest equals the recorded `hashes.code_sha256` (otherwise
     `EVIDENCE_INVALID`).
   - `UNPROVED_REQUIREMENT`: a machine requirement has no fresh PASS record in
     full profile.
   - `ORPHANED_EVIDENCE`: record references a requirement, check, or
     measurement check that does not exist in the current policy, or a check
     not linked to that requirement.
   - Missing observation/defeater or unknown structure yields
     `EVIDENCE_INVALID` with the specific missing-field reason.
9. Measure gate in `full`: every check with `measure` must have a fresh
   measurement artifact whose status is `PASS` (valid clean, no INVALID, and
   kill rate at least `min_kill_rate`). Missing -> `MEASUREMENT_MISSING`;
   stale -> `STALE_EVIDENCE`; `BLOCKED` -> `INVALID_MEASUREMENT`; `FAIL` ->
   `LOW_KILL_RATE`.
10. Write `report.json`, logs, and `evidence.json`; recompute evidence and
    report integrity as today. `fast` runs the same scope/schema/drift checks
    that apply, but skips full-profile coverage, playbook required-evidence
    rules, and measurements entirely; its status remains partial (`NOT_RUN`
    visible), it never grants acceptance, and `review` rejects non-`full`
    reports.
11. Status/exit codes stay `PASS=0`, `FAIL=1`, `BLOCKED=2`: an executed check
    failure keeps `FAIL` (findings are still recorded and `reason` carries the
    first gate finding code when present); gate-only findings yield `BLOCKED`
    with `findings: [{"code": ..., "message": ..., "where": {...}}]` and a
    concise `reason`. A blocked check without gate findings yields `BLOCKED`
    with `reason: CHECK_BLOCKED` and may have `findings: []`; early run blocks
    (`POLICY_DRAFT`, `DIRTY_WORKTREE`, `PROTECTED_CHANGE_REQUIRES_POLICY_REVIEW`,
    `WORKTREE_CHANGED`, `VERIFICATION_INPUT_CHANGED`,
    `EVIDENCE_INTEGRITY_FAILURE`) similarly report status and `reason` without
    requiring findings entries.

### `verify.py measure`

1. Validate policy v2; selected check must exist and have `measure` config.
2. Require clean worktree; copy tracked files to an isolated temp directory.
3. Run clean variant, then each mutant variant on a fresh copy.
4. Write `measurement.json` and logs to a new `--out` directory; exit 0 for
   `PASS`, 1 for `FAIL` (`LOW_KILL_RATE`), 2 for `BLOCKED`/invalid input.

### `verify.py replay`

1. Load policy v2 and a supplied `run-evidence` artifact; reject self-acceptance
   keys and malformed records.
2. Require clean checkout whose `sha`, `policy_sha256`, `runner_sha256`, and
   `playbook_sha256` match the evidence, and a `base` that is an existing
   ancestor commit of the target; otherwise `STALE_EVIDENCE`/`EVIDENCE_INVALID`/
   `BLOCKED`.
3. Re-run each recorded target check in a new `--out` directory and compare
   recorded status and exit code (not log bytes, which may contain timings).
   Any difference yields `REPLAY_MISMATCH`; the replay report records
   `expected`, `actual`, `match`, and log hashes. Exit 0 when all records match,
   2 otherwise. Replay never edits the original evidence.

### `verify.py review`

Validates a reviewer decision file against a complete `full`-profile `PASS`
report (version 2, no findings or protected changes, all checks PASS with exit
0, valid evidence hash), requires manual criteria decisions for acceptance,
writes `review.json` to a new `--out` directory outside the repository, and
returns 0 on valid accepted/rejected decision, 2 otherwise. `fast` or partial
reports are rejected.

## External

None. Python 3.10+ and Git only; no third-party packages or network access.
Like existing checks, `measure` executes project commands on staged copies, so
the existing isolation guidance applies. Temporary copies are created with
`tempfile`, outside the repository, and removed after the run.
