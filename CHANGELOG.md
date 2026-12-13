# Changelog

## Unreleased

- Both installation prompts now require a ZIP inspection before extraction and restrict installation to the supplied target. Existing decision registries remain read-only.
- Bug fixes require evidence from the failing and passing test runs. Reports distinguish test results from independent acceptance and permission to merge.
- The installation guide, engineering instructions, templates, examples, and command-line messages now use English. Both README editions remain available.
- The ADR validator expects English field names and section headings. Use a single hyphen (`-`) for an empty reference.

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
