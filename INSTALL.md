# Installing Universal Agent Project Kit with an agent

Use this guide once to install the KIT in the project the user specifies. It belongs to the distribution. Keep it outside the target repository and the agent's default context.

Follow this procedure only when the user explicitly requests installation. Opening this file, starting a session, taking on a development task, or finding `AGENTS.md` does not authorize installation. For maintenance, see the installed `.agents/guides/kit-lifecycle.md`. For routine development, follow the target project's rules and root `AGENTS.md`. Never reinstall the KIT just to start a task.

## 1. Identify the source, target, and permissions

- For both directory and ZIP sources, create a private workspace with `tempfile.mkdtemp()` or `mktemp -d` outside the source and target before writing any temporary files. Use the printed path directly in later commands. Never write it to a separate file. Keep all logs, file lists and other temporary files inside this workspace from the first check onward. Use separate, fresh subdirectories for extraction and staging. Clean up only what you created in this run.
- Locate the unpacked distribution root containing this `INSTALL.md`, `install.py`, `SHA256SUMS.txt`, `AGENTS.md`, and `.agents/`. Before extracting anything, inspect every ZIP entry in memory. Reject absolute paths, drive prefixes, backslashes, parent traversal, links, special files and colliding destinations. If any entry fails inspection or cannot be verified, report `BLOCKED` and stop before extraction. This applies even to identical duplicates. Never filter or repair an archive to continue installation. Never run unknown third-party installers. Checksums establish integrity but cannot establish provenance.
- Use the exact target path the user supplied. If it does not exist, pass it unchanged to the installer for a new project. Never search other directories for a matching name. Distinguish it from the distribution root and the terminal's working directory. In a monorepo, check Git boundaries and the scope of each instruction file. If the target is ambiguous, ask for the path before writing. Source and target must be separate, nonoverlapping directories with no links in either path.
- Check for Python 3.10 or later and Git. Report missing tools. Obtain permission before installing system packages. Never claim to have installed the KIT without access to local files and a terminal.
- Read existing project instructions, including applicable parent and nested rules, agent configuration, CI, and documentation. These rules remain in force during installation. Integrate the KIT within the target project's requirements.
- In a Git repository, record the initial `git status --short`, branch, HEAD if present, and worktrees. After the first commit, install only on an authorized working branch. An existing working branch suffices. Installation alone grants no permission to create or switch branches, even at the same commit. If the current branch is the main branch or its use is unclear, stop before writing and ask the user where to work. Preserve HEAD, the index, and all pending changes. Never run stash, reset, or clean. If you cannot isolate the work safely, stop writing and explain why. Creating a repository, committing, pushing, opening a merge request, and merging each require separate permission or explicit authority under the project process.

## 2. Check for conflicts and choose an installation method

Run the following command from the distribution directory or supply the absolute script path. Replace the sample paths with actual paths.

```sh
python3 "/path/to/kit/install.py" --dry-run "/path/to/project"
```

If the project already maintains an ADR registry or the owner explicitly declined a starter registry, add `--no-adr` to both the preview and installation commands. Treat every existing decision registry as read-only throughout installation. Leave its contents and numbering intact. Record installation details in the report only. Never add an installation decision or a second registry. Inspect unfamiliar contents before choosing a mode.

### A. New or existing project without conflicts

If the preview exits with `0` and the instructions agree with existing rules, run the same installer without `--dry-run`.

```sh
python3 "/path/to/kit/install.py" "/path/to/project"
```

To keep an existing registry, use the following command.

```sh
python3 "/path/to/kit/install.py" --no-adr "/path/to/project"
```

Keep the ZIP archive, distribution README files, this guide, `LICENSE`, installer, distribution tests, and manifest outside the target project (the manifest verifies `LICENSE` as a distribution file, and it is not copied into the target). Preserve the project's README. If installation fails, inspect the result before retrying. The installer attempts to undo its writes, but some files may remain.

### B. Existing AGENTS.md, .agents, or other agent rules

Preserve existing rules. Even after a successful preview, check instructions for other tools where present. Examples include `CLAUDE.md`, `.cursor/rules/`, `.github/copilot-instructions.md`, and `GEMINI.md`.

If the files, links, rules, and project state confirm that the requested KIT is already in place, report `ALREADY_INSTALLED`. Skip reinstallation and preserve settings. Treat partial installations, earlier versions, and files of uncertain origin as conflicts.

If paths conflict, install the verified distribution in a new, empty temporary directory outside both trees. Preview with `--dry-run` first and keep the same choice for `--no-adr`. Then follow these steps.

1. Compare the temporary installation with the target. Check for case-insensitive name collisions and review nested instructions, ADRs, the profile, `verification.json`, and CI commands. Avoid following symbolic links or merging executable scripts automatically.
2. List proposed additions and edits and explain each one. Preserve project rules, criteria, settings, and history. Reconcile overlapping instructions and remove duplication. Never alter existing tests or controls to make installation pass.
3. Add missing files and make unambiguous, reversible changes within the authorized scope. Ask the owner to resolve competing rules, replacement of existing tools or policies, and changes to permissions before editing affected files. Record any other work completed.
4. Verify that the root `AGENTS.md` preserves project requirements and links to the installed KIT rules. If a tool does not load it, use the tool's supported configuration or specify the path in the task. Point adapters to the same source of instructions. Change tool settings only within the user's authorization.

If resolving a conflict would discard existing rules, report `BLOCKED`, or `PARTIAL` if you have already made changes. Never delete existing files to bypass an installer refusal.

## 3. Configure the project

After copying files, read the **target project's** `AGENTS.md`. Update `.agents/PROJECT.md` from authoritative project sources. Check the goal, requirements, permissions, repository, environment, commands, ADRs, and constraints. Record only confirmed facts needed for the next task. Reference checks by ID. If the policy has no IDs yet, link to the project file that defines the command instead of copying it. Leave unknowns as `TBD`. Never invent requirements, architecture, decision history, tasks, gates, or tests.

- If you used `--no-adr`, preserve the existing registry and specify its actual path in the profile and policy's `protected_paths`. If the owner declined a registry, record that decision and omit the path. Preserve the mandatory `AGENTS.md` and `.agents` entries and all other active protected paths. On a clean installation, remove the sample `docs/adr` entry from the draft policy if that path is absent and unused. Obtain separate approval for changes to an active policy.
- For installation alone, leave the new policy in `draft` with empty `requirements` and `checks`. The installed template uses verification policy version 2; version 1 is rejected by `verify.py` and must be migrated as described in `.agents/guides/verification.md`. Keep the installed `.agents/playbooks` directory and any bench files referenced by a policy intact as trusted policy inputs. Adjust `protected_paths` as described above. A passing test suite alone provides no evidence that it covers a particular requirement. Follow `.agents/guides/verification.md` within your authority using actual requirements and commands. Never switch to `configured` just to get a passing result. Preserve existing policies.
- If the user requested installation alone, stop short of application development. The profile and relevant project tests suffice for the first task. Automated acceptance can wait.
- **GRACE is opt-in and is not enabled by installation.** The installer copies GRACE tools, its guide, and examples, but never creates an active `.agents/grace/` model or enables a switch. With that directory absent, base policy v2 works unchanged and `grace.py check` reports `No GRACE configuration found` with exit code 2; treat that as the expected default, not an installation failure.
- Do not create `.agents/grace/` during a plain installation without an owner request. If the owner explicitly requests GRACE during setup, read `.agents/guides/grace.md`, confirm the desired rigor profile (`light`, `standard`, or `strict`), requirements, and scenario checks with the owner, then create and verify a project-specific model with module headers and tracked generated context. Never copy `.agents/examples/grace/` identifiers or its fictional checkout model unchanged; if GRACE was not requested, leave it as remaining configuration work.
- There is no separate enable flag: once `.agents/grace/` exists beside `verification.json`, `verify.py run`, `verify.py replay`, and `verify.py measure` load it automatically. Keep the trusted GRACE files, module headers, and generated context in the protected baseline; changing them requires review.

## 4. Verify and report

Inspect the installed files in the target project. Confirm that required files exist, internal links resolve, and user instructions, README files, settings, ADRs, and prior edits remain intact. Compare against the initial state, including new files absent from ordinary `git diff` output. Confirm that the branch, HEAD and staged changes still match the initial snapshot. Avoid staging files solely for inspection. Check the origin and contents of any conflicting scripts before running them.

Once you have verified the script, run this command from the target root.

```sh
python3 .agents/tools/verify.py validate
```

For a draft, exit code `2` is expected **only when the output explicitly confirms the draft state**. A valid `configured` policy returns `0`. Structural validation runs no application tests and grants no acceptance.

Report GRACE separately from the base policy. If `.agents/grace/` is absent, state that GRACE is `not configured` because the optional model is opt-in; do not create it or run its absence as a failing check. If it exists, run `python3 .agents/tools/grace.py check` and report the exit code and configured rigor profile.

If the installer created the standard ADR registry, check it.

```sh
python3 .agents/tools/adr.py check
```

Inspect existing filenames, fields and headings before choosing a validator. Run `python3 .agents/tools/adr.py --dir "actual/path" check` only if the registry already follows the KIT format. For any other format, skip `adr.py`, explain why it is inapplicable, and use the project's approved validator if available. Report missing checks as `NOT_RUN`. Run application tests and checks with side effects only within the agreed scope. Never report a skipped check as passed.

Include the following details in your report.

- Use `INSTALLED` for a verified installation, `ALREADY_INSTALLED` for an existing installation verified without reinstalling, `BLOCKED` for incomplete work with no target changes, or `PARTIAL` for incomplete work with changes. If integration verification fails, never report `INSTALLED`.
- Give the project path, installation method, files created or changed, rules preserved, and conflicts.
- Report command results and exit codes. Capture each command’s own exit code before filtering or truncating its output. List the state of `verification.json` separately as `draft`, `configured`, or unchecked, and list GRACE separately as `not configured` (no `.agents/grace/`) or `configured` with its rigor profile and model path. A plain installation intentionally leaves the policy in `draft` and GRACE not configured unless the owner separately requested configuration; explain what remains for the first task. Installation alone cannot establish readiness for automated acceptance.
- Report Git state, the actual SHA if available, unknowns, and the next step. Make no claim of acceptance or merger.

**Installation ends here.** For subsequent tasks, use the target project's `AGENTS.md`. Keep this procedure out of system prompts, first assignments, and routine session startup.
