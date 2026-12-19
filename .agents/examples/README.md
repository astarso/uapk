# Examples

All data is fictional. Keep project decisions in a separate registry.

## Architectural decisions

- [ADR-0001](0001-single-snapshot.md) links to the decision that supersedes it.
- [ADR-0002](0002-versioned-publication.md) describes the new decision and its consistency checks. The team has accepted the decision but has yet to start implementation.
- [ADR-0003](0003-external-api-timeouts.md) illustrates a short proposal under discussion.

## Configuration

- The [verification policy](verification.example.json) is a `draft`. Copy it to `.agents/verification.json` before validating, because playbooks and measure benches are resolved relative to the policy file's directory. Supply your own requirements, paths, and commands.
- The [measure bench](measure-bench/unit.json) shows the required bench schema: `version`, `target`, optional `clean`, and a nonempty `mutants` list of objects with `id`, `class`, and `file`. Mutant and clean files are relative to the bench file and confined to the policy directory.
- In the [parallel task plan](workplan.example.json), replace the zero SHA with the base commit ID. The script checks the SHA format without looking up the commit in Git. Verified tasks need a `playbook`; the example uses `feature` and `refactoring`.
- The [GRACE model example](grace/README.md) shows the optional `.agents/grace/` files for requirements, log schema, semantic contracts, and scenarios. Adapt its paths and IDs before use.
