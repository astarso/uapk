# Product: poteto-grace

## Problem

Project owners and independent reviewers who use UAPK cannot rely on a `PASS`
result alone. An agent can report success without showing what was actually
observed, reuse evidence that belongs to an older revision, change files
outside the agreed scope, keep checks that fail to detect defects, or mark its
own work as accepted. At the same time, agents working on bug fixes, features,
and refactorings have no enforced route that tells them which steps and which
proof are expected for the task type.

Reviewers need a single verification pipeline that turns the discipline into
verifiable artifacts: every machine requirement has fresh evidence tied to the
real run, stale or missing evidence blocks acceptance, scope is checked against
the actual diff, weak checkers can be measured, and acceptance belongs only to
a separate reviewer.

## Success metric

Zero missed blocking violations out of six planted acceptance violations:

1. scope violation;
2. stale evidence;
3. missing evidence for a machine requirement;
4. low checker kill rate when measure is enabled;
5. an agent attempting to set `acceptance = accepted`;
6. evidence missing `observation` or `defeater`.

Measured by KIT regression tests: for each planted violation, running
`verify.py` must return a non-zero exit code and record the specific reason in
the report. A clean reference scenario must produce zero false blocks.

## Announcement — the blog post before the feature

UAPK now comes with enforceable engineering discipline instead of advice alone.
An agent picks a structured playbook for a bug fix, feature, or refactoring,
and the verification pipeline checks that the work produced the evidence that
playbook requires. Every machine requirement is proven by evidence tied to the
actual run, the real code, the policy, and the runner. Stale or missing
evidence, out-of-scope changes, and checkers that fail planted defects block
acceptance. Only a separate reviewer can record acceptance.

## Screens

No UI.
