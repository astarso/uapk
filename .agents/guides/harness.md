# Choosing a check

Start with a failure you need to catch before merging. Record a minimal example, the expected result, and a command that reproduces the failure. Check what the project's existing tools can do first.

| Risk | Where to check | Example |
|---|---|---|
| Invalid state | Types and constructors | An interval cannot have negative length |
| Module boundary violation | Dependency analysis | The domain module never imports the database implementation |
| Incompatible API change | Contract test | The previous client can read the new response |
| Data loss on failure | Integration test | The previous version remains available after an interrupted update |
| Incorrect operation order | State model or reproducible simulation | Replaying an event creates no duplicate record |
| Performance regression | Benchmark on a fixed dataset | Latency stays within agreed bounds |
| Ambiguous requirement | Independent assessment against explicit criteria | Users understand how to recover from an error |

## Testing the check

1. Reproduce the violation in isolation. Confirm that the test fails for the expected reason.
2. Fix the code and rerun the test. Add a boundary case if it exercises a different behavior.
3. If timing or event order matters, save the inputs, initial state, and steps to replay the sequence.
4. Link the command to its requirement in the [verification policy](verification.md). Ensure skipped tests receive no credit.

To verify API compatibility, run the client against the modified service and check the outcome. Keep a quick build in `fast` and put the end-to-end scenario in `full`.

## Cost

Run focused tests during editing and the full suite on the final revision. For expensive checks, measure runtime and identify the failures they catch. Reduce repeated work while preserving all mandatory criteria.

A check ID, a sanitized excerpt, and a log link usually suffice to investigate a failure. Restrict access to logs and keep them outside the repository. When instructions change, [evaluate their effect on agent behavior](evals.md) separately.
