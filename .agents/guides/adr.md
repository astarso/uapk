# Architecture decision records (ADRs)

Record a decision when a future developer could break an important guarantee without knowing the rationale. Examples include choosing storage, changing authorization, introducing an incompatible contract, or planning a migration that is hard to reverse. A regression test usually suffices for a local fix within an existing decision.

## Creating a record

Check which decisions govern the affected area. If the project has its own registry, preserve its format and numbering.

```sh
python3 .agents/tools/adr.py list
python3 .agents/tools/adr.py new --slug snapshot-publication --title "Publish versioned catalogs"
```

The command creates a [short record](../templates/ADR-LITE.md) by default. To compare options in detail, add `--full` and complete the [full template](../templates/ADR.md). For high-risk migrations, consider the [additional sections](../templates/ADR-HIGH-RISK.md).

1. Describe the problem, constraints, and guarantee to preserve. Distinguish facts from assumptions.
2. Compare viable options using the same criteria. Explain why the current approach cannot stand. If only one option is viable, identify the constraint.
3. Record the choice, its consequences, and when to revisit it. Link to requirements, tests, and experimental results.
4. Name the owner and document the basis for approval. Keep the status `proposed` until an authorized person decides.

For example, readers must see matching versions of a catalog and its index during updates. The [example ADR](../examples/0002-versioned-publication.md) explains why the team switches between complete releases and how much extra storage this requires. A concurrent read test checks the guarantee during an update.

## Registry format

The script reads `docs/adr/NNNN-short-title.md` files directly inside the specified directory and skips `README.md`. Place `--dir` before the subcommand to change directories. Field names and required headings must match the template. Use the project's own validator for other formats.

Start numbering at `0001`. Retain each published number even after rejection. Before merging parallel work, compare numbers with the main branch. If numbers collide, rename only the unpublished proposal and update its links.

## Decision status

| Status | Meaning | Permitted next status |
|---|---|---|
| `proposed` | Under discussion. Exploratory work is permitted. | `accepted`, `rejected` |
| `accepted` | The decision has approval. | `superseded`, `deprecated` |
| `rejected` | The proposal was declined and the reason recorded. | None |
| `superseded` | A new decision replaces this one. | None |
| `deprecated` | The decision has been retired without a direct replacement. | None |

Preserve the original rationale and alternatives in accepted records. Correct typos and add implementation links as needed. Create a new record for substantive changes.

Once a replacement has approval, update both records together. Mark the old record `superseded` and set `Superseded by`. Set `Supersedes` in the new record. Each field takes one ID such as `ADR-0001` or a single hyphen (`-`). Describe more complex relationships in prose. The existing decision stands until the proposal is accepted.

## Implementation state

Track implementation separately. A team can accept a decision before it writes any code.

- `NOT_STARTED` means implementation has yet to begin.
- `IN_PROGRESS` means work is underway.
- `IMPLEMENTED` means the code is ready but some criteria remain unchecked.
- `BLOCKED` means a specific obstacle prevents implementation or verification.
- `VERIFIED` means the criteria have been met. Supply a full, nonzero commit SHA in `Verified SHA` and a report link or ID in `Evidence`.

Never mark a `proposed` or `rejected` decision as `VERIFIED`. If a regression occurs, update the implementation state and evidence. Preserve the original rationale.

## Validation

```sh
python3 .agents/tools/adr.py check
python3 .agents/tools/adr.py check --base "$BASE_SHA"
```

The first command checks current records, required sections, and links. The second also compares filenames and status transitions against the trusted commit the reviewer specifies. `check --base` rejects Git directory, work-tree, index, object-store, alternate-object, and namespace environment overrides (`GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`, `GIT_COMMON_DIR`, `GIT_OBJECT_DIRECTORY`, `GIT_ALTERNATE_OBJECT_DIRECTORIES`, `GIT_NAMESPACE`). Never delete or rename published records.

An independent reviewer must verify approvals, assess report contents, and check that the original meaning survives edits. Include the registry in [protected paths](verification.md).

The format draws on [Michael Nygard's work](https://www.cognitect.com/blog/2011/11/15/documenting-architecture-decisions) and [MADR](https://adr.github.io/madr/).
