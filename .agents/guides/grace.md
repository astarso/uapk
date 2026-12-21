# GRACE requirement, context, and log model

The optional GRACE extension connects business requirements to tracked code
modules, generated agent context, structured runtime logs, semantic contracts,
and end-to-end scenarios. It sits beside policy v2 and does not change the
base behavior of `verify.py` unless `.agents/grace/` exists next to the
trusted policy. See [verification](verification.md) and
[playbooks and evidence](playbooks.md) for the base gates.

GRACE is optional and does not run unless the project has `.agents/grace/` next to
`verification.json`. Installing the KIT never creates that directory; without
it, base policy v2 works as before and `grace.py check` reports missing
configuration with exit code 2. There is no separate enable switch: when the
directory exists, `verify.py run`, `verify.py replay`, and `verify.py measure`
load it automatically. Agree with the project owner before creating the model,
choose the rigor profile together, and adapt the model to the project instead
of copying example identifiers unchanged.

## Configuration files

Place trusted files in `.agents/grace/` beside `verification.json`. JSON
files use the same 4 MiB, UTF-8, duplicate-key, and symlink guards as the
rest of the KIT.

- `config.json`: `version` (`1`), `rigor` (`light`, `standard`, or `strict`),
  `source_roots`, `source_extensions` (suffix match, including multi-dot
  extensions such as `.d.ts`), optional `context` (`{"filename":
  "AGENTS.md"}`), and literal relative paths to the four model files:
  `requirements`, `contracts`, `log_schema`, and `scenarios`. The four model
  paths and `config.json` must be distinct inside the grace directory. The
  context filename is a Markdown basename ending `.md`, without `/` or
  `.git`, must not be a Windows device name, defaults to `AGENTS.md`, and must
  not collide with a module source path. Source extensions may include `.md`;
  tracked files using the context basename and carrying no module header are
  treated as context documents and skipped by strict source-header coverage.
- `requirements.json`: requirements with unique `id`, `title`, `statement`,
  `priority` (`must`, `should`, or `may`), and `source` (`kind` is
  `prototype` or `document`, `path` is a tracked regular non-symlink UTF-8
  repository file up to 4 MiB, optional `anchor`). IDs `acceptance` and
  `accepted` (case-insensitive) are reserved and rejected.
- `contracts.json`: semantic contracts linked to a requirement, each with
  `id`, `requirement`, `description`, and a nonempty `assertions` list. Every
  assertion event name must be declared in `log-schema.json`.
- `scenarios.json`: end-to-end bindings with `id`, `requirement`, `check`
  (an existing policy check ID), and a nonempty `contracts` list.
- `log-schema.json`: allowed `levels` (a nonempty subset of `debug`, `info`,
  `warn`, `error`), and `events` keyed by event name; each event declares its
  exact `classifiers` map and `required_data` paths.

See the [complete JSON examples](../examples/grace/README.md). The
[example policy](../examples/verification.example.json) and
[workplan](../examples/workplan.example.json) remain separate inputs.

## Module headers and generated context

Put one XML-like header in the first 16 KiB of a tracked source file. Comment
prefixes before tags (`#`, `//`, `<!--`, and similar) are ignored; one header
per source file is allowed. Only module-level headers are used, not
per-function or per-class markup.

```text
# <grace-module id="shop.checkout" purpose="Compute checkout totals">
# <keyword>checkout</keyword>
# <keyword>total</keyword>
# <requirement ref="R-001"/>
# <trap>Tax applies after discount.</trap>
# </grace-module>
```

Each header needs `id`, `purpose`, at least one `<keyword>`, and at least one
`<requirement ref="..."/>`; `<trap>` is optional. Reserved IDs
`acceptance`/`accepted` are rejected. Headers are limited to 16 KiB, up to
256 keywords/requirements/traps, and 2048 characters per text field; nested
XML inside child elements and non-whitespace text outside header elements
are rejected. The source roots and extensions select which tracked files are
scanned.

Generate or check the managed context block in each module directory:

```sh
python3 .agents/tools/grace.py context --write
python3 .agents/tools/grace.py context
```

The managed block is delimited by `<!-- GRACE-CONTEXT:BEGIN -->` and
`<!-- GRACE-CONTEXT:END -->` in the configured filename (`AGENTS.md` by
default). Existing text outside the block is preserved byte-for-byte,
including CRLF line endings; writes are size-checked (4 MiB), sanitized, and
atomic, and a context filename may not collide with a module source.
`verify.py run` never writes context files; it blocks stale or missing context
instead. In `strict` every tracked matching source file must carry a header,
except tracked files using the configured context basename without a module
header (context documents).
In `standard` and `strict` every module directory must have a fresh tracked
context block. In `light` an absent/unmanaged context is optional, but if a
managed context block is present in any profile its file must be tracked;
untracked or ignored generated context is `GRACE_CONTEXT_MISSING`. Context
metadata is HTML/Markdown-safe so header text cannot inject raw HTML or extra
lines while identifiers with underscores remain readable; code spans use
backtick-safe fences.

## Structured logs and semantic contracts

Scenario-bound checks print one JSON object per line to stdout/stderr. Each
log envelope has `version` (`1`), an ISO-8601 timestamp with timezone,
`level`, `event`, `classifiers`, `data`, and optional `trace` and `signals`.
`classifiers` must equal the event's declared map, and `required_data` paths
must exist in `data`. Files are limited to 16 MiB and 100,000 lines; logs are
strict JSON (non-finite `NaN`/`Infinity` constants are rejected), split on
LF/CRLF only, and Unicode line separators inside JSON strings remain valid.

Assertions in a contract support:

- `exists`: at least one matching `event`, optional `match`;
- `absent`: no matching `event`, optional `match`;
- `count`: matching `event` count within `min` and `max`, optional `match`;
- `sequence`: ordered `steps` of `{"event": ..., "match": ...}`.

`match` maps dotted paths (up to 256 characters) over the whole envelope (for
example `data.total`, `classifiers.domain`, or `data.items.0.sku`) to JSON
scalars. Assertion event names must exist in `log-schema.json`; a mistyped
event cannot pass vacuously.

Inspect standalone JSONL files or logs from another producer:

```sh
python3 .agents/tools/grace.py logs validate --file events.jsonl
python3 .agents/tools/grace.py logs summarize --file events.jsonl
```

## Profiles and coverage

| Profile | Required behavior |
|---|---|
| `light` | Validate declared JSON, module headers, links, source paths, and present context blocks. Registry/policy sets and requirement coverage are not required to be complete. |
| `standard` | Above plus registry IDs match policy requirements, every requirement has a module, every machine requirement has a check, scenario, and contract, every contract is used by a scenario, scenario checks are `full` tier, and context is required/fresh. |
| `strict` | Above plus every requirement source is a `prototype`, every tracked source file under the configured roots/extensions has a header (except tracked context documents with the configured basename and no module header), and context/source checks remain required. |

Source anchors starting with `#` match a Markdown heading slug or HTML
`id`/`name` attribute; other anchors must appear literally in the source file.
The profile is read only from the trusted `config.json`.

## CLI and verification

All commands accept global `--root` (default: repository containing
`grace.py`) and `--policy` (default: `<root>/.agents/verification.json`).
They require `--root` to be a Git repository root; `logs` validates that root
even when the log file is outside the repository.

```sh
python3 .agents/tools/grace.py check
python3 .agents/tools/grace.py graph --format json
python3 .agents/tools/grace.py graph --format markdown
python3 .agents/tools/grace.py trace --report ../checks-full-01/report.json \
  --evidence ../checks-full-01/evidence.json
```

`check` validates the trusted model, graph, sources, coverage, and context
with exit code `0` or `2`. `graph` projects requirements, modules, checks,
scenarios, and contracts. `trace` validates the full supplied report/check
schema (including clean full PASS checks, fast PASS with NOT_RUN entries,
integrity-blocked check entries with `evidence_integrity: FAIL`, unique
non-device check IDs, no protected changes on PASS), evidence
schema/acceptance keys, matching report/evidence hashes, playbook, excluded
paths, and current HEAD commit, then augments the projection with evidence
and report digests. JSON CLI output is ASCII-escaped
so it remains valid JSON under restrictive stdout encodings.

`verify.py validate` checks the trusted GRACE model structurally when it is
present. `verify.py run --profile full`:

1. loads the trusted GRACE model from the policy directory;
2. runs static graph, source, coverage, and context gates before checks;
3. validates scenario logs and semantic contracts after each scenario-bound
   check passes;
4. publishes `evidence.json`, `grace-trace.json`, and `report.json`
   atomically in that order with requirement links, evidence/log hashes, and
   report/evidence digests. Any publication failure attempts to clean all
   three output files, restoring parent permissions for a user-owned directory
   replacement, refusing to traverse a symlinked or non-directory parent or
   any symlinked ancestor (removing the replaced component without following
   it), and quarantining a replaced output path when an in-place unlink is
   impossible;
   cleanup raises if the output path cannot be inspected or cleaned rather
   than silently treating cleanup failure as success.

`verify.py replay` reloads the same trusted model, rechecks static gates, and
revalidates scenario logs and contracts from the replayed checks. Every
scenario-bound policy check must be present in the evidence records; omitted
scenario checks block with `EVIDENCE_INVALID`. Trusted GRACE files are folded
into `runner_sha256`; changing a requirement, scenario, contract, schema, or
config makes old evidence stale. Candidate headers, prototypes, and generated
context are bound into `code_sha256`; a managed context block must be tracked
in every profile so it is part of that digest (only absent/unmanaged context
is optional in `light`). Runs blocked before artifact output (invalid GRACE
config or self-acceptance blocked reports) omit the trace and fall back to the
base runner digest only when the trusted model cannot load.

GRACE findings use stable codes: `GRACE_CONFIG_INVALID`,
`GRACE_GRAPH_INVALID`, `GRACE_REQUIREMENT_UNLINKED`,
`GRACE_PROTOTYPE_MISSING`, `GRACE_CONTEXT_MISSING`,
`GRACE_CONTEXT_STALE`, `GRACE_LOG_INVALID`, and
`GRACE_CONTRACT_FAILED`. Existing `STALE_EVIDENCE`,
`VERIFICATION_INPUT_CHANGED`, `DIRTY_WORKTREE`, scope, playbook, and measure
codes remain in force.

## Authoring workflow

1. Agree prototypes and requirements; write their registry and source paths.
2. Add one module header per tracked module and refresh context with
   `grace.py context --write`; stage and commit the generated context files
   (and other tracked GRACE inputs) before running `check`/`graph`/`verify`,
   because standard/strict require the context file to be tracked.
3. Define log events and semantic contracts; bind scenario checks to
   requirements.
4. Keep policy checks, playbook routes, and measure benches aligned with the
   model.
5. Run `grace.py check`, then `verify.py run --profile full` with fresh
   evidence, and inspect `grace-trace.json` before independent review.

## Limits

GRACE is a practical semantic and process mechanism, not a formal proof
assistant or Lean-style verifier. Hashes bind artifacts but are not
signatures; reviewer identity remains procedural; commands and logs remain
only as trustworthy as the project's configured checks and producers.
Generated context is derived from tracked module headers and trusted model
links, so review header/context changes as carefully as code. Keep trusted
GRACE files in the protected policy baseline, keep secrets out of logs, and
run untrusted project commands in an isolated environment. No
network, database, or third-party package is required.
