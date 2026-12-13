# Workflow

Follow the project process. For a local change, a task description, relevant checks, and an explanation of the result suffice. [Independent acceptance](git.md) is mandatory before integration.

- For a new project, clarify the goal, constraints, and criteria for the first working scenario. Verify actual system boundaries.
- In an existing project, trace the execution path and review affected contracts and decisions. Maintain compatibility or agree on a migration. For bugs, reproduce the failure and run a regression test before and after the fix.
- Identify dependencies in complex work. [Coordinate](../guides/coordination.md) overlapping changes. Use [GATE](../guides/gates.md) only if the project has adopted staged acceptance.
- Explain the impact of blockers and continue independent work. Before pausing a long task, record the goal, revision, pending changes, checks, and next step in an accessible log or [handoff](../templates/HANDOFF.md).
- After context compression or a handoff, recheck the original task, permissions, working tree, and evidence. A report for an earlier revision cannot establish the state of the current one.
