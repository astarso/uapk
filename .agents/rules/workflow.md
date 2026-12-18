# Workflow

Follow the project process. For a local change, a task description, relevant checks, and an explanation of the result suffice. [Independent acceptance](git.md) is mandatory before integration.

- Pick the playbook that matches the task type and record it on the workplan task; follow its steps and satisfy its evidence rules. See [playbooks and evidence](../guides/playbooks.md) and [engineering principles](principles.md).
- For a new project, clarify the goal, constraints, and criteria for the first working scenario. Verify actual system boundaries.
- In an existing project, trace the execution path and review affected contracts and decisions. Maintain compatibility or agree on a migration. For a bug, follow the `bug-fix` playbook: commit a failing regression check, record its failing evidence on that intermediate commit, fix the root cause, then rerun the same check and the relevant suite on the fixed tree. If reproduction is blocked, explain why and identify the gap in coverage.
- Check compatibility against the original implementation. Identify which inputs it accepts and test a representative case beyond the reported example. When processing a sequence, check whether callers can supply a single-use iterator. A second traversal can silently lose data.
- Identify dependencies in complex work. [Coordinate](../guides/coordination.md) overlapping changes. Use [GATE](../guides/gates.md) only if the project has adopted staged acceptance.
- Explain the impact of blockers and continue independent work. Before pausing a long task, record the goal, revision, pending changes, checks, and next step in an accessible log or [handoff](../templates/HANDOFF.md).
- Let `verify.py run` record machine evidence. Use `verify.py measure` and `verify.py replay` where configured or requested; leave acceptance to a separate reviewer's decision record. Never put `acceptance` or `accepted` fields in policy, plan, or evidence inputs.
- After context compression or a handoff, recheck the original task, permissions, working tree, and evidence. A report for an earlier revision cannot establish the state of the current one.
