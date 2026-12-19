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

Remediation for all audit round 2 findings has been applied on branch
`fix/audit-round2` in commits `5c32943` and `95c5545` (`Remediate second
independent audit findings`). Verification on `95c5545`: 227 tests OK,
`SHA256SUMS.txt` OK, `adr.py check` structure OK, draft `validate` exit 2 as
expected. The current revision is awaiting fresh independent confirmation of
`95c5545`. No acceptance is claimed here until all three reviewers confirm
the final code revision with zero remaining findings; the accepted revision,
verdicts, and verification results will replace this section after that review.
