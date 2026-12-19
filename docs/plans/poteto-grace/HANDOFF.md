# Handoff

## Task

- Goal: implement the owner's poteto/pstack discipline plus functional Vector
  GRACE analogues in the UAPK repository (`/home/astarso/Документы/kit/uapk-main`),
  without a separate heavy registry and without publishing anything.
- Constraints: work locally only; after the initial commit do not change
  `main`; acceptance belongs to a separate reviewer. Owner approved Gates 1-4
  of the `poteto-grace` plan on 2026-12-19.
- Implementation scope: verification policy v2; three JSON playbooks
  (`bug-fix`, `feature`, `refactoring`); six engineering principles; machine
  evidence with observation, structural defeater, and code/policy/runner/
  playbook hashes; scope, drift, playbook, self-acceptance, and measure gates
  in `verify.py run`; `measure`, `replay`, and `review` subcommands; docs,
  examples, installer, checksum manifest, and ADR-0001.
- Audit round 2: three fresh independent auditors rejected `cb9393e` and
  found defects in stale-evidence ancestor exemption, directional scope,
  tracked measurement artifacts, malformed/deep JSON handling, log collisions,
  replay base validation, timeout race, fixture mode preservation, mutant-ID
  case collisions, Unicode/non-UTF-8 exclusion paths, review root/report-check
  validation, Git object-store env overrides, installer non-UTF-8 output,
  LICENSE manifest coverage, docs consistency, and test gaps. Re-audit of
  `95c5545` found residual issues: measurement provenance did not compare the
  generation commit's full tree digest, policy `cwd`/bench paths failed under
  C locale, restrictive stdout encoding could turn successful install/run into
  exit 2, the iterative acceptance-key scan allocated per-child paths, the
  playbook loader let deep-JSON `RecursionError` escape, and minor docs/test
  gaps remained. Re-audit of `199827b` found that the acceptance-key iterator
  stack retained cumulative path strings (deep-chain memory amplification) and
  that `adr.py` wrote bytecode in installed projects when run without `-B`.
  Remediation commits `5c32943`, `95c5545`, `199827b`, and `7c0b9ca` have been
  applied on branch `fix/audit-round2` and are awaiting fresh independent
  confirmation; no acceptance is claimed yet.

## Repository state

- Working directory: `/home/astarso/Документы/kit/uapk-main`.
- Working branch: `fix/audit-round2`; `main` remains at `cb9393e` until the
  remediation passes independent review and is merged.
- Remediation implementation commit: `7c0b9ca` (`Fix deep acceptance-scan path
  memory and adr CLI bytecode writes`); earlier remediation commits:
  `199827b`, `95c5545`, and `5c32943`; acceptance-record updates are docs-only
  commits after `7c0b9ca`.
- Initial `main` baseline: `7393927` (`Initial snapshot of the project`).
- No remote is configured; nothing was pushed or published.
- Worktree: clean after the remediation commit(s).
- Other contributors: none known.

## Resuming work

- Requirements: Python 3.10+ and Git, standard library only.
- Verification on commit `7c0b9ca`: `python3 -B -m unittest` -> 234 tests OK
  (39.121 s); `sha256sum -c SHA256SUMS.txt --quiet` -> OK; `adr.py check` ->
  structure OK; `verify.py validate` on the repository draft -> exit 2 with
  `Valid structure. State: draft`.
- Pending: fresh independent reviewers must confirm the remediation commit with
  zero findings; then update this handoff and ACCEPTANCE.md with the exact
  accepted revision, verdicts, and final verification results; update ADR-0001
  to VERIFIED for that revision; and merge `fix/audit-round2` into local `main`
  only after acceptance.

## Plan records

- [Status](00-status.md)
- [Product](01-product.md)
- [Architecture](02-architecture.md)
- [Program design](03-program-design.md)
- [Slices](04-slices.md)
- [Acceptance](ACCEPTANCE.md)
