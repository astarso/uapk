# Project verification

`verify.py` runs commands from [verification.json](../verification.json), records evidence for a specific commit, and gates acceptance on scope, fresh evidence, playbook rules, and optional measurements. You need Python 3.10 or later and Git. Install project dependencies separately. Playbooks, evidence, measure, replay, and review are described in [playbooks and evidence](playbooks.md); the cross-cutting rules are in [engineering principles](../rules/principles.md).

## Configuration

Start with the [example](../examples/verification.example.json). Supply your own requirements, paths, and commands. Policy format version **2** is required; version 1 is rejected with `POLICY_VERSION_MIGRATION_REQUIRED`.

| Field | Value |
|---|---|
| `version` | File format version, currently `2`. Version 1 must be migrated explicitly. |
| `state` | `draft` during setup and `configured` after approval |
| `requirements` | A unique `id`, a `source`, a `description`, and a verification `method` for each requirement |
| `checks` | Commands, the requirement IDs they verify, an `evidence_kind`, and optional `measure` configuration |
| `protected_paths` | Files and directories whose changes require separate review |

Use `machine` for automated checks and `manual` for human review. If both apply, split the requirement into two criteria. Each automated criterion needs at least one command. The reviewer assesses manual criteria separately.

Each check keeps `id`, `argv`, `cwd`, `timeout_seconds`, `tier`, and `requirements`, and adds:

- `evidence_kind`: one of `regression`, `acceptance`, `behavior_pin`, `equivalence`, or `general`. Playbooks require specific kinds; see [playbooks and evidence](playbooks.md).
- `measure` (optional): `{"bench": "<literal path>", "min_kill_rate": 0.8}`. `bench` is relative to the policy directory and confined to it; `min_kill_rate` satisfies `0 < min_kill_rate <= 1`.

The following example checks one criterion in a Python project.

```json
{
  "id": "storage",
  "argv": ["python3", "-B", "-m", "unittest", "tests.test_storage.StorageContract.test_atomic_publish"],
  "cwd": ".",
  "timeout_seconds": 120,
  "tier": "fast",
  "evidence_kind": "general",
  "requirements": ["R-EX-01"]
}
```

- Put each argument in a separate `argv` element. The script does not interpret pipelines, redirection, or shell variables. Use trusted commands and arguments.
- Set `cwd` relative to the project root. Specify an integer timeout from 1 to 86400 seconds.
- The `fast` profile runs only fast checks. Define at least one. The `full` profile runs both groups.
- Set `requirements` to a nonempty list of automated criterion IDs. Confirm that the command actually runs those tests and returns a nonzero exit code on failure. Check what happens when the test selection is empty.

Include both `AGENTS.md` and `.agents` in `protected_paths`. Add requirements, acceptance tests, reference data, CI configuration, and build scripts. If the decision registry lives outside `docs/adr`, specify its actual path. Policy version 2 uses trusted playbooks from `playbooks/` next to the policy file (default `.agents/playbooks/`).

### Migrating from version 1

1. Set `"version": 2`.
2. Add `"evidence_kind"` to every check (`general` is the neutral kind; use the specific kinds where playbooks require them).
3. Add a `playbook` to each task you will verify; workplan format stays version 1 with the optional `playbook` field.
4. Optionally add `measure` configurations and benches under the policy directory.
5. Review and approve the protected baseline change before running verification.

## Running checks

Run commands from the project root. Policy v2 requires `--base`, `--plan`, and `--task` for both profiles. For `full`, set `BASE_SHA` to the full SHA of the trusted commit selected by the reviewer; it must be an ancestor of the commit under test and equal to the plan's `base`. Use a new directory outside the repository for each run.

```sh
python3 .agents/tools/verify.py validate
python3 .agents/tools/verify.py run --profile fast --base "$BASE_SHA" \
  --plan plan.json --task T-01 --out ../checks-fast-01
python3 .agents/tools/verify.py run --profile full --base "$BASE_SHA" \
  --plan plan.json --task T-01 --out ../checks-full-01
```

`--evidence PATH` is repeatable and accepts run-evidence and measurement artifacts. Use it for the `bug-fix` failing-commit artifact and for fresh measurements of checks with `measure`.

`validate` checks the file structure, every playbook in the policy directory, and returns `2` for a draft and `0` for a valid `configured` policy. The owner retains authority to approve requirements. Measurement benches are validated by `measure`.

| Exit code from `run` | Result | What to inspect |
|---|---|---|
| 0 | `PASS` | Selected checks, evidence gates, and playbook rules passed; manual criteria remain for the reviewer |
| 1 | `FAIL` | Exit code, timeout, and log for the failed command |
| 2 | `BLOCKED` | `reason`, `findings`, or command output; includes scope, drift, playbook, measure, and integrity failures |

Run project tests directly while editing. A report tied to a SHA requires a clean working tree. Use a complete repository copy without `replace` refs, `skip-worktree`, `assume-unchanged`, or the environment variables `GIT_DIR`, `GIT_WORK_TREE`, `GIT_COMMON_DIR`, and `GIT_INDEX_FILE`. Leave other people's indexes untouched.

## Gates in policy version 2

Each `run` gate blocks acceptance with `BLOCKED` (exit code 2), a concise `reason`, and structured `findings` entries (`code`, `message`, `where`):

- **Scope.** `plan.base` must equal `--base`. Every path in `git diff --name-only --no-renames base..target` must fall under the selected task's `writes`; otherwise `SCOPE_VIOLATION` lists the offending paths. Renames expose both sides; the existing protected-change and clean-tree checks still run first.
- **Playbook evidence (`full`).** The selected task's playbook rules must be satisfied. Ancestor rules require a supplied run-evidence artifact from a commit in `[base, target)`, with matching policy/runner/playbook hashes and a code hash equal to that ancestor's tree; target rules use fresh records. Missing rules yield `PLAYBOOK_EVIDENCE_MISSING`.
- **Evidence integrity.** Supplied artifacts must contain `observation`, structural `defeater`, and all required hashes. Missing fields yield `MISSING_OBSERVATION` or `MISSING_DEFEATER`; malformed or inconsistent artifacts yield `EVIDENCE_INVALID`.
- **Drift.** Supplied evidence or measurements whose hashes do not match the current subject (or a valid ancestor chain for playbook rules) yield `STALE_EVIDENCE`. Unknown or unlinked requirement/check references yield `ORPHANED_EVIDENCE`. In `full`, every machine requirement needs fresh `PASS` evidence or `UNPROVED_REQUIREMENT` is raised.
- **Self-acceptance.** Any `acceptance` or `accepted` key in policy, plan, or supplied evidence yields `SELF_ACCEPTANCE_FORBIDDEN`. `run` never writes `accepted` and always reports `integration_authorized: false`.
- **Measure (`full`).** Every check with `measure` needs a fresh measurement artifact. Missing -> `MEASUREMENT_MISSING`; stale -> `STALE_EVIDENCE`; blocked measurement (clean failed or invalid mutant) -> `INVALID_MEASUREMENT`; valid but below threshold -> `LOW_KILL_RATE`; orphaned check -> `ORPHANED_EVIDENCE`.

`fast` runs the schema, scope, and drift checks that apply but deliberately remains partial: it does not require full-profile coverage or measurements, and it never grants acceptance.

## Evidence, measure, replay, and review

`--out` receives `report.json`, logs, and (when checks were collected) `evidence.json`. `evidence.json` contains one record per `(requirement, check)` with machine `observation`, structural `defeater`, and code/policy/runner/playbook hashes. `code_sha256` is SHA-256 over `git ls-tree -r -z --full-tree <commit>` entries (`path\0object-id\n`), excluding supplied evidence paths inside the repository; `runner_sha256` covers the runtime tool modules. The report includes commit and base SHAs, code/policy/runner hashes, playbook binding, checks, findings, durations, log hashes, and `evidence_sha256`.

Measure a configured check against planted defects:

```sh
python3 .agents/tools/verify.py measure --check unit --out ../measure-unit
```

`measurement.json` records clean and mutant outcomes (`KILLED`, `SURVIVED`, `INVALID`), counts, `kill_rate`, machine observation, structural defeater, and hashes of code, policy, runner, bench, and mutant files. Exit codes: 0 `PASS`, 1 `FAIL LOW_KILL_RATE`, 2 `BLOCKED` (`CLEAN_FAILED`, `INVALID_MUTANT`, input errors). Pass the artifact to `run --evidence`.

Replay recorded evidence against a clean checkout of the same commit:

```sh
python3 .agents/tools/verify.py replay --evidence ../checks-full-01/evidence.json --out ../replay-01
```

Replay checks subject hashes, rejects malformed evidence and acceptance keys, re-runs each recorded check, compares recorded status and exit code (not log bytes), and writes `report.json` with `expected`, `actual`, `match`, and log hashes. Exit 0 means all records match; 2 means stale, invalid, or `REPLAY_MISMATCH`. Replay never edits the original evidence.

A separate reviewer records acceptance with a decision file bound to a `PASS` report:

```sh
python3 .agents/tools/verify.py review --report ../checks-full-01/report.json \
  --decision ../review-decision.json --out ../review-01
```

`accepted` requires every manual requirement in the report to be decided `accepted`; rejected decisions are also recorded as valid artifacts. Invalid reports, bindings, or manual decisions exit 2 with `REPORT_NOT_PASS`, `REPORT_BINDING_MISMATCH`, `MANUAL_DECISION_MISSING`, `MANUAL_REQUIREMENT_NOT_ACCEPTED`, `REVIEW_INVALID`, or `SELF_ACCEPTANCE_FORBIDDEN`. `review.json` keeps `integration_authorized: false`.

## Reports

Inspect `profile`, entries marked `NOT_RUN`, `findings`, and `manual_requirements`. For example, a client build may pass in `fast` while API compatibility still needs testing in `full`. Merging requires independent acceptance.

A failed run may produce no report. Save the exit code and stderr. Discard reports that are corrupt, refer to a different SHA, or contradict the exit code. Evidence, replay reports, and reviewer decisions do not authenticate identity; keep them in protected storage.

## Verification in CI

1. Obtain the current protected baseline and the candidate commit. Verify their origins. Use `verify.py`, the policy, its playbooks, and its benches from the trusted baseline. Prevent candidate code from modifying either file set.
2. Run commands in a disposable environment without secrets, write tokens, or production access. Limit network access, processes, time, memory, and disk usage. Record tool, dependency, image, and input versions along with environment settings.
3. Supply paths through CI configuration. Keep the output directory under the reviewer's control.

```sh
python3 "$TRUSTED/.agents/tools/verify.py" \
  --root "$CANDIDATE" --policy "$TRUSTED/.agents/verification.json" \
  run --profile full --base "$BASE_SHA" --plan "$PLAN" --task "$TASK" \
  --evidence "$MEASUREMENT" --out "$EVIDENCE_DIR"
```

Store the report, evidence, and logs in protected storage. Keep secrets out of command arguments and output. For critical checks, ensure tests, reference data, and the runtime environment are independent of the candidate. Verify the SHA and manual criteria before merging. Repeat verification whenever the candidate changes. Check the final commit and end-to-end scenarios after merging.

### Changes to protected files

The script blocks a normal run if protected files differ from the baseline. An independent reviewer examines the changes, runs previous checks where applicable, and tests new checks against known good and bad inputs. Update the trusted baseline only after approval. Never substitute the candidate SHA for the baseline to bypass a refusal. If CI is unavailable, agree on a local alternative with the owner and record CI as `NOT_RUN`.

## Limitations

- Public JSON inputs must be regular UTF-8 files of at most 4 MiB each. A BOM is allowed. Path comparisons are case-sensitive and Git filenames use UTF-8. Use literal paths without `*`, `?`, `[`, `.git` components, or trailing periods or spaces. Check separately for collisions on case-insensitive file systems. Check IDs must be unique regardless of case and must avoid Windows device names.
- Evidence, reports, and reviewer decisions are structurally bound by SHA-256 hashes, not signed. A process with the same file access can create a decision file; reviewer identity is procedural. Hashes cannot establish authorship.
- `code_sha256` excludes supplied evidence paths inside the repository; committing new evidence for the same code changes the commit SHA even though the tree hash without that file is stable. Keep failing-commit evidence for playbook chains unchanged.
- The script checks Git state and the integrity of inputs and logs at specific times. It may miss ignored files, temporary changes reversed between checks, and changes made after the report was written.
- `measure` executes project checks against staged copies of tracked files in temporary directories, so checks that need ignored files, `.git`, or external services may behave differently; mutant replacement does not preserve executable bits. `measure`, `run`, and `replay` execute untrusted commands and inherit the process environment and permissions; CI provides isolation. On timeout, the script terminates the process group on POSIX and the direct child on Windows. Detached processes require external supervision.
- Measurements are bound to the full `code_sha256`; any code change makes them stale and requires rerunning `measure`. `INVALID` mutants block a measurement, and any non-zero exit (including timeout) counts as `KILLED`.
