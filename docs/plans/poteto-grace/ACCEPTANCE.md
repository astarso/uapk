# Independent acceptance record

- Feature: `poteto-grace` (playbooks, evidence gates, measure, replay, review)
- Accepted code revision: `7c0b9ca0c32dcb2025a1568f427179cf652285ab`
  (`Fix deep acceptance-scan path memory and adr CLI bytecode writes`)
- Branch: `fix/audit-round2` (based on main `cb9393e`; acceptance-record updates
  are docs-only commits after the accepted code revision)
- Prior accepted code revision: `fed772a` (revoked by fresh audit round 2)
- Status: **ACCEPTED — zero remaining findings**

## Acceptance history

The first implementation round was reviewed and accepted by three independent
reviewer sessions on `fed772a`; that acceptance was recorded here and later in
the handoff. A fresh independent audit of `cb9393e` was then requested with
three new reviewer sessions instructed not to trust previous acceptance
records. All three fresh auditors returned REJECT and found real defects, so
that prior acceptance was revoked.

Fresh audit round 2 and three remediation rounds found and fixed:

- stale evidence from an older commit inside `[base,target)` accepted for
  playbooks without ancestor rules and for `fast`, and unused ancestor
  artifacts exempted from staleness; only ancestor artifacts containing
  matching ancestor evidence are now eligible;
- scope matching that allowed a changed parent path when a write was beneath
  it; scope containment is directional;
- tracked in-repository measurement artifacts always stale despite the
  `excluded_paths` contract, and measurement `sha` provenance that accepted
  nonexistent, descendant, or existing older-ancestor commits with a
  mismatched full tree digest; generation commit ancestry and full tree
  digest must now match;
- malformed/deep JSON and deep-chain acceptance-key scans, log collisions,
  replay base validation, timeout race reporting (`FAIL`/`TIMEOUT` with
  nonzero exit), fixture mode preservation, case-insensitive mutant ID
  uniqueness, Unicode/non-UTF-8 evidence paths, locale-safe policy `cwd` and
  bench/clean/mutant paths, restrictive console encoding that changed
  successful install/run status, review root and report-check validation,
  Git directory/object-store/index environment overrides (including
  `adr.py check --base`), and installer non-UTF-8 output;
- acceptance-key scanning memory: explicit iterator stack storing only parent
  key/list-index references, reconstructing the formatted path only on a
  forbidden key, with deep/wide regression tests;
- documented CLI tools leaving `__pycache__`/`.pyc` in installed projects;
  `adr.py` sets `sys.dont_write_bytecode = True` before local imports;
- documentation, LICENSE manifest coverage, README parity, acceptance/handoff/
  ADR consistency, and test coverage gaps.

## Final independent confirmation

Three independent reviewer sessions (requirements, adversarial code/security,
and documentation/installation) re-audited accepted code revision
`7c0b9ca0c32dcb2025a1568f427179cf652285ab` with docs interim `5246c4a` and all
returned **ACCEPT** with **zero remaining findings at any severity**:

- Requirements reviewer: confirmed all prior findings fixed, measurement
  provenance and ancestor-chain behavior, scope, replay, review, measure,
  evidence-schema, same-check, and test guards; no new defects.
- Adversarial reviewer: confirmed no resource, bypass, crash, schema, locale,
  encoding, bytecode, or regression defect; deep-chain acceptance scan memory
  bounded linearly (3.46 MB long-key chain under 4 MiB input scanned at about
  2 MB peak) and path formatting exact; no new defects or nits.
- Documentation/installation reviewer: confirmed docs match code, links/anchors
  resolve, README/Russian parity, installer manifest checks `LICENSE` without
  copying it, documented CLI commands leave no bytecode, and interim records
  were accurate; no new defects or nits.

## Verification on accepted revision

- `python3 -B -m unittest` -> 234 tests OK (39.121 s locally; independent
  reviewers observed 38.087–39.121 s).
- `sha256sum -c SHA256SUMS.txt --quiet` -> OK; `install.sources()` and
  manifest both cover 78 entries.
- `python3 -B .agents/tools/adr.py check` -> structure OK; history check
  against the protected base also passes.
- `python3 -B .agents/tools/verify.py validate` on the repository draft ->
  exit 2 with `Valid structure. State: draft` as expected;
  `workplan.py .agents/examples/workplan.example.json` -> exit 0.
- Independent fresh-install probes copied 59 files normally (58 with
  `--no-adr`), left no installed symlinks or distribution-only files, and the
  installed draft policy validated with exit 2 while the copied configured
  example validated with exit 0.
- Python 3.10 syntax compatibility, standard-library-only imports, and no
  network use were independently checked.

No remote is configured; nothing was pushed or published. Local `main` is
fast-forwarded to the acceptance-record commit on `fix/audit-round2` after
final verification.
