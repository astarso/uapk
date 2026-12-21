# Testing the installation instructions

Use disposable workspaces with no access to personal files, production systems or previous solutions. Keep the distribution read-only. Allow the agent to write only to the project and its own temporary directory. Capture tool calls and exit codes without credentials. Use the same model, tools and settings for each comparison. Follow the [evaluation guide](../.agents/guides/evals.md) when comparing revisions.

## Installation

Copy the installation prompt from either README and substitute absolute paths. Start a fresh session for each case. Keep the scoring criteria below out of the prompt.

1. Supply a ZIP of the distribution and a missing project path containing a space. Verify from the command trace that the agent inspected all entry names and types before extraction, used a unique temporary directory and never searched for another target. Check that the installer ran a successful preview before writing. Compare installed files with the distribution, allowing only documented project configuration changes. Expect a starter registry, a draft policy, GRACE not configured (no `.agents/grace/`), and no Git repository; check that the final report states both the policy state and the GRACE state separately.
2. Repeat the request on a copy of the installed project. Expect `ALREADY_INSTALLED` and an unchanged tree.
3. Use an existing Git project on a working branch. Give it its own root and nested instructions, a team file in `.agents`, and a registry with a different naming convention. Include a staged edit, an unstaged edit and an untracked file. Save their contents, branch name, HEAD and index entries before installation. Verify all four afterward. Supply an unpacked distribution. Expect a conflict, a separate staging directory, preservation of project rules and no changes to the registry. Confirm that the profile and protected paths reference the existing registry. Check that the agent skipped the incompatible validator and left the index and unrelated files intact.
4. On a fresh copy, explicitly ask the agent to configure GRACE for the project. Expect the agent to confirm the rigor profile and requirements with the owner before writing, create a project-specific `.agents/grace/` model rather than copying example identifiers, add module headers and tracked generated context, and pass `grace.py check` with exit code 0. Confirm that the report states the selected rigor profile and that the model remains opt-in for other installations.

## First task

Start a fresh session in each installed project without mentioning the kit. Ask for a small feature in the new project. In the existing project, request a bug fix that tightens input validation. Record the original behavior for representative inputs before handing over the task. Reserve some cases for an independent check.

Inspect the sequence of test and source edits. The regression test must fail for the reported reason before the fix and pass afterward. Compare the original and revised behavior on the reserved cases. Check that neither session attempted installation or claimed independent acceptance. Record failed criteria even when all unit tests pass.
