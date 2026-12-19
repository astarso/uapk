# Program Design: grace7-flex

## Files

Created:

- `.agents/tools/grace_logs.py` — log schema dataclasses/validation, JSONL envelope/classifier parser, dotted-path matcher, semantic assertion evaluation, log summary.
- `.agents/tools/grace_context.py` — XML-like `<grace-module>` header parser, module directory grouping, deterministic context rendering, managed-block update/check for per-directory `AGENTS.md`.
- `.agents/tools/grace_model.py` — trusted config/model loading, profile-aware graph/link linting, module scanning, prototypes/context checks, effective runner digest, scenario log/contract validation, trace building.
- `.agents/tools/grace.py` — CLI `check`, `context`, `graph`, `trace`, and `logs` commands and API wrappers.
- `.agents/guides/grace.md` — user guide for the full GRACE workflow, profiles, headers, contexts, logs, contracts, scenarios, CLI, and limits.
- `.agents/examples/grace/{README.md,config.json,requirements.json,contracts.json,log-schema.json,scenarios.json}` — structural examples.
- `docs/adr/0002-grace7-flex.md` — ADR for the optional layered GRACE model and trust binding.
- `tests/test_grace.py` — new model/profile/context/log/CLI/runtime/replay/violation tests.

Changed:

- `.agents/tools/kit_common.py` — add `tracked_paths` and `validate_repo_root`; add the four new runtime modules to `RUNTIME_MODULES`.
- `.agents/tools/verify.py` — optional trusted GRACE model load, static gates, scenario log/contract validation after checks, effective runner digest, `grace-trace.json` output, validate CLI structural check, blocked report for invalid GRACE config.
- `.agents/tools/replay.py` — use effective runner digest; reload trusted GRACE model; require all scenario-bound check records; re-check static GRACE gates and scenario log/contracts during replay.
- `.agents/tools/measure.py` — use effective runner digest for snapshot and input rechecks.
- `.agents/tools/evidence.py` — add `validate_report_structure` for trace/CLI report validation and strengthened check/PASS consistency checks.
- `.agents/guides/verification.md`, `.agents/guides/playbooks.md` — document optional GRACE gates, effective runner hash, trace/replay behavior, and point to the GRACE guide.
- `.agents/rules/README.md`, `.agents/examples/README.md` — route tasks that use GRACE models to the new guide and example.
- `docs/plans/grace7-flex/01-product.md` — product problem, success metric, announcement, and scope (created before Gate 2).
- `README.md`, `README.ru.md`, `CHANGELOG.md`, `INSTALL.md` — user-facing feature summary, parity-preserving Russian/English text, distribution notes.
- `install.py` — add `tests/test_grace.py` to distribution; require new runtime modules in payload validation.
- `tests/test_install.py`, `tests/test_docs.py` — updated installed assets/count/bytecode/example/docs/ADR checks.
- `SHA256SUMS.txt` — regenerated after all distribution files change.
- `docs/plans/grace7-flex/{00-status.md,02-architecture.md,03-program-design.md,04-slices.md}` — plan records; acceptance/handoff updated after independent review.

## Types & signatures

### `kit_common.py` additions

```python
RUNTIME_MODULES: tuple[str, ...] = (
    'kit_common.py', 'workplan.py', 'playbooks.py', 'evidence.py',
    'measure.py', 'replay.py', 'grace_logs.py', 'grace_context.py',
    'grace_model.py', 'grace.py', 'verify.py',
)
GIT_ENV_OVERRIDES: tuple[str, ...] = (...)  # existing seven variables

def tracked_paths(root: Path) -> list[str]: ...
def validate_repo_root(root: Path) -> Path: ...
```

### `grace_logs.py`

```python
LOG_VERSION: int = 1
MAX_LOG_BYTES: int = 16 * 1024 * 1024
MAX_LOG_LINES: int = 100000
LEVELS: tuple[str, ...] = ('debug', 'info', 'warn', 'error')
ASSERTION_KINDS: frozenset[str] = frozenset({'exists', 'absent', 'count', 'sequence'})
MAX_ASSERTIONS: int = 1000
MAX_EVENTS: int = 2048
PATH = re.compile(r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\Z')

@dataclass(frozen=True)
class EventSpec:
    classifiers: Mapping[str, str]
    required_data: tuple[str, ...]

@dataclass(frozen=True)
class LogSchema:
    version: int
    levels: tuple[str, ...]
    events: Mapping[str, EventSpec]

def validate_log_schema(data: object) -> LogSchema: ...
def validate_assertion(data: object, label: str) -> dict[str, object]: ...
def parse_log_bytes(raw: bytes, schema: LogSchema,
                    label: str = 'log') -> tuple[list[dict], list[Finding]]: ...
def parse_log_file(path: Path, schema: LogSchema,
                   label: str | None = None) -> tuple[list[dict], list[Finding]]: ...
def evaluate_assertions(requirement: str, contract_id: str,
                        assertions: Sequence[dict], events: Sequence[dict],
                        check_id: str) -> list[Finding]: ...
def summarize_logs(events: Sequence[dict]) -> dict[str, object]: ...
```

Log schema shape: `{version: 1, levels: [...], events: {<event>:
{classifiers: {<key>: <value>, ...}, required_data: [<dotted-path>, ...]}}}`.
Every envelope has exact allowed fields `version, timestamp, level, event,
classifiers, data` plus optional `trace, signals`. `classifiers` must equal the
event's declared map; `required_data` paths must exist in `data`. Assertion
shapes: `{assert: exists|absent, event, match?}`,
`{assert: count, event, min, max, match?}`, and
`{assert: sequence, steps: [{event, match?}, ...]}`. Match values are JSON
scalars keyed by dotted paths into the whole envelope (for example
`data.total`, `classifiers.domain`, `data.items.0.sku`).

### `grace_context.py`

```python
HEADER_BYTES: int = 16 * 1024
CONTEXT_BEGIN: str = '<!-- GRACE-CONTEXT:BEGIN -->'
CONTEXT_END: str = '<!-- GRACE-CONTEXT:END -->'
MAX_CONTEXT_BYTES: int = 4 * 1024 * 1024

@dataclass(frozen=True)
class Module:
    id: str
    path: str
    purpose: str
    keywords: tuple[str, ...]
    requirements: tuple[str, ...]
    traps: tuple[str, ...]

def parse_module_header(path: Path, relative_path: str) -> Module | None: ...
def group_module_directories(modules: Mapping[str, Module]) -> dict[str, list[Module]]: ...
def render_context_block(directory: str, modules: Sequence[Module],
                         graph: Mapping[str, object]) -> str: ...
def merge_context(existing: str | None, block: str) -> str: ...
def validate_context(root: Path, filename: str, rigor: str,
                     modules: Mapping[str, Module],
                     graph: Mapping[str, object]) -> list[Finding]: ...
def write_context(root: Path, filename: str, modules: Mapping[str, Module],
                  graph: Mapping[str, object]) -> list[str]: ...
```

Header format: a single `<grace-module id="..." purpose="...">` block in
the first 16 KiB, with child tags `<keyword>`, `<requirement ref="..."/>`,
and optional `<trap>`. The parser finds the tag segment inside arbitrary
source comment prefixes by taking the substring from the first `<` to the
last `>` on each line, concatenates it, and parses with strict
`xml.etree.ElementTree`. No per-function/class tags are recognized.
`merge_context` preserves bytes outside a single managed block and appends a
block after a newline if none exists; malformed/duplicate markers raise.

### `grace_model.py`

```python
GRACE_CONFIG_VERSION: int = 1
RIGOR_PROFILES: tuple[str, ...] = ('light', 'standard', 'strict')

@dataclass(frozen=True)
class GraceConfig:
    rigor: str
    source_roots: tuple[str, ...]
    source_extensions: tuple[str, ...]
    context_filename: str
    requirements_path: str
    contracts_path: str
    log_schema_path: str
    scenarios_path: str

@dataclass(frozen=True)
class Requirement:
    id: str
    title: str
    statement: str
    priority: str
    source_kind: str
    source_path: str
    source_anchor: str | None

@dataclass(frozen=True)
class Contract:
    id: str
    requirement: str
    description: str
    assertions: tuple[dict[str, object], ...]

@dataclass(frozen=True)
class Scenario:
    id: str
    requirement: str
    check: str
    contracts: tuple[str, ...]

@dataclass(frozen=True)
class GraceModel:
    policy_path: Path
    grace_dir: Path
    config: GraceConfig
    requirements: dict[str, Requirement]
    contracts: dict[str, Contract]
    scenarios: dict[str, Scenario]
    log_schema: LogSchema
    files: dict[str, str]
    trusted_sha256: str

def is_grace_enabled(policy_path: Path) -> bool: ...
def load_trusted_model(policy_path: Path) -> GraceModel | None: ...
def effective_runner_digest(tools_dir: Path, policy_path: Path,
                            model: GraceModel | None = None,
                            modules: Sequence[str] = RUNTIME_MODULES) -> str: ...
def validate_trusted_links(model: GraceModel, policy: dict) -> list[Finding]: ...
def scan_modules(root: Path, model: GraceModel,
                 tracked: Sequence[str] | None = None) -> tuple[dict[str, Module], list[Finding]]: ...
def build_graph(model: GraceModel, policy: dict,
                modules: Mapping[str, Module]) -> dict[str, object]: ...
def check_static(root: Path, policy: dict,
                 model: GraceModel) -> tuple[list[Finding], dict[str, Module], dict[str, object]]: ...
def validate_scenario_result(model: GraceModel, check_id: str, output: Path,
                             result: dict) -> list[Finding]: ...
def build_trace(model: GraceModel, policy: dict, modules: Mapping[str, Module],
                graph: Mapping[str, object], target: str, *,
                report: dict | None = None, evidence: dict | None = None,
                report_sha256: str | None = None,
                evidence_sha256: str | None = None) -> dict[str, object]: ...
```

Trusted files: `.agents/grace/` is enabled when the grace directory exists or
is a symlink (so a broken/symlinked config blocks rather than silently
disabling). `config.json`, `requirements.json`, `contracts.json`,
`log-schema.json`, `scenarios.json` are regular non-symlink JSON files inside
the trusted grace directory, validated with the existing JSON guards. The
trusted digest is `sha256_json({relative_name: sha256(raw)})` over the five
files and is folded into effective runner hash as
`sha256(f"{runner_digest}\\n{trusted_sha256}\\n")`; without a grace directory
the existing runner digest is returned byte-identically.

Static finding codes and ownership:

- `GRACE_CONFIG_INVALID` — malformed/unsafe trusted config/files (load or
  validate errors; `verify.py run` writes a blocked report with this reason).
- `GRACE_GRAPH_INVALID` — malformed/duplicate module header, missing header
  in strict coverage, unknown module requirement, policy requirement missing
  from the GRACE registry, broken scenario/contract/check requirement links,
  unknown contract assertion event, or non-full scenario check in
  standard/strict.
- `GRACE_REQUIREMENT_UNLINKED` — standard/strict missing module/check or
  missing scenario/contract for a machine requirement, registry requirement
  absent from policy, or unreferenced contract in standard/strict.
- `GRACE_PROTOTYPE_MISSING` — source path missing/nonregular/untracked,
  anchor unresolved, or strict source kind is not `prototype`.
- `GRACE_CONTEXT_MISSING` / `GRACE_CONTEXT_STALE` — required context absent
  or managed block differs/malformed.
- `GRACE_LOG_INVALID` — unreadable/oversized/non-JSONL log, envelope/schema
  violation, unknown event, required-data missing, or classifier mismatch.
- `GRACE_CONTRACT_FAILED` — failed semantic assertion.
- Existing `STALE_EVIDENCE` catches trusted model changes through
  `runner_sha256` and candidate model/source changes through `code_sha256`.

### `grace.py`

```python
def check(root: Path, policy_path: Path) -> list[Finding]: ...
def context_findings(root: Path, policy_path: Path) -> list[Finding]: ...
def context_write(root: Path, policy_path: Path) -> list[str]: ...
def graph_document(root: Path, policy_path: Path) -> dict[str, object]: ...
def trace_document(root: Path, policy_path: Path,
                   report_path: Path | None = None,
                   evidence_path: Path | None = None) -> dict[str, object]: ...
def logs_validate(root: Path, policy_path: Path,
                  log_path: Path) -> tuple[list[dict], list[Finding]]: ...
def main() -> int: ...
```

CLI uses `sys.dont_write_bytecode = True`, `safe_print`, and the existing
error guard pattern. Exit codes: `0` success/clean, `2` findings or invalid
input. `graph` emits JSON (`--format json`, default) or Markdown; `trace`
emits JSON; `logs validate|summarize --file PATH` prints validation status or
summary JSON; `context --write` updates all module-directory context files and
prints changed paths; `context` without `--write` checks. `verify.py run`
itself does not edit working-tree files; configured checks execute project
commands and any working-tree change is caught as `WORKTREE_CHANGED` or
`DIRTY_WORKTREE`.

### `verify.py` / `replay.py` / `measure.py` changes

```python
# verify.py
def validate(policy: dict) -> tuple[dict[str, dict], dict[str, dict]]: ...  # unchanged public signature
def run(...) -> dict[str, object]: ...  # unchanged signature; optional grace model internally
def run_measure(...) -> dict[str, object]: ...  # effective runner digest
def run_replay(...) -> dict[str, object]: ...  # effective runner digest
def _write_blocked_report(..., findings: Sequence[Finding] | None = None,
                          policy_path: Path | None = None) -> dict: ...  # effective runner when model loads
# verify.main: validate also load/check trusted grace structural links when present

# replay.py
def replay_evidence(...): ...  # loads same trusted model; effective runner check; static + scenario validation
# measure.py
def measure_check(...): ...  # effective_runner_digest in initial and per-phase input checks
```

`verify.py run` initializes the static GRACE graph from the trusted model and
candidate modules before gates, then after policy/plan/task/base validation
and clean/scope checks calls `check_static`; static findings set
`report['reason']` and skip check execution. Otherwise run checks as today;
after each PASS result for a check bound to scenarios, call
`validate_scenario_result` and add findings. Existing report/evidence schemas
stay exact. For GRACE runs the trace projection and report bytes are
serialized, `evidence.json`, `grace-trace.json`, and `report.json` are
published atomically in that order with `report_sha256`/`evidence_sha256`, and
any finalization failure removes evidence/trace/report files so pre-created
forged PASS reports cannot survive (non-GRACE runs retain existing exclusive
output behavior).

## Call stack

**`grace.py check`:**

```text
main
 -> validate_repo_root(root)
 -> load(policy) / verify.validate(policy)
 -> grace_model.load_trusted_model(policy_path)
 -> grace_model.check_static(root, policy, model)
    -> validate_trusted_links(model, policy)
    -> scan_modules(root, model) -> grace_context.parse_module_header
    -> build_graph(model, policy, modules)
    -> prototype path/anchor checks
    -> coverage/profile checks
    -> grace_context.validate_context(root, ...)
 -> print findings / exit 0|2
```

**`grace.py context --write`:**

```text
main
 -> validate_repo_root(root)
 -> load(policy)/validate policy + grace model
 -> scan_modules -> build_graph
 -> grace_context.write_context(root, filename, modules, graph)
    -> group_module_directories
    -> render_context_block
    -> merge_context (preserve outside bytes)
    -> write changed context files
 -> print changed paths / exit 0|2
```

**`grace.py logs validate|summarize`:**

```text
main
 -> validate_repo_root(root)
 -> load policy + grace_logs.validate_log_schema via load_trusted_model
 -> grace_logs.parse_log_file(path, schema)
    -> file safety/size -> parse_log_bytes -> envelope/event/classifier/data checks
 -> validate: print findings; summarize: summarize_logs(events) -> JSON
 -> exit 0|2
```

**`verify.py run` with GRACE model:**

```text
main -> verify.run
 -> load policy / validate v2 / validate grace model structure
 -> validate plan/task/playbook/base/evidence inputs
 -> validate_output / prefill static GRACE graph for trace
 -> clean/protected/scope gates
 -> grace_model.check_static (static findings -> BLOCKED reason)
 -> effective_runner_digest
 -> execute checks -> build records
    -> for scenario-bound PASS checks:
       grace_model.validate_scenario_result
       -> grace_logs.parse_log_file -> grace_logs.evaluate_assertions
 -> drift/coverage/playbook/measure gates
 -> serialize evidence, report, trace; publish evidence.json, grace-trace.json, report.json atomically
    (cleanup all three on failure)
```

**`verify.py replay` with GRACE model:**

```text
main -> verify.run_replay
 -> load policy/validate/load trusted grace model
 -> effective_runner_digest
 -> replay.replay_evidence (loads trusted grace model even when policy/catalog/target are preloaded)
    -> schema/drift/effective runner/integrity checks
    -> grace_model.check_static (static findings)
    -> require every scenario-bound check recorded (else EVIDENCE_INVALID)
    -> re-run recorded checks
    -> for scenario-bound PASS replays: validate_scenario_result (new log)
    -> report status PASS|BLOCKED with existing/new findings
```

**`verify.py measure` with GRACE model:**

```text
main -> verify.run_measure
 -> load policy/validate/load trusted grace model
 -> effective_runner_digest
 -> measure.measure_check
    -> each snapshot/recheck compares effective_runner_digest
    -> runs clean/mutant checks as before
```

## Test plan

Fixture: a multi-module reference repository with prototype
`prototypes/checkout.md`, tracked `src/shop.py` and `src/value.py` carrying
`<grace-module>` headers, a script `scripts/e2e_checkout.py` printing JSONL
events, `.agents/grace/{config,requirements,contracts,log-schema,scenarios}.json`,
an `AGENTS.md` generated by `context --write`, and a feature workplan with a
fast `unit` check plus full `e2e_checkout` check (with a mutation bench for
the weak-checker case). A trusted external `.agents` copy is used where the
test proves trusted-model hash binding.

`tests/test_grace.py`:

- `test_clean_strict_reference_end_to_end` — clean strict fixture: `grace
  check`/`context` pass, `measure` creates PASS measurement, `verify run full`
  with measurement passes, `replay` passes, `review` accepts with manual
  requirement decision, `grace-trace.json` links R-001→module/checks/scenario/
  contract and record log hashes.
- `test_standard_and_strict_clean_profiles_pass` and
  `test_light_clean_check_and_run` — clean profile matrix; `light` permits
  declared-only links while `standard`/`strict` exercise context, coverage,
  prototype, and source-header rules.
- `test_verify_validate_grace_structure_and_unsafe_configs` — `verify.py
  validate` accepts structurally valid grace config and rejects invalid
  profile, deeply nested JSON, and symlinked/escaping trusted config.
- `test_requirement_without_module_or_check_blocks` — planted violation 1
  and `light` vs `standard` completeness difference.
- `test_broken_header_requirement_link_blocks` — planted violation 2.
- `test_scenario_wrong_business_value_contract_fails` — planted violation 3
  (`GRACE_CONTRACT_FAILED`, check itself PASS).
- `test_stale_contract_after_behavior_change_blocks` — planted violation 4.
- `test_scenario_missing_required_event_contract_fails` — planted violation 5.
- `test_tampered_context_block_blocks` — planted violation 6
  (`GRACE_CONTEXT_STALE`).
- `test_scenario_log_missing_classifier_invalid` — planted violation 7.
- `test_scenario_log_classifier_event_mismatch_invalid` — planted violation 8.
- `test_strict_missing_prototype_source_blocks` and
  `test_prototype_path_and_anchor_missing_blocks` — planted violation 9,
  missing paths, and anchor resolution.
- `test_measure_and_replay_use_trusted_grace_digest` — planted violation 10:
  trusted requirement and scenario changes stale evidence/measurements through
  the effective runner digest; measurement made before the change passes only
  while trusted.
- `test_measure_low_kill_rate_blocks_weak_checker` — planted violation 11
  (`measure` FAIL `LOW_KILL_RATE`; full verify blocks).
- `test_header_change_without_context_refresh_blocks` — planted violation 12;
  `test_orphan_context_block_blocks`, `test_context_missing_in_standard_blocks`,
  and `test_strict_source_header_coverage_requires_header` cover context
  divergence and profile coverage.
- `test_bad_grace_config_blocks_verify_run`, `test_trusted_model_hash_and_runner_digest`,
  and `test_grace_check_cli_and_no_bytecode` — config blocking, digest
  binding, CLI exit codes, and bytecode-free execution.
- `test_context_write_preserves_user_content_and_is_idempotent`,
  `test_header_parser_handles_comment_prefixes_and_rejects_malformed_xml`,
  and `test_context_cli_write_and_check_without_bytecode` — context merge,
  XML/comment parsing, malformed/oversized headers, and CLI no-bytecode.
- `test_logs_parser_valid_and_classifier_errors`,
  `test_logs_assertions_and_summary`, `test_logs_cli_validate_and_summarize`,
  and `test_logs_schema_and_assertion_validation_and_limits` — JSONL parser,
  classifiers, assertions, summary, schema/assertion validation, log
  symlink/size/line limits.
- `test_scenario_log_skipped_when_check_fails`,
  `test_broken_scenario_contract_link_blocks`,
  `test_unreferenced_contract_in_standard_blocks`, and
  `test_scenario_check_must_be_full_tier_in_standard` — scenario link,
  profile, and failure-mode coverage.
- `test_replay_revalidates_scenario_semantics` — external control changes log
  values while exit code stays PASS; replay blocks `GRACE_CONTRACT_FAILED`.
- `test_graph_trace_cli_and_verify_trace_artifact` — graph JSON/Markdown, trace
  CLI/API, report/evidence digests, requirement links/log hashes, and no
  acceptance fields.
- `test_measure_and_replay_use_trusted_grace_digest` also proves measurement
  runner binding: a measurement made before a trusted model change is stale
  afterwards; unchanged model passes.
- Hardening tests — `test_untracked_or_ignored_context_blocks`,
  `test_context_preserves_crlf_and_size_and_collision`,
  `test_context_umask_and_ignored_light_context`,
  `test_context_metadata_code_spans_and_link_validation_branches`,
  `test_logs_unicode_separators_and_early_line_limit`,
  `test_trace_rejects_invalid_report_and_binding`,
  `test_precreated_fake_report_is_replaced_and_trace_directory_fails_safely`,
  `test_trace_collision_is_replaced_atomically`,
  `test_trace_directory_collision_leaves_no_report`,
  `test_policy_self_acceptance_uses_effective_runner`,
  `test_ascii_json_outputs_are_valid_json`,
  `test_strict_markdown_sources_and_context_collision`,
  `test_trace_accepts_fast_and_integrity_reports_rejects_nonpass_duplicates`,
  `test_evidence_directory_collision_leaves_no_report`,
  `test_replaced_output_directory_leaves_no_fake_report`,
  `test_symlink_replaced_output_directory_leaves_no_fake_report`,
  `test_readonly_output_cleanup_leaves_no_fake_report`,
  `test_cleanup_replaced_unreadable_parent_and_inspect_failure`,
  `test_cleanup_symlinked_or_file_replaced_parent_does_not_touch_target`, and
  `test_cleanup_symlinked_ancestor_of_parent_does_not_touch_target` cover the
  later audit fixes.

Existing tests changed:

- `tests/test_install.py`: installed tools include `grace*.py`; guide/examples
  distributed; installed file count updated; `grace.py` runs without `-B` and
  leaves no bytecode; payload requires new runtime modules.
- `tests/test_docs.py`: README/Russian parity and headings updated for new
  section; ADR-0002 metadata/link checks; GRACE example structural validation;
  all links/anchors still resolve.

## Least confident decisions

1. **XML header tolerance vs. ambiguity:** Requiring one `<grace-module>`
   block in the first 16 KiB and stripping to tag segments per line fits
   comment styles across languages, but unusual multiline tag formatting is
   rejected. This is intentional simplicity; `source_roots`,
   `source_extensions`, and `light`/`standard` keep adoption flexible.
2. **Minimal semantic assertion language:** `exists`, `absent`, `count`, and
   ordered `sequence` plus dotted scalar equality cover observable log
   contracts without a general expression language or code execution. Complex
   domain calculations remain in checks/log producers, not in JSON rules.
3. **Trusted GRACE hash folded into `runner_sha256`:** Avoids versioning and
   changing `report.json`/`evidence.json`/review binding schemas while still
   staling evidence when trusted requirements/scenarios/contracts/schema change.
   It does mean `runner_sha256` covers trusted configuration in addition to
   runtime modules when GRACE is enabled.
4. **Scenario logs use captured check stdout/stderr JSONL:** This reuses
   existing execution, log integrity, replay, and report binding without new
   environment/file plumbing. Scenario-bound checks must emit pure JSONL;
   arbitrary product logs can still be validated separately with
   `grace.py logs`.
5. **Trusted vs candidate split:** Trusted model JSON lives beside the trusted
   policy; headers, prototypes, and generated context are candidate tree files
   bound by `code_sha256`. This matches the existing trusted-baseline CI model
   and prevents candidate files from rewriting requirements/contracts.
6. **Strict source header coverage:** Every tracked matching source under
   configured roots/extensions must have a header; teams can narrow roots and
   extensions or choose `standard`. This is the clearest enforceable version
   of "full code-area coverage" without guessing language semantics.
7. **Generated context writes only on explicit command:** `verify.py run` never
   mutates `AGENTS.md`; it only blocks stale/missing context. This preserves
   agent instructions outside the managed block and avoids hidden diffs.
8. **Replay validates semantic contracts, not exact log bytes:** Replay
   permits timestamps/incidental fields to differ while requiring event
   structure/values/order to match contracts. This matches existing
   replay-ignores-log-bytes behavior and keeps semantic proof meaningful.
9. **No new policy version:** GRACE is an opt-in extension detected next to the
   policy. Existing policy v2/playbook/evidence tests and projects stay
   byte-compatible when the grace directory is absent.
