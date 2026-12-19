# GRACE requirement, context, and log model

The optional GRACE extension connects business requirements to tracked code
modules, generated agent context, structured runtime logs, semantic contracts,
and end-to-end scenarios. It sits beside policy v2 and does not change the
base behavior of `verify.py` unless `.agents/grace/` exists next to the
trusted policy. See [verification](verification.md) and
[playbooks and evidence](playbooks.md) for the base gates.

## Configuration files

Place trusted files in `.agents/grace/` beside `verification.json`. JSON
files use the same 4 MiB, UTF-8, duplicate-key, and symlink guards as the
rest of the KIT.

- `config.json`: `version` (`1`), `rigor` (`light`, `standard`, or `strict`),
  `source_roots`, `source_extensions`, optional `context` (`{"filename":
  "AGENTS.md"}`), and literal relative paths to the four model files:
  `requirements`, `contracts`, `log_schema`, and `scenarios`.
- `requirements.json`: requirements with unique `id`, `title`, `statement`,
  `priority` (`must`, `should`, or `may`), and `source` (`kind` is
  `prototype` or `document`, `path` is a tracked repository path, optional
  `anchor`).
- `contracts.json`: semantic contracts linked to a requirement, each with
  `id`, `requirement`, `description`, and a nonempty `assertions` list.
- `scenarios.json`: end-to-end bindings with `id`, `requirement`, `check`
  (an existing policy check ID), and a nonempty `contracts` list.
- `log-schema.json`: allowed `levels`, and `events` keyed by event name; each
  event declares its exact `classifiers` map and `required_data` paths.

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
`<requirement ref="..."/>`; `<trap>` is optional. The source roots and
extensions select which tracked files are scanned.

Generate or check the managed context block in each module directory:

```sh
python3 .agents/tools/grace.py context --write
python3 .agents/tools/grace.py context
```

The managed block is delimited by `<!-- GRACE-CONTEXT:BEGIN -->` and
`<!-- GRACE-CONTEXT:END -->` in the configured filename (`AGENTS.md` by
default). Existing text outside the block is preserved. `verify.py run` never
writes context files; it blocks stale or missing context instead. In `strict`
every tracked matching source file must carry a header. In `standard` and
`strict` every module directory must have a fresh context block; `light`
checks blocks only when present.

## Structured logs and semantic contracts

Scenario-bound checks print one JSON object per line to stdout/stderr. Each
log envelope has `version` (`1`), an ISO-8601 timestamp with timezone,
`level`, `event`, `classifiers`, `data`, and optional `trace` and `signals`.
`classifiers` must equal the event's declared map, and `required_data` paths
must exist in `data`. Files are limited to 16 MiB and 100,000 lines.

Assertions in a contract support:

- `exists`: at least one matching `event`, optional `match`;
- `absent`: no matching `event`, optional `match`;
- `count`: matching `event` count within `min` and `max`, optional `match`;
- `sequence`: ordered `steps` of `{"event": ..., "match": ...}`.

`match` maps dotted paths over the whole envelope (for example
`data.total`, `classifiers.domain`, or `data.items.0.sku`) to JSON scalars.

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
| `strict` | Above plus every requirement source is a `prototype`, every tracked source file under the configured roots/extensions has a header, and context/source checks remain required. |

Source anchors starting with `#` match a Markdown heading slug or HTML
`id`/`name` attribute; other anchors must appear literally in the source file.
The profile is read only from the trusted `config.json`.

## CLI and verification

```sh
python3 .agents/tools/grace.py check
python3 .agents/tools/grace.py graph --format json
python3 .agents/tools/grace.py graph --format markdown
python3 .agents/tools/grace.py trace --report ../checks-full-01/report.json \
  --evidence ../checks-full-01/evidence.json
```

`check` validates the trusted model, graph, sources, coverage, and context
with exit code `0` or `2`. `graph` projects requirements, modules, checks,
scenarios, and contracts. `trace` augments the projection with evidence and
report bindings.

`verify.py validate` checks the trusted GRACE model structurally when it is
present. `verify.py run --profile full`:

1. loads the trusted GRACE model from the policy directory;
2. runs static graph, source, coverage, and context gates before checks;
3. validates scenario logs and semantic contracts after each scenario-bound
   check passes;
4. writes `grace-trace.json` beside `report.json` and `evidence.json` with
   requirement links, evidence/log hashes, and report/evidence digests.

`verify.py replay` reloads the same trusted model, rechecks static gates, and
revalidates scenario logs and contracts from the replayed checks. Trusted
GRACE files are folded into `runner_sha256`; changing a requirement,
scenario, contract, schema, or config makes old evidence stale. Candidate
headers, prototypes, and generated context are bound into `code_sha256`.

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
   `grace.py context --write`.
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
