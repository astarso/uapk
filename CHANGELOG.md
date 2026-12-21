# Changelog

## Unreleased

### Verification policy v2

- Verification policy version 2 requires playbook-routed workplan tasks, an `evidence_kind` on every check, and machine evidence gates; policy version 1 is rejected with an explicit migration message.
- Added JSON playbooks for `bug-fix`, `feature`, and `refactoring`, six engineering principles, and the playbook and evidence guides.
- `verify.py run` checks real diff scope against task `writes`, enforces playbook evidence rules (including the bug-fix failing-commit chain), reports `STALE_EVIDENCE`, `ORPHANED_EVIDENCE`, and `UNPROVED_REQUIREMENT`, and rejects `acceptance` and `accepted` fields in agent-controlled inputs.
- Added `verify.py measure` for clean and mutant checks (`KILLED`, `SURVIVED`, `INVALID`) with the `full`-profile measure gate, `verify.py replay` for consistency checks, and `verify.py review` for separate reviewer decisions bound to a `PASS` report.
- Bug fixes require failure and passing evidence from the same regression check. Reports keep test results, independent acceptance, and permission to merge separate.

### GRACE extension

- Added the optional GRACE model under `.agents/grace/` and the `grace.py` CLI for requirement graphs, XML module headers, generated per-directory `AGENTS.md` context, structured JSONL logs with classifiers, semantic contracts, end-to-end scenarios, and `light`, `standard`, and `strict` rigor profiles.
- `verify.py run` validates GRACE static gates and scenario logs and contracts, writes `grace-trace.json`, and binds trusted GRACE files into the effective `runner_sha256`; `verify.py replay` and `measure.py` use the same digest, and replay revalidates scenario semantics. Base policy v2 behavior stays unchanged when `.agents/grace/` is absent.
- Hardened GRACE artifact publication and cleanup: evidence, trace, and report are published atomically; replaced, read-only, or symlinked output paths are handled without following symlinks or deleting files in unrelated directories.
- Added `grace.py check`, `context`, `graph`, and `logs` commands, examples, and the GRACE guide. Independent acceptance records are kept in ADR-0002 and the plan documents.

### Installation and documentation

- Installation prompts require ZIP inspection before extraction, workspace isolation, branch preservation, and writes restricted to the supplied target. Existing decision registries remain read-only.
- Installation documentation explains that GRACE is optional in both English and Russian, for agent-assisted and manual installation: a plain installation leaves `.agents/grace/` absent, reports policy and GRACE states separately, and activates GRACE only when the project adds its tracked model. Manual setup steps cover the same workflow.
- The installation guide, engineering instructions, templates, examples, and command-line messages are in English. `README.md` and `README.ru.md` remain available in both languages and stay in parity.
- The ADR validator expects English field names and section headings. Use a single hyphen (`-`) for an empty reference. Independent acceptance records for the playbooks/evidence work and GRACE extension are stored in the plan documents and referenced by ADR-0001 and ADR-0002.
- The distribution manifest covers `LICENSE`; it is verified as a distribution file and is not copied into installed projects.

## V1.1.0

- Added `INSTALL.md` for agent-assisted installation, including integration with existing project rules and verification of the result.
- The manifest covers `INSTALL.md`, which stays in the distribution.
- Replaced `.agents/guides/bootstrap.md` with `.agents/guides/kit-lifecycle.md` and updated internal links. Initial installation now has separate instructions from maintenance and routine development.
- The README covers two installation methods, a sample agent prompt, status definitions, and the scope of each instruction file.
- The installer continues to reject overwrites and leaves file merges to the user.

## V1.0.0

First release of Universal Agent Project Kit.

- Install instructions and settings in a new or existing project after checking for conflicts.
- Run `fast` and `full` project checks and generate a report for a specific commit.
- Create and validate architecture decision records.
- Detect conflicts in parallel task plans.
