# Project verification

`verify.py` runs commands from [verification.json](../verification.json), records evidence for a specific commit, and gates acceptance on scope, fresh evidence, playbook rules, and optional measurements. You need Python 3.10 or later and Git. Install project dependencies separately. Playbooks, evidence, measure, replay, and review are described in [playbooks and evidence](playbooks.md); the optional requirement/context/log extension is described in the [GRACE guide](grace.md); the cross-cutting rules are in [engineering principles](../rules/principles.md).

## Configuration

Start with the [example](../examples/verification.example.json). Copy it to `.agents/verification.json` before validating, because playbooks and measure benches are resolved relative to the policy file's directory. See the [examples README](../examples/README.md) for the shipped configuration, bench, and plan examples. Supply your own requirements, paths, and commands. Policy format version **2** is required; version 1 is rejected with `POLICY_VERSION_MIGRATION_REQUIRED`.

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

An optional `.agents/grace/` directory beside the trusted policy adds requirement graph, module context, structured log, semantic-contract, and scenario gates without changing base policy v2 when absent. Trusted GRACE JSON files are folded into the effective `runner_sha256`; candidate headers, prototypes, and generated context are part of `code_sha256`. See the [GRACE guide](grace.md) for schemas, profiles, and `grace.py` commands.

### Migrating from version 1

1. Set `"version": 2`.
2. Add `"evidence_kind"` to every check (`general` is the neutral kind; use the specific kinds where playbooks require them).
3. Add a `playbook` to each task you will verify; workplan format stays version 1 with the optional `playbook` field.
4. Optionally add `measure` configurations and benches under the policy directory.
5. Review and approve the protected baseline change before running verification.

## Running checks

Run commands from the project root. `run`, `measure`, and `replay` require the project to be a Git repository with at least one commit; `validate` and `adr.py` also work without Git, and `workplan.py` validates plan files without looking up `base`. Policy v2 requires `--base`, `--plan`, and `--task` for both profiles. For `full`, set `BASE_SHA` to the full SHA of the trusted commit selected by the reviewer; it must be an ancestor of the commit under test and equal to the plan's `base`. Use a new directory outside the repository for each run.

```sh
python3 .agents/tools/verify.py validate
python3 .agents/tools/verify.py run --profile fast --base "$BASE_SHA" \
  --plan plan.json --task T-01 --out ../checks-fast-01
python3 .agents/tools/verify.py run --profile full --base "$BASE_SHA" \
  --plan plan.json --task T-01 --out ../checks-full-01
```

`--evidence PATH` is repeatable and accepts run-evidence and measurement artifacts. Use it for the `bug-fix` failing-commit artifact and for fresh measurements of checks with `measure`. Evidence, policy, plan, and decision inputs must be regular UTF-8 JSON files, at most 4 MiB each, and the input file itself must not be a symbolic link.

`validate` checks the file structure, every playbook in the policy directory, every configured measure bench, and optional GRACE model links, and returns `2` for a draft and `0` for a valid `configured` policy. The owner retains authority to approve requirements.

| Exit code from `run` | Result | What to inspect |
|---|---|---|
| 0 | `PASS` | Selected checks, evidence gates, and playbook rules passed; manual criteria remain for the reviewer |
| 1 | `FAIL` | Exit code, timeout, and log for the failed command |
| 2 | `BLOCKED` | `reason`, `findings`, or command output; includes scope, drift, playbook, measure, and integrity failures |

Run project tests directly while editing. A report tied to a SHA requires a clean working tree. Use a complete repository copy without `replace` refs, `skip-worktree`, `assume-unchanged`, or the environment variables `GIT_DIR`, `GIT_WORK_TREE`, `GIT_COMMON_DIR`, `GIT_INDEX_FILE`, `GIT_OBJECT_DIRECTORY`, `GIT_ALTERNATE_OBJECT_DIRECTORIES`, and `GIT_NAMESPACE`; `run`, `measure`, `replay`, `review`, and `adr.py check --base` reject these overrides. Leave other people's indexes untouched.

## Gates in policy version 2

Gate findings are reported as structured `findings` entries (`code`, `message`, `where`). Gate-only failures yield `BLOCKED` (exit code 2) with a concise `reason`; early run blocks such as `POLICY_DRAFT`, `DIRTY_WORKTREE`, `PROTECTED_CHANGE_REQUIRES_POLICY_REVIEW`, `WORKTREE_CHANGED`, `VERIFICATION_INPUT_CHANGED`, `EVIDENCE_INTEGRITY_FAILURE`, and `CHECK_BLOCKED` may report status and `reason` without `findings` entries. If an executed check itself fails, the report keeps status `FAIL` (exit code 1) while findings are still recorded and `reason` carries the first gate finding code when present. Gates:

- **Scope.** `plan.base` must equal `--base`. Every path in `git diff --name-only --no-renames base..target` must fall under the selected task's `writes`; otherwise `SCOPE_VIOLATION` lists the offending paths. Renames expose both sides; the existing protected-change and clean-tree checks still run first.
- **Playbook evidence (`full`).** The selected task's playbook rules must be satisfied. Ancestor rules require a supplied run-evidence artifact from a commit in `[base, target)` (descendant-or-equal of `base`, strict ancestor of target), with matching policy/runner/playbook hashes and a code hash equal to that ancestor's tree computed with the artifact's `excluded_paths` (each excluded path must be a tracked schema-valid evidence/measurement artifact at that commit); target rules use fresh records. The ancestor exemption applies only in `full`, only when the selected playbook has ancestor-subject rules, and only to artifacts containing evidence matching such a rule; otherwise older-commit artifacts are `STALE_EVIDENCE`. Missing rules yield `PLAYBOOK_EVIDENCE_MISSING`.
- **Evidence integrity and binding.** Supplied artifacts must contain machine `observation`, structural `defeater`, and all required hashes. `observation.status` and `observation.exit_code` must equal the record's values, status must agree with exit code (`PASS` -> 0, `FAIL` -> non-zero, `BLOCKED` -> null), `observation.argv`, `cwd`, and `log` must match the policy check, and record hashes must match the artifact subject. Missing fields yield `MISSING_OBSERVATION` or `MISSING_DEFEATER`; malformed, contradictory, duplicate, or unbound records yield `EVIDENCE_INVALID`.
- **Drift.** Supplied evidence or measurements whose hashes do not match the current subject (or a valid ancestor chain for playbook rules) yield `STALE_EVIDENCE`. Unknown or unlinked requirement/check references and measurements for checks without a measure configuration yield `ORPHANED_EVIDENCE`. In `full`, every machine requirement needs fresh `PASS` evidence or `UNPROVED_REQUIREMENT` is raised.
- **Self-acceptance.** Any `acceptance` or `accepted` key in policy, plan, or supplied evidence yields `SELF_ACCEPTANCE_FORBIDDEN`. Policy and plan violations are written as a blocked `report.json` when `--out` is provided. `run` never writes `accepted` and always reports `integration_authorized: false`.
- **Measure (`full`).** Every check with `measure` needs a fresh measurement artifact. Missing -> `MEASUREMENT_MISSING`; stale (including changed code, policy, runner, bench, clean fixture, or mutants) -> `STALE_EVIDENCE`; blocked measurement (clean failed, invalid mutant, integrity or input changes) -> `INVALID_MEASUREMENT`; valid but below threshold -> `LOW_KILL_RATE`; orphaned check -> `ORPHANED_EVIDENCE`. Measurement `status`, `exit_code`, counts, and `kill_rate` must be internally consistent.
- **GRACE extension (optional).** When `.agents/grace/` exists beside the trusted policy, static gates check config/registry/header/prototype/context/profile coverage and scenario-bound checks validate JSONL logs and semantic contracts after execution. Findings use `GRACE_*` codes and are listed in the [GRACE guide](grace.md); trusted model changes stale evidence through `runner_sha256`.

`fast` runs the schema, scope, and drift checks that apply but deliberately remains partial: it does not require full-profile coverage, playbook evidence rules, or measurements, and it never grants acceptance.

Trusted inputs are rechecked while `run` executes: policy, runner modules, the selected playbook file, and configured bench/clean/mutant files must stay unchanged, and any change yields `BLOCKED` with `VERIFICATION_INPUT_CHANGED`.

## Evidence, measure, replay, and review

`--out` receives `report.json`, logs, and (when checks were collected) `evidence.json`; when GRACE is configured and the run reaches artifact publication it also receives `grace-trace.json` linking requirements, modules, checks, scenarios, contracts, evidence/log hashes, and report/evidence digests. Early self-acceptance or invalid-GRACE-config blocks may omit the trace; invalid config falls back to the base runner hash because the trusted model cannot be loaded. `evidence.json` contains one record per `(requirement, check)` with machine `observation`, structural `defeater`, and code/policy/runner/playbook hashes, plus `excluded_paths` used to compute `code_sha256`. `code_sha256` is SHA-256 over `git ls-tree -r -z --full-tree <commit>` entries (`path\0mode\0type\0object-id\n`), excluding literal tracked supplied evidence/measurement artifact paths inside the repository recorded in `excluded_paths`; `replay` applies the same exclusions after validating those paths against the subject tree. `runner_sha256` covers the runtime tool modules and, when configured, the trusted GRACE model files. The report includes commit and base SHAs (40- or 64-character Git object IDs), code/policy/runner hashes, `excluded_paths`, playbook binding, checks, findings, durations, log hashes, and `evidence_sha256`. Evidence, measurement, and report schemas are coupled to policy version 2; artifacts produced by earlier unreleased revisions must be regenerated after schema additions such as `excluded_paths` and `clean_sha256`.

### Measure bench format

A bench is a JSON file resolved relative to the policy directory (for example `.agents/bench/unit.json`) and confined to that directory:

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

- `version` is `1`; `target` is a literal repository path replaced in the staged copy.
- `clean` is optional; when present it replaces `target` for the clean run.
- `mutants` is required, nonempty (at most 1024), and is a list of objects with case-insensitively unique identifier `id`, identifier `class`, and literal `file`. Mutant IDs `acceptance` and `accepted` (case-insensitive) are reserved and rejected because they become measurement hash keys subject to the self-acceptance key scan.
- `clean` and mutant files are literal paths relative to the bench file, must be regular files without symbolic links, and must resolve inside the policy directory. A schema example is shipped at [`.agents/examples/measure-bench/unit.json`](../examples/measure-bench/unit.json); the fictional check command it targets is in [`verification.example.json`](../examples/verification.example.json) and needs project-specific adaptation.

Measure a configured check against planted defects:

```sh
python3 .agents/tools/verify.py measure --check unit --out ../measure-unit
```

`measurement.json` records the clean result (`PASS`, `FAIL`, `BLOCKED`) and mutant outcomes (`KILLED`, `SURVIVED`, `INVALID`), counts, `kill_rate`, machine observation, structural defeater, and hashes of code, policy, runner, bench, clean fixture, and mutant files. Status and exit codes must agree: clean `PASS` exits 0, clean `FAIL` exits non-zero, `KILLED` requires a non-zero failure, `SURVIVED` exits 0, and `INVALID` means the check could not start/complete with a reason. Measure rechecks HEAD, worktree cleanliness, policy, runner, bench, clean, and mutant hashes around staged runs; blocked outcomes include `WORKTREE_CHANGED`, `VERIFICATION_INPUT_CHANGED`, `EVIDENCE_INTEGRITY_FAILURE`, `CLEAN_FAILED`, and `INVALID_MUTANT`. The artifact records the full Git tree digest of its generation commit in `hashes.code_sha256`; every supplied measurement artifact is validated in both profiles and rejected with `EVIDENCE_INVALID` if `sha` does not resolve to an existing commit that is the target or an ancestor of it with that full tree digest. Freshness compares the code tree digest, policy, runner, bench, clean fixture, and mutant hashes with the current subject (excluding tracked supplied evidence/measurement artifact paths from the current `code_sha256`), so committing a supplied tracked measurement artifact alone does not stale it when its path is excluded, while any other code change does. `full` additionally requires a fresh `PASS` measurement artifact for every measure-configured check. Exit codes: 0 `PASS`, 1 `FAIL LOW_KILL_RATE`, 2 `BLOCKED` (including invalid input). Pass the artifact to `run --evidence`; measurement artifacts must be passed with `--evidence` at the commit where they are valid or stored externally and passed outside the repository.

Replay recorded evidence against a clean checkout of the same commit:

```sh
python3 .agents/tools/verify.py replay --evidence ../checks-full-01/evidence.json --out ../replay-01
```

Replay checks subject hashes (applying the evidence artifact's validated `excluded_paths`), validates that the artifact `base` is an existing commit and an ancestor of the target (`EVIDENCE_INVALID` otherwise), rejects non-object or malformed evidence and acceptance keys, re-runs each recorded check, compares recorded status and exit code (not log bytes), rechecks policy/runner/playbook and effective GRACE integrity, revalidates static GRACE gates and scenario logs/contracts when configured, and writes `report.json` with `expected`, `actual`, `match`, and log hashes. Exit 0 means all records match; 2 means stale, invalid, or `REPLAY_MISMATCH`. Replay never edits the original evidence.

A separate reviewer records acceptance with a decision file bound to a `full`-profile `PASS` report. Review validates the complete report schema: version 2, profile `full`, no findings or protected changes, nonempty checks all `PASS` with integer exit code 0, full check fields with valid `cwd`, unique `requirements`, unique case-insensitive IDs without device names, `<id>.log` name, valid 64-hex log hash format, per-check `reason: null`, valid evidence hash, `integration_authorized: false`, and report `reason: null`; malformed or incomplete reports are rejected as `REVIEW_INVALID`, while `fast`/non-`PASS` reports are rejected as `REPORT_NOT_PASS`. Review output must be a new directory outside the repository root. `--root` must be an existing Git repository root: it is required for the Python API, defaults in the CLI to the repository containing `verify.py` (not necessarily the candidate repository), and must be passed explicitly as `--root "$CANDIDATE"` when a trusted KIT checkout reviews another repository.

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

- Public JSON inputs must be regular UTF-8 files at most 4 MiB each; the input file itself must not be a symbolic link (symlinked parent directories are resolved consistently). A BOM is allowed. Invalid values such as lists where strings are required are rejected as `BLOCKED` (exit code 2), not tracebacks. Path comparisons are case-sensitive and Git filenames use UTF-8. Use literal paths without `*`, `?`, `[`, `.git` components, or trailing periods or spaces. Check separately for collisions on case-insensitive file systems. Check IDs must be unique regardless of case and must avoid Windows device names.
- `run`, `measure`, and `replay` require a Git repository with at least one commit. GitHub-style submodule gitlinks are skipped when `measure` stages tracked files; checks that depend on submodule contents are unsupported. `measure` resolves temporary directories, so a symlinked `TMPDIR` works.
- Evidence, reports, and reviewer decisions are structurally bound by SHA-256 hashes, not signed. A process with the same file access can create a decision file; reviewer identity is procedural. Hashes cannot establish authorship.
- `code_sha256` excludes literal tracked supplied evidence/measurement artifact paths inside the repository recorded in `excluded_paths`; replay and ancestor validation check that those paths are evidence artifacts at the subject commit. Committing new evidence for the same code changes the commit SHA even though the tree hash without that file is stable. Keep failing-commit evidence for playbook chains unchanged. The input file itself is not accepted as a symbolic link.
- The script checks Git state and the integrity of inputs and logs at specific times. It may miss ignored files, temporary changes reversed between checks, and changes made after the report was written.
- `measure` executes project checks against staged copies of tracked files in temporary directories, so checks that need ignored files, `.git`, or external services may behave differently; clean and mutant replacements preserve the target file's mode when the target exists and copy the fixture mode otherwise. `measure`, `run`, and `replay` execute untrusted commands and inherit the process environment and permissions; CI provides isolation. On timeout, the script terminates the process group on POSIX and the direct child on Windows. Detached processes require external supervision.
- Measurements record the full Git tree digest of their generation commit; validation requires the recorded `sha` to resolve to the target or an ancestor whose full tree digest matches that hash (`EVIDENCE_INVALID` otherwise) and checks the code tree digest, policy, runner, bench, clean fixture, and mutant hashes against the current subject (excluding tracked supplied evidence/measurement artifact paths from the current `code_sha256`). Any change to those inputs makes a measurement stale and requires rerunning `measure`, while committing a tracked measurement artifact alone does not stale it when its own path is excluded from `code_sha256`. `INVALID` mutants block a measurement, and any non-zero exit (including timeout) counts as `KILLED`.
- Policy and bench JSON filesystem paths (`cwd`, `bench`, `clean`, mutant `file`) and Git paths use UTF-8 even under non-UTF-8 operating-system locales. KIT CLI text output escapes characters that the output stream encoding cannot represent, so console encoding does not change a successful command result or exit status.
