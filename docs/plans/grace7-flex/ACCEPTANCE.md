# Independent acceptance record

- Feature: `grace7-flex` (optional GRACE-7-class requirement, context, log,
  scenario, trace, and verification extension)
- Accepted code revision: `2e520629c219d5586514d8bd4d32158801c727d805577b11817ab3a12b871c5f`
  (`Refuse symlinked output ancestors during GRACE cleanup`)
- Branch: `feat/grace7-flex`, based on local `main`
  `7e95c2e67772d741d26c08cab7b06045bcc089dc3a54fcd6ad253c885cd1d1fd`; acceptance-record updates are
  docs-only commits after the accepted code revision.
- Status: **ACCEPTED — zero remaining findings at any severity**

## Acceptance history

The optional GRACE extension was implemented in slices 1–7 (trusted model,
module headers, generated context, JSONL logs and classifiers, semantic
contracts, scenario runtime, active trace, rigor profiles, and distribution
updates). Independent requirements, adversarial security, and
documentation/installation reviewer sessions audited successive revisions and
returned REJECT while remediations were still needed. Each round's findings
were fixed before the next audit, covering:

- trusted-model schema/ID limits, requirement-module-check-scenario-contract
  linking, reserved IDs, strict source/context coverage, prototype checks, and
  `.md` context-document handling;
- context metadata HTML/Markdown escaping including backslashes, tildes, and
  GRACE markers in code spans, atomic umask-respecting context writes, and
  JSDoc blank continuations;
- JSONL strict parsing, classifier/assertion validation, Unicode separators,
  ASCII-safe JSON output, NaN/infinity rejection, and early line/size bounds;
- evidence/report/trace schema validation, fast and integrity-blocked trace
  records, duplicate/device check IDs, replay scenario-record completeness,
  and trusted GRACE digest binding into effective `runner_sha256` and
  `code_sha256`;
- atomic GRACE publication of `evidence.json`, `grace-trace.json`, and
  `report.json` with guarded cleanup, permission restoration, quarantine, and
  refusal to traverse replaced parents, non-directory parents, or symlinked
  ancestors so a forged PASS report cannot survive cleanup;
- documentation, plan, installer/distribution, README/Russian parity, and
  regression-test gaps.

Final independent confirmation was obtained from three separate reviewer
sessions on accepted code revision
`2e520629c219d5586514d8bd4d32158801c727d805577b11817ab3a12b871c5f`; all three returned **ACCEPT** with
zero remaining findings at any severity:

- Requirements reviewer: confirmed clean light/standard/strict flows, trace,
  replay, measure, context/log/contract gates, violation matrix, cleanup and
  ancestor-symlink probes, and no remaining defect or nit.
- Adversarial security reviewer: confirmed no forged-report acceptance,
  symlink traversal, permission/quarantine hole, replay/evidence bypass,
  malformed-JSON crash, Unicode/log bypass, or context/trace regression.
- Documentation/installation reviewer: confirmed guide/plan/ADR consistency,
  links and anchors, README/Russian parity, fresh install contents and CLI
  behavior, checksum coverage, and updated test inventory.

## Verification on accepted revision

- `python3 -B -m unittest` -> **302 tests OK** (about 55–58 s locally).
- `sha256sum -c SHA256SUMS.txt --quiet` -> OK; `install.sources()` and the
  manifest cover 90 entries.
- Independent fresh install copied 70 files (69 with `--no-adr`) with no
  distribution-only files or installed bytecode; installed links/anchors
  resolved across 44 Markdown files, and README/Russian parity matched.
- `python3 -B .agents/tools/adr.py check` -> `Structure OK for 2 decisions`.
- `python3 -B .agents/tools/verify.py validate` on the repository draft ->
  exit 2 with `Valid structure. State: draft` as expected.
- Independent clean strict reference flow passed `grace.py check`, `measure`,
  `verify.py run --profile full`, trace, replay, and review; planted
  violations for wrong business value, missing/mismatched classifier, stale
  context, strict document source, and unlinked requirement blocked with the
  expected GRACE codes.

The work was later published at [astarso/uapk](https://github.com/astarso/uapk).
The commit identifiers in this record refer to the published SHA-256
repository history, imported in the same order with the original messages
and authors. ADR-0002 records its `Verified SHA` as the docs-only
acceptance-record commit that carries this file on top of the accepted code
revision above; its code/test tree is identical to the accepted revision.
