# Changelog

## Unreleased

- Verification policy version 2 requires playbook-routed workplan tasks, a check `evidence_kind`, and machine evidence gates; policy version 1 is rejected with an explicit migration message.
- Added JSON playbooks for `bug-fix`, `feature`, and `refactoring`, six engineering principles, and the playbook/evidence guide.
- `verify.py run` enforces real-diff scope against task `writes`, required playbook evidence (including the bug-fix failing-commit chain), drift classes `STALE_EVIDENCE`, `ORPHANED_EVIDENCE`, and `UNPROVED_REQUIREMENT`, and rejects `acceptance`/`accepted` in agent-controlled inputs.
- Added `verify.py measure` for checker measurement on clean and mutant trees (`KILLED`, `SURVIVED`, `INVALID`) with a `full`-profile measure gate, `verify.py replay` for consistency checks, and `verify.py review` for separate reviewer decision artifacts bound to a `PASS` report.
- Both installation prompts now require a ZIP inspection before extraction and restrict installation to the supplied target. Existing decision registries remain read-only.
- Installation documentation now explains the GRACE opt-in in both English and Russian, for agent-assisted and manual installation: a plain installation leaves `.agents/grace/` absent, reports the policy and GRACE states separately, and enables GRACE automatically only when the project adds the tracked model.
- Bug fixes require evidence from the failing and passing test runs. Reports distinguish test results from independent acceptance and permission to merge.
- The installation guide, engineering instructions, templates, examples, and command-line messages now use English. Both README editions remain available.
- The ADR validator expects English field names and section headings. Use a single hyphen (`-`) for an empty reference.
- The distribution manifest includes `LICENSE`; it is verified as a distribution file and is not copied into installed projects.
- Added the optional GRACE model under `.agents/grace/` and `grace.py` CLI for requirement graphs, XML module headers, generated per-directory `AGENTS.md` context, structured JSONL logs with classifiers, semantic contracts, end-to-end scenarios, and `light`/`standard`/`strict` rigor profiles.
- `verify.py run` validates optional GRACE static and scenario gates, writes `grace-trace.json`, and binds trusted GRACE files into the effective `runner_sha256`; `verify.py replay` and `measure.py` use the same trusted digest and replay revalidates scenario logs and contracts. Base policy v2 behavior is unchanged without the grace directory.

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
