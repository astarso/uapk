# Parallel tasks

Agree on the base commit, dependencies, and ownership of shared files and resources before starting. Use separate working directories and test data.

## Validating a plan

Copy the [example](../examples/workplan.example.json) to `plan.json`. Set `base` to the full SHA of the starting commit. Fill in these fields for each task.

| Field | Example | Meaning |
|---|---|---|
| `id` | `"T-02"` | Unique task identifier |
| `title` | `"Update the client"` | Expected outcome |
| `depends_on` | `["T-01"]` | Tasks to complete, verify, and integrate before starting |
| `writes` | `["src/client"]` | Files or directories the task may change; `verify.py run` checks the real diff against this list |
| `resources` | `["test-db"]` | Resources that require exclusive access |
| `playbook` | `"feature"` | Playbook routed for this task (`bug-fix`, `feature`, or `refactoring`); required by `verify.py run` for the selected task. See [playbooks and evidence](playbooks.md). |

```sh
python3 .agents/tools/workplan.py plan.json
```

- Exit code `0` means the declared work has no conflicts.
- Exit code `1` means independent tasks write to overlapping paths or share an exclusive resource. Separate their scopes or add a dependency.
- Exit code `2` means the plan is invalid. Check the format, task references, and dependency cycles.

The path `src` covers the entire directory, including `src/client`. Patterns such as `src/**` are prohibited. Comparisons are case-sensitive. Match Git spelling and use one name per resource.

The script checks only the file contents. Verify the SHA against Git, account for module dependencies, and lock shared resources separately. Repeat validation whenever the scope changes.

Each plan can include up to 2048 tasks and 4096 entries across `writes` and `resources` combined. The script reports up to 200 conflicting pairs per run. If you split a plan, check for conflicts across its parts.

## Integration

1. Check Git and the current main branch. Integrate changes in sequence or through a merge queue.
2. If the main branch changes, rebuild the final version and repeat mandatory checks. Obtain [independent review](../rules/git.md) of the final SHA before merging.
3. Verify the actual SHA and end-to-end scenarios after the merge. Pause dependent tasks if a check fails.
4. When you reach an agreed limit on time, computing resources, or external requests, stop new runs and [record progress](../templates/HANDOFF.md). Only the owner may authorize changes to limits.
