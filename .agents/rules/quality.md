# Verifying requirements

Define criteria before implementation. Agree on changes with the owner. For each significant requirement, record its ID, code revision, environment, inputs, command, expected and actual results, exit code, and a link to a report free of secrets.

| Status | Meaning |
|---|---|
| PASS | The specified revision met all mandatory conditions |
| FAIL | The check found a violation |
| BLOCKED | A specific obstacle prevented verification |
| NOT_RUN | The check did not run |
| N/A | The criterion does not apply for an agreed reason |

## Scenarios

Verify the outcome of each operation. For example, after a successful save response, read the record back and compare the data. If integration with a real API, database, or model is required, test it in an authorized environment. Mark skipped tests as `NOT_RUN`.

Choose scenarios by risk. Test input boundaries, missing permissions, repeated and concurrent requests, dependency failures, partial writes, and incompatible versions. For persistent data, test recovery after a restart. For migrations, test the upgrade and the agreed recovery procedure.

## Measurements

When a target applies, follow the project methodology. Record the configuration, data volume, duration, and sample size. Include errors in metric calculations. Measure individual components and the full scenario separately. Preserve the observation period and use only agreed thresholds.

## Acceptance

- Verify that each test detects a violation of the requirement. Investigate differences and obtain approval before updating reference data. For simulations, record the scenario, random seed, and limitations. For formal verification, list properties and assumptions.
- Agree on the configuration for [automated checks](../guides/verification.md). Assess manual criteria separately. For instruction changes, [compare results on the same tasks](../guides/evals.md).
- A passing check establishes only the criterion it covers. Report the scope of each result. Keep acceptance pending until an independent reviewer records a decision. A merge also requires [authorization](git.md).
- In policy version 2, machine evidence is recorded by `verify.py run`. Missing observation or defeater, stale, orphaned, or unproved evidence, scope violations, unmet playbook evidence rules, and low kill rates where measure is enabled block acceptance. The reviewer records the decision separately; see [playbooks and evidence](../guides/playbooks.md) and [project verification](../guides/verification.md).
- An independent reviewer checks the changes and program behavior against requirements and ADRs. Verify that the implementation follows accepted architectural decisions. Resolve blockers before merging.
