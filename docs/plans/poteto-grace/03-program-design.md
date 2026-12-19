# Program Design: poteto-grace

## Files

Created:

- `.agents/tools/kit_common.py` — shared validation, JSON, hashing, Git, output-guard, and command-execution helpers. Removes `workplan -> verify` import direction; lets measure/replay/verify share `execute`.
- `.agents/tools/playbooks.py` — playbook schema loader/validator and required-evidence rule evaluation.
- `.agents/tools/evidence.py` — evidence/measurement/review-decision schemas, hash checks, drift classification, review validation, self-acceptance scan.
- `.agents/tools/measure.py` — bench loading, staged copies, mutant classification, measurement artifact.
- `.agents/tools/replay.py` — replay execution and consistency report.
- `.agents/playbooks/bug-fix.json`, `.agents/playbooks/feature.json`, `.agents/playbooks/refactoring.json` — three JSON playbooks.
- `.agents/rules/principles.md` — six short principles with triggers and enforcement type.
- `.agents/guides/playbooks.md` — routing, steps, evidence kinds, reviewer criteria, acceptance workflow.
- `docs/adr/0001-poteto-grace-discipline.md` — ADR for the v2 discipline decision (recorded after implementation checks, before final gate).
- `tests/test_playbooks.py`, `tests/test_measure.py`, `tests/test_replay.py`, `tests/test_review.py`, `tests/test_docs.py` — new behavior and documentation-contract tests.

Changed:

- `.agents/tools/verify.py` — policy v2 validation, extended `run`, `replay`/`measure`/`review` CLI, evidence writing, gates, findings.
- `.agents/tools/workplan.py` — uses `kit_common`; optional task `playbook`; scope and changed-path helpers.
- `.agents/verification.json` — v2 draft template.
- `.agents/examples/verification.example.json` — v2 example with `evidence_kind`.
- `.agents/examples/workplan.example.json` — tasks declare playbooks.
- `.agents/rules/README.md`, `.agents/rules/workflow.md`, `AGENTS.md` — playbook routing, evidence, acceptance wording.
- `.agents/guides/verification.md` — v2 policy, flags, evidence/drift/measure/replay/review, limitations.
- `README.md`, `README.ru.md`, `CHANGELOG.md` — user-facing description and commands.
- `INSTALL.md` — configuration notes for v2 template if needed.
- `tests/test_verify.py` — v2 fixture plus all existing safety tests and new gate tests.
- `tests/test_workplan.py` — optional `playbook` and scope helper tests.
- `tests/test_install.py` — tools set, required modules, manifest/checks; new tests linked in `install.DISTRIBUTION`.
- `install.py` — `DISTRIBUTION` gains new test files; required payload modules check includes new runtime modules.
- `SHA256SUMS.txt` — regenerated from the repo root per README.

## Types & signatures

### `kit_common.py`

```python
ID: re.Pattern[str]
SHA: re.Pattern[str]
HEX64: re.Pattern[str]
MAX_JSON: int
DEVICE: re.Pattern[str]
RUNTIME_MODULES: tuple[str, ...] = (
    'kit_common.py', 'workplan.py', 'playbooks.py', 'evidence.py',
    'measure.py', 'replay.py', 'verify.py',
)
GIT_ENV_OVERRIDES: tuple[str, ...] = (
    'GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR',
    'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE',
)

@dataclass(frozen=True)
class Finding:
    code: str
    message: str
    where: dict[str, object] = field(default_factory=dict)
    def as_dict(self) -> dict[str, object]: ...

def require(ok: bool, message: str) -> None: ...
def unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]: ...
def read_config(path: Path) -> bytes: ...
def load(path: Path) -> tuple[dict, str]: ...
def keys(obj: object, expected: str, label: str, optional: str = '') -> None: ...
def identifier(value: object) -> bool: ...
def nonempty(value: object) -> bool: ...
def relative(value: object) -> bool: ...
def literal_path(value: object) -> bool: ...
def strings(values: object, predicate: Callable[[object], bool], label: str,
            empty: bool = False) -> None: ...
def overlaps(a: str, b: str) -> bool: ...
def git(root: Path, *args: str) -> bytes: ...
def head(root: Path) -> str: ...
def clean(root: Path) -> bool: ...
def changed_paths(root: Path, base: str, target: str) -> list[str]: ...
def protected_changes(root: Path, base: str, target: str, paths: Sequence[str]) -> list[str]: ...
def utc() -> str: ...
def sha256_bytes(data: bytes) -> str: ...
def digest_stream(stream: BinaryIO) -> str: ...
def digest_file(path: Path) -> str: ...
def sha256_json(value: object) -> str: ...
def git_tree_digest(root: Path, commit: str, exclude: Sequence[str] = ()) -> str: ...
def runner_digest(tools_dir: Path, modules: Sequence[str] = RUNTIME_MODULES) -> str: ...
def validate_output(root: Path, output: Path) -> tuple[Path, Path]: ...
def validate_review_output(root: Path, output: Path) -> tuple[Path, Path]: ...
def prepare_output(root: Path, output: Path) -> os.stat_result: ...
def check_output_dir(output: Path, directory: os.stat_result) -> None: ...
def repo_relative(path: Path, root: Path) -> str | None: ...
def git_path_arg(path: str) -> str: ...
def text_path(value: str) -> Path: ...
def render_text(value: object, encoding: str | None = None) -> str: ...
def safe_print(*values: object, file: object | None = None, **kwargs: object) -> None: ...
def git_blob_raw(root: Path, commit: str, path: str) -> bytes | None: ...
def execute(root: Path, item: dict, output: Path,
            log_name: str | None = None) -> tuple[dict, os.stat_result | None]: ...
```

### `workplan.py`

```python
def validate(plan: dict) -> list[str]: ...
def task_by_id(plan: dict, task_id: str) -> dict: ...
def scope_violations(root: Path, base: str, target: str,
                     writes: Sequence[str]) -> list[str]: ...
def main() -> int: ...
```

### `playbooks.py`

```python
PLAYBOOK_VERSION: int = 1
EVIDENCE_KINDS: frozenset[str] = frozenset({
    'regression', 'acceptance', 'behavior_pin', 'equivalence', 'general',
})

@dataclass(frozen=True)
class EvidenceRule:
    id: str
    kind: str
    outcome: str          # 'PASS' | 'FAIL'
    subject: str          # 'target' | 'ancestor'
    same_check: str | None

@dataclass(frozen=True)
class Step:
    id: str
    action: str
    evidence: tuple[str, ...]

@dataclass(frozen=True)
class Playbook:
    id: str
    title: str
    applies_when: str
    steps: tuple[Step, ...]
    required_evidence: tuple[EvidenceRule, ...]
    review_criteria: tuple[str, ...]
    sha256: str

def validate_playbook(data: dict, expected_id: str | None = None) -> Playbook: ...
def load_playbook(directory: Path, playbook_id: str) -> Playbook: ...
def load_playbooks(directory: Path) -> dict[str, Playbook]: ...
def validate_playbook_dir(directory: Path) -> dict[str, Playbook]: ...
def check_required_evidence(playbook: Playbook, target_records: Sequence[dict],
                            ancestor_records: Sequence[dict]) -> list[Finding]: ...
```

### `evidence.py`

```python
EVIDENCE_VERSION: int = 1
MEASUREMENT_VERSION: int = 1
REVIEW_VERSION: int = 1
FORBIDDEN_KEYS: frozenset[str] = frozenset({'acceptance', 'accepted'})

def find_acceptance_keys(value: object, path: str = '$') -> Finding | None: ...
def structural_defeater(check_id: str, status: str, exit_code: int | None) -> dict[str, object]: ...
def build_record(requirement: str, check: dict, result: dict,
                 hashes: Mapping[str, object]) -> dict[str, object]: ...
def build_run_evidence(task: str, playbook: Playbook, base: str, sha: str,
                       hashes: Mapping[str, str], records: Sequence[dict],
                       measurements: Sequence[dict],
                       excluded_paths: Sequence[str] = ()) -> dict[str, object]: ...
def validate_run_evidence(data: dict) -> list[Finding]: ...
def validate_measurement(data: dict) -> list[Finding]: ...
def validate_evidence_blob(raw: bytes) -> str | None: ...
def hashes_equal(hashes: Mapping[str, object], current: Mapping[str, object],
                 keys: Sequence[str]) -> list[str]: ...
def drift_findings(artifact: dict, policy: dict, current_hashes: Mapping[str, str],
                   ancestor_predicate: Callable[[dict], bool] | None) -> list[Finding]: ...
def coverage_findings(policy: dict, fresh_records: Sequence[dict],
                      profile: str) -> list[Finding]: ...
def validate_measurements_for_policy(policy: dict, measurements: Sequence[dict],
                                     current_hashes: Mapping[str, str],
                                     benches: Mapping[str, object],
                                     profile: str) -> list[Finding]: ...
def measurement_drift_findings(artifact: dict, policy: dict,
                               current_hashes: Mapping[str, str],
                               benches: Mapping[str, object]) -> list[Finding]: ...
def validate_review_decision(report: dict, report_sha256: str, decision: dict) -> list[Finding]: ...
def build_review_record(report: dict, report_sha256: str, decision: dict) -> dict[str, object]: ...
```

### `measure.py`

```python
BENCH_VERSION: int = 1
MUTANT_STATUSES: frozenset[str] = frozenset({'KILLED', 'SURVIVED', 'INVALID'})

@dataclass(frozen=True)
class Mutant:
    id: str
    mutant_class: str
    file: Path
    sha256: str

@dataclass(frozen=True)
class Bench:
    target: str
    clean: Path | None
    clean_sha256: str | None
    mutants: tuple[Mutant, ...]
    sha256: str

def load_bench(policy_path: Path, measure_config: dict) -> Bench: ...
@contextmanager
def staged_copy(root: Path, output: Path | None = None, *,
                target: str | None = None, source: Path | None = None) -> Iterator[Path]: ...
def classify_mutant(result: dict) -> str: ...
def measure_check(root: Path, policy_path: Path, policy: dict, check_id: str,
                  output: Path, runner_sha256: str) -> dict[str, object]: ...
def run_measure(root: Path, policy_path: Path, check_id: str, output: Path) -> dict[str, object]: ...
```

### `replay.py`

```python
REPLAY_VERSION: int = 1

def replay_evidence(root: Path, policy_path: Path, evidence_path: Path,
                    output: Path, runner_sha256: str, *, policy: dict | None = None,
                    policy_hash: str | None = None, catalog: dict | None = None,
                    target: str | None = None) -> dict[str, object]: ...
def run_replay(root: Path, policy_path: Path, evidence_path: Path,
               output: Path) -> dict[str, object]: ...
```

### `verify.py`

```python
POLICY_VERSION: int = 2
REPORT_VERSION: int = 2

def validate(policy: dict) -> tuple[dict[str, dict], dict[str, dict]]: ...
def validate_v2(policy: dict) -> tuple[dict[str, dict], dict[str, dict]]: ...
def validate_check_measure(policy_path: Path, item: dict) -> None: ...
def run(root: Path, policy_path: Path, profile: str, base: str | None, output: Path,
        *, plan_path: Path | None = None, task_id: str | None = None,
        evidence_paths: Sequence[Path] = ()) -> dict[str, object]: ...
def run_measure(root: Path, policy_path: Path, check_id: str,
                output: Path) -> dict[str, object]: ...
def run_replay(root: Path, policy_path: Path, evidence_path: Path,
               output: Path) -> dict[str, object]: ...
def review(report_path: Path, decision_path: Path, output: Path,
           root: Path | None = None) -> dict[str, object]: ...  # runtime requires non-None root
def main() -> int: ...
```

Re-exported from `verify` for existing callers/tests: `load`, `head`, `clean`,
`digest_file`, `digest_stream`, `execute`, `git`, `overlaps`, `keys`,
`identifier`, `literal_path`, `strings`, `require`, `SHA`, `nonempty`.

### Policy v2 validation rules

- Top-level exact fields `version state requirements checks protected_paths`;
  `version == 2`. Version 1 raises `ValueError` containing
  `POLICY_VERSION_MIGRATION_REQUIRED`.
- Requirement fields unchanged.
- Check fields: `id argv cwd timeout_seconds tier requirements evidence_kind`
  plus optional `measure`. `evidence_kind` in `EVIDENCE_KINDS`. `measure`
  exact fields `bench min_kill_rate`; `bench` literal path, no `.git`/`..`,
  verified by `measure.load_bench`; `min_kill_rate` is `int`/`float` (not
  `bool`) with `0 < min_kill_rate <= 1`.
- Same ID/device/log-name/argv/cwd/timeout/tier/coverage/protected-path rules
  as v1. The Python API `verify.validate()` validates the policy structure only;
  the CLI `validate`, `run`, and `replay` also load and validate the playbook
  directory, and CLI `validate` validates configured measure benches.

### CLI arguments

- Global: `--root` (default repo root), `--policy` (default
  `root/.agents/verification.json`).
- `validate` — no additional arguments.
- `run --profile fast|full --base SHA --plan PATH --task ID --out PATH
  [--evidence PATH ...]` — repeatable `--evidence`.
- `replay --evidence PATH --out PATH`.
- `measure --check ID --out PATH`.
- `review --report PATH --decision PATH --out PATH`.

Exit codes: `run` 0 PASS / 1 FAIL / 2 BLOCKED; `measure` 0 PASS / 1 FAIL /
2 BLOCKED; `replay` 0 consistent / 2 stale, invalid, or mismatch; `review`
0 valid decision recorded / 2 invalid; `validate` 0 configured / 2 draft or
invalid; `workplan.py` 0 OK / 1 CONFLICT / 2 BLOCKED.

### Implementation notes

- Policy and bench JSON filesystem paths (`cwd`, `bench`, `clean`, mutant
  `file`) and staged Git target paths are decoded as UTF-8 through
  `kit_common.text_path`, so valid Unicode paths work under non-UTF-8
  operating-system locales. `render_text`/`safe_print` and the installer's
  stream-aware `display` escape characters the output stream cannot encode
  without changing command exit status.
- `evidence.find_acceptance_keys` walks containers with an explicit iterator
  stack instead of recursion or prebuilt child lists. Frames keep only a
  reference to the parent key or list index, and the formatted path is built
  only when a forbidden key is found, so deep or wide nesting cannot raise
  `RecursionError` or retain cumulative path strings; memory is linear in
  nesting depth.
- `playbooks._load_file` converts JSON `RecursionError` into
  `ValueError('JSON nesting is too deep')`, matching `kit_common.load`.
- Measurement provenance in `verify.run` requires `sha` to resolve to an
  existing target-or-ancestor commit whose full tree digest equals
  `hashes.code_sha256`. The ancestor evidence exemption in `full` applies only
  to artifacts containing a record matching an ancestor rule's kind and
  outcome.

## Call stack

**Run (full):**

```text
main
 -> verify.run
    -> load(policy_path) / validate_v2
    -> playbooks.load_playbooks(policy_path.parent / 'playbooks')
    -> workplan.validate(plan) / task_by_id(plan, task_id)
    -> playbooks.load_playbook(...)
    -> evidence.find_acceptance_keys(plan, evidence inputs)
    -> evidence.validate_run_evidence / validate_measurement for supplied inputs
    -> kit_common.clean / head / runner_digest / git_tree_digest / protected_changes
    -> workplan.scope_violations
    -> for each selected check: kit_common.execute -> evidence.build_record
    -> evidence.build_run_evidence
    -> playbooks.check_required_evidence (fresh target + valid ancestor records)
    -> evidence.drift_findings / coverage_findings / validate_measurements_for_policy
    -> write logs, report.json, evidence.json
```

**Run (fast):** same path; policy/plan/task/schema/scope/drift checks apply;
checks are fast-tier only; full coverage, playbook required-evidence rules, and
measure gates are deferred to `full`; `review` rejects non-`full` reports.

**Measure:**

```text
main -> verify.run_measure
 -> load/validate_v2, clean/head, runner_digest, measure.load_bench, output guards
 -> measure.measure_check
    -> bench/policy/runner snapshot, input recheck
    -> for clean and each mutant: measure.staged_copy -> kit_common.execute
    -> measure.classify_mutant, integrity/input rechecks
 -> write measurement.json + logs, return status
```

**Replay:**

```text
main -> verify.run_replay
 -> load/validate_v2, load_playbook, clean output guard
 -> replay.replay_evidence
    -> load evidence, find_acceptance_keys, validate_run_evidence
    -> kit_common.clean/head/runner_digest/git_tree_digest, validate base and excluded paths
    -> compare policy/runner/playbook hashes
    -> for each record: kit_common.execute -> compare recorded status + exit_code
    -> write replay report.json + logs
```

**Review:**

```text
main -> verify.review
 -> load report.json, sha256 of raw report bytes
 -> load decision file, evidence.validate_review_decision
 -> evidence.build_review_record -> write review.json
```

**Workplan:**

```text
workplan.main -> load -> workplan.validate
```

## Test plan

Existing `test_verify.py` safety tests are migrated to the v2 fixture and must
keep passing (hidden index changes, replaced baseline, alternate index,
changed policy/tool mid-run, output redirection, log integrity, cwd `.git`
alias, nonportable config, JSON limits, duplicate keys, protected changes,
timeouts, dirty/untracked, file modifications, symlink cwd). New tests:

**Policy and install**

- `test_policy_v1_rejected_with_migration_message` — validate/run on v1 fail
  with `POLICY_VERSION_MIGRATION_REQUIRED`.
- `test_policy_v2_requires_evidence_kind` — missing/unknown `evidence_kind`
  rejected.
- `test_policy_v2_measure_config_validation` — nonliteral bench path, out-of-range
  or boolean `min_kill_rate` rejected; valid config accepted.
- `test_example_policy_v2_validates` — shipped example policy passes structural
  validation and `workplan.example.json` validates.
- `test_validate_checks_playbook_directory` — missing or invalid playbook JSON
  fails validation.
- `test_install_copies_runtime_modules_playbooks_principles` — installed tree
  includes new tools, playbooks, guide, principles; manifest verifies; draft
  validate returns 2.
- `test_documented_cli_commands_do_not_write_bytecode` — running `adr.py`,
  `verify.py`, and `workplan.py` without `-B` in an installed project leaves
  no `__pycache__` or `.pyc` files.
- `test_unicode_policy_cwd_in_ascii_locale` and
  `test_unicode_bench_path_in_ascii_locale` — UTF-8 `cwd` and bench paths work
  under a C locale; `test_ascii_stdout_success_keeps_exit_codes` and
  `test_ascii_stdout_does_not_change_exit_status` — restrictive console
  encoding does not turn successful install/run into `BLOCKED`; deep playbook
  JSON raises `ValueError`.

**Scope and workplan**

- `test_scope_allows_paths_inside_selected_task_writes` — diff contained in
  `writes` proceeds to PASS.
- `test_scope_violation_blocks` — changed path outside writes yields BLOCKED,
  `SCOPE_VIOLATION`, path listed.
- `test_scope_plan_base_must_match_cli_base` — mismatch blocked before checks.
- `test_scope_checks_rename_both_sides_and_delete` — rename outside writes and
  deletion outside writes are violations.
- `test_selected_task_requires_known_playbook` — task without playbook or with
  unknown id blocked; unrelated tasks without playbook are allowed by
  standalone workplan validation.
- `test_v2_run_requires_plan_task_base_for_both_profiles` — missing flags
  rejected.
- `test_workplan_playbook_identifier_validation` — non-identifier rejected.

**Evidence, drift, playbook rules**

- `test_full_run_writes_evidence_with_required_fields` — `evidence.json` has
  one record per machine (requirement, check) with nonempty machine
  `observation`, structural `defeater`, and all five hashes; report status
  PASS; `integration_authorized` is false.
- `test_missing_observation_blocks` — supplied evidence without `observation`
  yields BLOCKED with `MISSING_OBSERVATION`.
- `test_missing_defeater_blocks` — without `defeater` yields BLOCKED with
  `MISSING_DEFEATER`; free-text defeater rejected as invalid structure.
- `test_stale_evidence_blocks` — supplied evidence with old code/policy/runner/
  playbook hash yields `STALE_EVIDENCE`.
- `test_unproved_machine_requirement_blocks` — machine requirement without a
  fresh PASS record (e.g., blocked check) yields `UNPROVED_REQUIREMENT` and
  non-zero exit.
- `test_orphan_evidence_blocks` — record for unknown requirement/check or a
  check not linked to the requirement yields `ORPHANED_EVIDENCE`.
- `test_self_acceptance_keys_forbidden` — `acceptance`/`accepted` in plan or
  supplied evidence yields `SELF_ACCEPTANCE_FORBIDDEN`; report never contains
  an accepted decision.
- `test_bug_fix_requires_failing_ancestor_evidence` — bug-fix task without
  ancestor evidence yields `PLAYBOOK_EVIDENCE_MISSING`; valid failing artifact
  from an intermediate commit plus PASS regression on target yields PASS.
- `test_bug_fix_rejects_invalid_ancestor_chain` — failing sha outside
  `base..target`, mismatched policy/runner/playbook hash, wrong tree hash, or
  different check id does not satisfy the rule; stray ancestor artifacts
  without required ancestor evidence are stale, and a valid-schema check-ID
  mismatch cannot satisfy `same_check`.
- `test_measurement_sha_provenance_validated` — nonexistent, descendant, and
  existing older-ancestor measurement SHAs with a mismatched full tree digest
  are rejected with `EVIDENCE_INVALID`.
- `test_find_acceptance_keys_handles_deep_and_wide` — deep and wide structures
  are scanned iteratively without recursion or retained per-child path lists;
  reconstructed dict/list paths are checked, and a no-finding deep chain with
  long keys stays within a bounded `tracemalloc` peak.
- `test_feature_requires_acceptance_pass` — feature plan without PASS
  `acceptance` check blocked; with it passes.
- `test_refactoring_requires_behavior_pin_and_equivalence` — missing either
  kind blocked; both PASS passes.
- `test_playbook_schema_validation` — duplicate ids, dangling step evidence
  references, unknown kind, bad same_check link rejected.
- `test_fast_is_partial_and_skips_full_and_measure_gates` — fast reports
  NOT_RUN full checks, writes fast evidence, returns PASS for fast checks.

**Measure**

- `test_measure_all_mutants_killed_pass` — measurement PASS, counts
  `{killed: N, survived: 0, invalid: 0}`, kill_rate 1.0, required
  observation/defeater/hashes present; exit 0.
- `test_measure_survived_mutant_fails` — weak check leaves mutant SURVIVED;
  measurement FAIL `LOW_KILL_RATE`, exit 1.
- `test_measure_clean_failure_blocks` — clean variant failing gives BLOCKED
  `CLEAN_FAILED`, exit 2.
- `test_measure_invalid_mutant_blocks` — blocked check setup/start gives INVALID
  mutant and BLOCKED measurement.
- `test_measure_rejects_dirty_tree_and_output_inside_repo` — safety guards.
- `test_measure_bench_confined_to_policy_directory` — traversal/symlink/missing
  mutant files rejected.
- `test_full_measure_gate` — full run with a measure-enabled check: missing
  measurement -> `MEASUREMENT_MISSING`; stale -> `STALE_EVIDENCE`; low rate ->
  `LOW_KILL_RATE`; valid PASS measurement -> PASS and evidence records
  measurement reference/hash.

**Replay**

- `test_replay_matches_fresh_evidence` — replay of fresh evidence with same
  tree hashes returns 0 with all records `match: true`.
- `test_replay_detects_outcome_change` — changed recorded status or external
  effect changing actual outcome yields `REPLAY_MISMATCH`, exit 2.
- `test_replay_rejects_stale_subject_and_malformed_evidence` — wrong sha/
  policy/runner/playbook hash, missing observation/defeater, acceptance keys
  all blocked.
- `test_replay_ignores_log_bytes_but_preserves_original` — different log
  content with same status/exit still matches; original evidence and existing
  output untouched; logs hashed in replay report.

**Review / acceptance**

- `test_review_accepts_pass_report_with_manual_decisions` — report PASS plus
  accepted decision covering manual requirements writes `review.json`, exit 0.
- `test_review_rejects_non_pass_and_missing_manual_decisions` — FAIL/BLOCKED
  report, missing/rejected manual decision with `accepted` rejected.
- `test_review_binds_report_hash_sha_base` — modified report or mismatched
  report hash/sha/base/policy/runner rejected.
- `test_review_rejected_decision_is_valid_artifact` — rejected decision
  validates and records decision `rejected`.
- `test_review_never_authorizes_integration` — `review.json` and `report.json`
  keep `integration_authorized: false`; acceptance is a separate artifact.

## Least confident decisions

1. **Rejecting policy v1 outright** (owner chose the new-version option) forces
   immediate migration of every existing project; we should make the migration
   message and guide very explicit.
2. **Bug-fix ancestor chain is strict**: failing artifact must share policy,
   runner, and playbook hashes with the final run and lie in `[base, target)`.
   If a project edits the policy or tools between the failing test commit and
   the fix, the chain is rejected as stale. That follows the discipline but may
   surprise users; the alternative is replaying/rewriting hashes, which weakens
   freshness.
3. **`code_sha256` using Git tree object IDs and excluding supplied evidence
   paths** is a new hash contract; tracked evidence files added in the same
   commit as code are handled only when passed via `--evidence`. Policy and
   runner files inside `.agents` are also part of the code tree hash, so
   changing them changes both hashes (still STALE, just redundant).
4. **Fast profile still requires plan/task/base and enforces scope/schema/
   drift checks** while full coverage, playbook required-evidence rules, and
   measure are deferred to `full`; `review` rejects non-`full` reports. This
   keeps discipline mandatory but makes quick ad-hoc `fast` runs impossible
   without a workplan.
5. **Measure classification**: any nonzero exit (including timeout or a mutant
   that crashes on import) counts as KILLED, and any INVALID mutant blocks the
   whole measurement. A measurement records a generation commit and its full
   tree digest; validation requires `sha` to resolve to the target or an
   ancestor whose full tree digest matches that code digest and compares the
   code tree digest (excluding tracked supplied evidence/measurement artifact
   paths from the current `code_sha256`), policy, runner, bench, clean, and
   mutant hashes with the current subject, so any change to those inputs makes
   it stale and requires rerunning `measure`.
6. **Reviewer identity is procedural**: the separate `review` command and
   artifact structurally prevent `run` from accepting work, but a process with
   the same file access can still author a decision file. This is documented
   as a limitation, not a security boundary.
