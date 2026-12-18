# Engineering principles

Apply these six rules on every task. Each entry states when it applies, what it requires, and how the KIT enforces it. Machine gates live in [verification policy v2](../guides/verification.md); task steps and required evidence kinds live in the [playbooks](../guides/playbooks.md) and in the JSON files under `.agents/playbooks/`.

## Prove it works

- **Trigger:** after a task, before declaring it done.
- **Rule:** verify against the real artifact, not a proxy, a self-report, or "it compiles". Run the feature, read the actual value, inspect the diff, and keep the observation where a reviewer can inspect it.
- **Enforcement:** `verify.py run` records machine observation, a structural defeater, and code/policy/runner hashes in `evidence.json`; free-text observations are not evidence. `verify.py replay` re-runs recorded checks and compares status and exit code, and playbooks require target evidence kinds such as `acceptance`, `regression`, `behavior_pin`, or `equivalence`.

## Fix root causes

- **Trigger:** debugging.
- **Rule:** reproduce first. Trace each symptom to the first place the system made a wrong decision and fix it there. A guard is a fix only when the state it handles is legitimate; otherwise find what produced the state. Fix the pattern, not only the instance.
- **Enforcement:** the [`bug-fix` playbook](../playbooks/bug-fix.json) requires a failing regression check recorded at an ancestor commit and a passing check of the same ID on the target. Whether the change fixes the root cause rather than the symptom is a reviewer criterion in the playbook.

## Subtract before you add

- **Trigger:** an addition, refactor, or rewrite.
- **Rule:** remove dead code, redundant validators, stub references, and speculative guards first, then build on the simpler base. Design for observed usage; delete a reference with no novel content instead of keeping a stub.
- **Enforcement:** the [refactoring playbook](../playbooks/refactoring.json) requires both `behavior_pin` and `equivalence` checks before structural change is accepted; scope is limited to the task's declared `writes`; removed complexity is a reviewer criterion.

## Encode lessons in structure (No Prose)

- **Trigger:** you are about to write the same instruction or correction a second time.
- **Rule:** encode the lesson as a check, lint, test, schema rule, metadata flag, or script instead of adding more prose. If the lesson needs judgment and cannot be encoded, make the instruction prominent and add the concrete failure mode.
- **Enforcement:** changes to the KIT controls are protected and tested; the [verification guide](../guides/verification.md) defines evidence rules as machine checks, and playbooks attach evidence kinds and reviewer criteria to steps instead of relying on long narratives.

## Test behavior, not implementation

- **Trigger:** writing, changing, or keeping a test or check.
- **Rule:** assert what users or callers can observe: return values, errors, state read back, and effects on outside systems. A test must fail when the behavior breaks and keep passing when only internals change. Derive expected values from the requirement and assert the error type callers branch on, not the message.
- **Enforcement:** playbooks require `acceptance` for features, `regression` for bug fixes, and `behavior_pin`/`equivalence` for refactoring; `verify.py measure` runs a check against planted mutants and records `KILLED`, `SURVIVED`, or `INVALID`; a low kill rate blocks `full` verification. Pass-by-accident and implementation-pinning tests remain reviewer criteria.

## Sequence work into verifiable units

- **Trigger:** multi-step work, sweeps, migrations, or stacked commits.
- **Rule:** break work into small units that each end in a check, and do not advance until the current unit is green. Deliver the failing test before the fix, the subtraction before the reshape, and the baseline before the treatment.
- **Enforcement:** workplan tasks declare `writes` and a `playbook`; scope is checked against the real `git diff`; `bug-fix` evidence forms a `base -> failing -> fix` chain; `full` verification requires fresh passing evidence for every machine requirement and fresh measurements where enabled.
