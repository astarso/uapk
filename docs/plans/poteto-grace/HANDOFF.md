# Handoff

## Task

- Goal: implement the owner's poteto/pstack discipline plus functional Vector
  GRACE analogues in the UAPK repository (`/home/astarso/Документы/kit/uapk-main`),
  without a separate heavy registry and without publishing anything.
- Constraints: work locally only; after the initial commit do not change
  `main` directly; acceptance belongs to a separate reviewer. Owner approved
  Gates 1-4 of the `poteto-grace` plan on 2026-12-19.
- Implementation scope: verification policy v2; three JSON playbooks
  (`bug-fix`, `feature`, `refactoring`); six engineering principles; machine
  evidence with observation, structural defeater, and code/policy/runner/
  playbook hashes; scope, drift, playbook, self-acceptance, and measure gates
  in `verify.py run`; `measure`, `replay`, and `review` subcommands; docs,
  examples, installer, checksum manifest, and ADR-0001.
- Audit outcome: three independent reviewer sessions (requirements,
  adversarial code/security, documentation/installation) accepted code
  revision `2dec63560ae2cd180d1123e33ad2fa67c4caa4a09cbf09c57360060d68f0a928` with zero remaining
  findings at any severity, after remediation commits `ca676a1421df`, `392bdff51f30`,
  `2c2d82cc1e53`, and `2dec63560ae2` resolved all audit round 2 findings and later
  re-audit defects (full tree-digest measurement provenance, locale/encoding
  handling, deep acceptance-scan memory bound, `adr.py` bytecode suppression,
  docs consistency, and test coverage).

## Repository state

- Working directory: `/home/astarso/Документы/kit/uapk-main`.
- Accepted code revision:
  `2dec63560ae2cd180d1123e33ad2fa67c4caa4a09cbf09c57360060d68f0a928` (`Fix deep acceptance-scan path
  memory and adr CLI bytecode writes`).
- Branch: `fix/audit-round2`; acceptance-record updates are docs-only commits
  after the accepted code revision. Local `main` is fast-forwarded to this
  acceptance-record commit after final verification.
- Initial GitHub `main` baseline: `a8e436702df72f159b6882e7c32d3ebadcb6abd708d053a8cd03716d0e9949d8`
  (`Merge pull request #4 from astarso/docs/testing-notice`); prior
  accepted/revoked main baseline: `c9fed48d8a28`.
- Published at [astarso/uapk](https://github.com/astarso/uapk); commit identifiers in this
  record refer to the published SHA-256 repository history.
- Worktree: clean; no `__pycache__` or `.pyc` files remain.
- Other contributors: none known.

## Resuming work

- Requirements: Python 3.10+ and Git, standard library only.
- Verification on accepted code revision `2dec63560ae2cd180d1123e33ad2fa67c4caa4a09cbf09c57360060d68f0a928`:
  `python3 -B -m unittest` -> 234 tests OK (39.121 s); `sha256sum -c
  SHA256SUMS.txt --quiet` -> OK; `adr.py check` -> structure OK; `verify.py
  validate` on the repository draft -> exit 2 with `Valid structure. State:
  draft`; `workplan.py .agents/examples/workplan.example.json` -> exit 0.
- Acceptance and final verdicts are recorded in [ACCEPTANCE.md](ACCEPTANCE.md);
  ADR-0001 is marked `VERIFIED` for `2dec63560ae2cd180d1123e33ad2fa67c4caa4a09cbf09c57360060d68f0a928`.
- Pending work: none. The work was published at [astarso/uapk](https://github.com/astarso/uapk)
  after local acceptance.

## Plan records

- [Status](00-status.md)
- [Product](01-product.md)
- [Architecture](02-architecture.md)
- [Program design](03-program-design.md)
- [Slices](04-slices.md)
- [Acceptance](ACCEPTANCE.md)
