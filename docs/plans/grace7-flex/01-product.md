# Product: grace7-flex

## Problem

Project owners who delegate work to AI agents still cannot see whether the
delivered code actually satisfies the agreed business requirements. The current
KIT enforces policy, playbooks, scope, evidence, measurement, replay, and
separate review, but it starts from a trusted policy and checks the final
commit. It does not connect requirements to the code areas and scenarios that
realize them, does not give agents reliable per-area context, does not capture
structured operational logs that can be queried by both agents and people,
and does not require end-to-end proof of a requirement through the running
product.

As a result, an agent can produce a clean `PASS` while implementing the wrong
business behavior, missing a requirement, or leaving a code path untested.
Reviewers must manually reconstruct which requirement is covered by which
code, check, log, and acceptance decision. A single rigid workflow also fits
some teams poorly: strict project owners need semantic and end-to-end proof,
while smaller projects need lighter profiles without losing traceability.
Prototypes and agreed examples are the real source of requirements, but the
current process treats a static policy as the only source and has no way to
keep requirements, code, scenarios, logs, and evidence aligned as they evolve.

## Success metric

Zero missed blocking violations out of 12 planted requirement-to-product
violations in a multi-module reference project:

1. a requirement with no linked code area or check;
2. a code area with a broken requirement link;
3. a semantic check that passes while a planted business rule is wrong;
4. a stale requirement contract after behavior changes;
5. an end-to-end scenario that passes without covering its requirement;
6. an agent using generated context that contradicts the code contract;
7. a structured log entry without required classifiers;
8. a log classifier that does not correspond to the declared event;
9. a missing prototype-backed requirement;
10. evidence reused after the requirement or scenario changed;
11. a weak checker that survives planted semantic mutants;
12. a map or context projection that silently diverges from source files.

A clean reference project must produce zero false blocks and a complete
requirement → code → check → evidence → reviewer trace. This is measured by
KIT regression and reference-project fixtures: each planted violation must be
rejected with its specific reason, and every clean reference flow must pass in
the selected rigor profile.

## Announcement — the blog post before the feature

UAPK now covers the whole path from an agreed requirement to independent
review, not only the final test run. Owners capture requirements from
prototypes and concrete scenarios, and those requirements stay connected to
code areas, checks, structured logs, and fresh machine evidence. Agents
receive concise, generated context beside the code and queryable logs that
reflect the real application flow, while reviewers see one trace from business
requirement to end-to-end observation. Teams choose the rigor profile that
fits their risk, and every profile still blocks stale, missing, contradictory,
or self-accepted proof before the change reaches main.

## Screens

No UI. This is a local command-line and repository-artifact workflow.
