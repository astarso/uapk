# Examples

All data is fictional. Keep project decisions in a separate registry.

## Architectural decisions

- [ADR-0001](0001-single-snapshot.md) links to the decision that supersedes it.
- [ADR-0002](0002-versioned-publication.md) describes the new decision and its consistency checks. The team has accepted the decision but has yet to start implementation.
- [ADR-0003](0003-external-api-timeouts.md) illustrates a short proposal under discussion.

## Configuration

- The [verification policy](verification.example.json) is a `draft`. Supply your own requirements, paths, and commands.
- In the [parallel task plan](workplan.example.json), replace the zero SHA with the base commit ID. The script checks the SHA format without looking up the commit in Git.
