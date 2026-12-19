# Architecture: grace7-flex

## Fit

The accepted `poteto-grace` implementation stays the mandatory base: policy
version 2, playbooks, workplan scope, machine evidence, drift gates, measure,
replay, and separate review all keep their current contracts when no GRACE
extension is configured. `grace7-flex` adds an optional, trusted
`.agents/grace/` model next to the policy file and new runtime modules:

- `grace_model.py` — loads and validates the trusted configuration,
  requirement registry, scenarios, contracts, and module headers; builds the
  requirement graph; lints it for the selected rigor profile; computes the
  trusted GRACE digest folded into `runner_sha256`.
- `grace_context.py` — parses XML-like `<grace-module>` headers from tracked
  source files, renders concise per-directory agent context, and updates or
  checks managed context blocks in `AGENTS.md` files.
- `grace_logs.py` — validates JSONL structured log envelopes and classifiers
  against the schema, evaluates semantic contract assertions, and summarizes
  event/classifier counts for agent or human inspection.
- `grace.py` — CLI entry point for `check`, `context`, `graph`, `trace`, and
  `logs`, using the shared KIT validation, Git, output-guard, and safe-print
  helpers.

Existing code changes are narrow and additive:

- `verify.py` detects a `.agents/grace/` directory (or symlink, which is
  rejected as invalid) next to the trusted policy and requires its
  `config.json`; it runs the static graph/prototype/context gates, validates
  scenario logs and semantic contracts after the bound check executes,
  records GRACE findings, and writes `grace-trace.json` beside report/evidence.
  Without a GRACE directory no existing report/evidence behavior changes.
- `replay.py` reloads the same trusted model, revalidates scenario logs and
  contracts when replaying bound checks, and uses the same effective runner
  digest.
- `measure.py` uses the same effective runner digest so measurement freshness
  stays consistent when GRACE is configured; mutation outcomes remain command
  exit-status measurement.
- `kit_common.py` adds the new runtime modules to `RUNTIME_MODULES` and
  shared tracked-file/root helpers. Existing evidence/report schemas and
  `verify.review`/`evidence` review-binding fields do not change: trusted
  model changes stale evidence through `runner_sha256`, candidate
  requirement/header/prototype/context changes stale it through
  `code_sha256`.
- Installer distribution, examples, guides, READMEs, changelog, tests, and a
  new ADR are updated. No existing policy-v2 project is forced to opt in.

### Rigor profiles

`rigor` is set in trusted `.agents/grace/config.json`; there is no untrusted
CLI override.

| Gate | `light` | `standard` | `strict` |
|---|---|---|---|
| Config, registry, scenario, contract, schema JSON valid; declared IDs resolve | yes | yes | yes |
| Module header syntax and declared requirement links | yes | yes | yes |
| Prototype/document source path exists when declared | yes | yes | yes |
| Generated context block matches headers/links when present | yes | required for every module directory | required for every module directory |
| Scenario check logs and semantic contracts validated when bound | yes | yes | yes |
| Registry IDs match policy requirements | no | yes | yes |
| Every requirement linked to module and (machine) check | no | yes | yes |
| Every machine requirement has scenario + contract | no | yes | yes |
| Every contract referenced by a scenario; scenario check is full-tier | no | yes | yes |
| Every requirement has a prototype source | no | no | yes |
| Every tracked source under configured roots/extensions has one valid module header (tracked context documents with the configured basename and no module header excepted) | no | no | yes |

## Endpoints

None. All interaction is local CLI and repository/artifact files.

## Data

All JSON uses the existing 4 MiB regular-file, UTF-8, duplicate-key, symlink,
literal-path, and nesting guards unless noted. Trusted GRACE files are resolved
relative to the trusted policy directory; candidate files are resolved relative
to the candidate repository root.

- `.agents/grace/config.json` — `version: 1`, `rigor`, `source_roots`,
  `source_extensions`, optional `context.filename` (default `AGENTS.md`), and
  literal relative paths to `requirements`, `contracts`, `log_schema`, and
  `scenarios` inside the trusted grace directory.
- `.agents/grace/requirements.json` — requirement registry:
  `{requirements: [{id, title, statement, priority, source: {kind, path,
  anchor?}}]}`. `kind` is `prototype` or `document`; paths are candidate
  repository paths and must be tracked regular files when validated.
- Module headers in tracked source files — a leading XML-like `<grace-module
  id="..." purpose="...">...</grace-module>` block inside language comments
  within the first 16 KiB; child tags carry `<keyword>`, `<requirement
  ref="..."/>`, and optional `<trap>`. One header per module file; no
  per-function or per-class markup. The parser tolerates arbitrary comment
  prefixes around tag lines, parses with a strict XML parser, rejects nested
  elements, and enforces item/text limits (256 items and 2048 characters per
  text field). Reserved IDs `acceptance`/`accepted` are rejected.
- `.agents/grace/scenarios.json` — end-to-end scenario bindings:
  `{scenarios: [{id, requirement, check, contracts}]}`. `check` references a
  configured policy check; in `standard`/`strict` it must be `full` tier.
- `.agents/grace/contracts.json` — semantic contracts:
  `{contracts: [{id, requirement, description, assertions}]}`. Assertions
  operate on structured log events: required/forbidden matching events,
  bounded event counts, ordered sequences, and dotted-path equality
  (`match`) against event fields, classifiers, and nested `data`.
- `.agents/grace/log-schema.json` — versioned log envelope and event
  taxonomy: allowed levels, classifier keys, and per-event required classifier
  values plus required `data` fields. Logs are JSON Lines; each envelope has
  `version`, `timestamp`, `level`, `event`, `classifiers`, `data`, optional
  `trace`, and optional `signals` semantic tokens. External tools can load
  JSONL directly; no database or package is required.
- Generated context — a tracked managed
  `<!-- GRACE-CONTEXT:BEGIN/END -->` block in each module directory's
  Markdown context file (`.md` basename; tracked files with that basename and
  no module header are reserved context documents skipped by strict source
  coverage). It summarizes module purpose, keywords, traps, linked
  requirements, and related checks/scenarios/contracts. Existing bytes
  outside the block are preserved (including CRLF); writes are atomic,
  umask-respecting, size checked, and collision-checked; stale/missing/
  untracked blocks are findings (including present blocks in light).
- Runtime output — existing `report.json` and `evidence.json` keep their exact
  schemas. When GRACE is enabled, `grace-trace.json` is written before the
  final report is published: a deterministic projection of requirement →
  modules → checks → scenarios → contracts → fresh evidence/log hashes, plus
  report/evidence digests. Runs blocked before artifact output (invalid GRACE
  config or self-acceptance blocked reports) omit the trace and fall back to
  the base runner digest only when the trusted model cannot load. `grace.py
  graph` renders the static projection; `grace.py trace` augments it with
  validated supplied report/evidence when present.
- Findings use stable codes: `GRACE_CONFIG_INVALID`, `GRACE_GRAPH_INVALID`,
  `GRACE_REQUIREMENT_UNLINKED`, `GRACE_PROTOTYPE_MISSING`,
  `GRACE_CONTEXT_MISSING`, `GRACE_CONTEXT_STALE`, `GRACE_LOG_INVALID`, and
  `GRACE_CONTRACT_FAILED`. Existing `STALE_EVIDENCE`, `DIRTY_WORKTREE`,
  `EVIDENCE_INTEGRITY_FAILURE`, and scope/playbook/measure codes remain in
  force.

## Flow

1. **Authoring:** the owner records agreed prototypes, requirements, module
   headers, log schema, semantic contracts, and scenario bindings; runs
   `grace.py context --write` to refresh managed context files; commits them
   with candidate code. Trusted grace model files live beside the trusted
   policy and are protected baseline inputs.
2. **Static validation:** `grace.py check` (and `verify.py validate` for
   structural grace config) loads trusted files, scans tracked candidate
   files for module headers, resolves source/prototype paths, checks context
   blocks, and applies the profile link/completeness gates.
3. **Verification run:** `verify.py run --profile full` loads policy,
   playbooks, plan/task, and optional grace model; computes effective
   `runner_sha256` including a digest of the trusted grace files; performs
   static GRACE gates against the clean target; runs selected checks; for each
   check bound to scenarios, reads the captured log (stdout/stderr JSONL),
   validates envelope/classifiers, and evaluates its contracts for the linked
   requirements. Static/dynamic findings join report findings and block
   `PASS`; for GRACE runs `evidence.json`, `grace-trace.json`, and
   `report.json` are published atomically in that order, and publication
   failure attempts to clean up all three output files (restoring parent
   permissions for a user-owned directory replacement, refusing to traverse a
   symlinked or non-directory parent or any symlinked ancestor (removing the
   replaced component without following it), and quarantining a replaced
   output path when an in-place unlink is impossible); cleanup raises if the
   output path cannot be inspected or cleaned. Without a grace config, the
   flow is unchanged.
4. **Replay:** `verify.py replay` reloads policy, playbooks, and trusted grace
   model with the effective runner digest (including direct API calls with
   preloaded policy/catalog/target); evidence must record every
   scenario-bound check, otherwise replay blocks with `EVIDENCE_INVALID`;
   after re-running recorded checks it validates scenario logs/contracts
   again so replay proves exit/status consistency and semantic log
   consistency.
5. **Review/trace:** `verify.py review` accepts only a full-profile `PASS`
   report, which now implies the GRACE gates passed. The reviewer inspects
   `grace-trace.json`/`grace.py trace` to see every requirement's linked
   modules, checks, scenarios, contracts, log hashes, and evidence; manual
   requirements still require explicit reviewer decisions.

## External

Python 3.10+ standard library and Git only. No network, third-party
dependencies, LLM API calls, database, or heavy GRACE registry. External log
analytics (Pandas/SQL) are optional consumers of JSONL output, not
dependencies. Trust limits remain as in `poteto-grace`: hashes bind artifacts
but are not signatures; reviewer identity is procedural; commands execute
untrusted project code; CI isolation is still required. GRACE config is read
only from the trusted policy directory and is bound into `runner_sha256`;
candidate source, headers, prototypes, and context are code-tree inputs bound
into `code_sha256`.
