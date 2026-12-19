# Independent acceptance record

- Feature: `poteto-grace` (playbooks, evidence gates, measure, replay, review)
- Prior accepted code revision: `fed772a` (revoked by fresh audit round 2)
- Branch: `fix/audit-round2` (based on main `cb9393e`)
- Status: **RE-AUDIT IN PROGRESS — prior acceptance revoked**

## Acceptance history

The first implementation round was reviewed and accepted by three independent
reviewer sessions on `fed772a`; that acceptance was recorded here and later in
the handoff. A fresh independent audit of `cb9393e` was then requested with
three new reviewer sessions that were instructed not to trust previous
acceptance records. All three fresh auditors returned REJECT and found real
defects, so the prior acceptance is revoked until the current revision passes
independent review.

Fresh audit round 2 findings being remediated:

- stale evidence from an older commit inside `[base,target)` passed for
  playbooks without ancestor rules and for `fast`;
- scope matching allowed a changed parent path when a write was beneath it;
- tracked in-repository measurement artifacts were always stale despite the
  `excluded_paths` contract;
- malformed/deep JSON, log collisions, replay base validation, timeout race,
  mode preservation, Unicode/non-UTF-8 exclusion paths, review root/report
  check validation, Git object-store environment overrides, and installer
  non-UTF-8 output had defects;
- documentation, acceptance/handoff/ADR consistency, and test coverage gaps.

## Current state

Remediation for audit round 2 findings has been applied on branch
`fix/audit-round2` in commits `5c32943`, `95c5545`, `199827b`, and `7c0b9ca`
(`Fix deep acceptance-scan path memory and adr CLI bytecode writes`). A
re-audit of `95c5545` confirmed most fixes but found further defects:
measurement `sha` provenance must also match the generation commit's full
tree digest (including rejection of an existing older ancestor with another
tree), plus locale-safe policy `cwd`/bench paths, output encoding that does
not change successful install/run status, bounded memory in the acceptance
scan, deep-JSON handling in the playbook loader, and minor documentation/test
gaps; those were fixed in `199827b`. A further re-audit of `199827b` found
that the iterative acceptance-key scan retained cumulative path strings per
nesting level (deep-chain memory amplification) and that `adr.py` imported
`kit_common` without disabling bytecode writes, leaving `__pycache__` in
installed projects under documented commands; both and the remaining wording
nits are fixed in `7c0b9ca`. Verification on `7c0b9ca`: 234 tests OK
(39.121 s), `SHA256SUMS.txt` OK, `adr.py check` structure OK, draft `validate`
exit 2 as expected. The current revision is awaiting fresh independent
confirmation of `7c0b9ca`. No acceptance is claimed here until all three
reviewers confirm the final code revision with zero remaining findings; the
accepted revision, verdicts, and verification results will replace this
section after that review.
