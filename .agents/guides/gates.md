# Staged acceptance

Use stages when later work depends on a verified result. For example, adopting a new storage schema may depend on successful migration and recovery tests.

## Before a stage

Record the goal, dependencies, acceptance owner, and mandatory exit criteria in the [plan](../templates/GATE.md). Define a command or manual procedure for each criterion. Agree in advance where simulations are acceptable and where a real service is required.

## Completing a stage

1. Check the final commit. If the project uses `verify.py`, run the [full suite](verification.md) from the trusted baseline. Assess manual criteria separately.
2. In the [report](../templates/GATE_REPORT.md), link each criterion to its result, revision, environment, and evidence. Give the agreed reason for each `N/A`.
3. Submit the result for independent review. After an authorized merge, verify the final SHA and repeat the end-to-end checks.

| Stage status | Meaning |
|---|---|
| `NOT_STARTED` | Work has yet to begin |
| `IN_PROGRESS` | Implementation or verification is underway |
| `READY_FOR_REVIEW` | The reviewer has received the results |
| `BLOCKED` | A prerequisite, permission, or decision is missing |
| `FAIL` | A check found a violation of a mandatory requirement |
| `PASS` | The criteria are met, the reviewer has accepted the result, and integration is confirmed |

A command's status applies only to that command. The authorized reviewer decides whether to proceed.
