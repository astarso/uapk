<p align="center">
  <a href="README.md">English</a> |
  <a href="README.ru.md">Русский</a>
</p>

# Universal Agent Project Kit (UAPK)

> [!WARNING]
> **UAPK is for testing only.** We are actively developing the kit and working with a group of users to identify problems. Bugs or unexpected agent behavior could damage project files or cause you to lose work.
>
> Keep UAPK out of your working repository for now. If you understand the risks and want to help test the kit, use an isolated copy of your project. Please report any problems you find and suggest improvements.

**A common engineering foundation for software development with AI agents.**

When you ask an AI agent to develop software, describing the task and getting working code is only part of the job. The agent also needs to understand how your project is structured, which constraints apply, what must remain unchanged, and how to verify that its work meets your requirements.

For a small task, you can explain these things in a chat. As a project grows, however, you find yourself repeating instructions, recovering lost context, reviewing other people's changes, and checking whether the work an agent claims to have completed is actually done.

Universal Agent Project Kit (UAPK, or the KIT) brings those instructions out of individual conversations and into the repository. They become part of the project and remain available when you switch sessions, models, development tools, or contributors.

UAPK is designed for individual developers and teams working with one or more AI agents, whether they are starting a new project or maintaining an existing one.

## What problems does UAPK solve?

| Problem | How UAPK helps |
|---|---|
| You have to explain the same project rules to the agent repeatedly | A single entry point, `AGENTS.md`, and a project profile that links to existing requirements |
| The agent fixes a symptom rather than the underlying defect | Defect reproduction, regression tests, and checks of affected contracts |
| The agent claims a task is complete even though some checks were never run | Explicit acceptance criteria and commit-specific reports of the commands actually executed |
| A new contributor cannot tell why the system was designed a certain way | Concise architecture decision records (ADRs) documenting significant decisions, their rationale, and constraints |
| Multiple agents edit the same files or compete for shared resources | Conflict checks for parallel work plans and clearly defined areas of responsibility |
| Switching sessions or contributors means reconstructing the work in progress | Handoff guidelines covering the objective, current state, unfinished changes, checks, and next steps |
| Long instructions consume context and distract from simple tasks | A concise core instruction file, with specialized guidance loaded only when relevant |
| You cannot tell whether the instructions themselves are helpful | A methodology for comparing quality, cost, execution time, and token usage on the same tasks |
| Agents treat every task type ad hoc and prove work with self-reports | Structured playbooks for bug fixes, features, and refactorings with required machine evidence |
| Passing checks may miss defects or rely on stale proof | Evidence bound to code, policy, runner, and playbook hashes, plus scope, drift, measure, replay, and separate reviewer gates |

## What does this look like in practice?

Imagine you are developing an application and ask an agent to fix a bug: submitting the same request twice creates two records instead of one.

Without a consistent engineering process, the agent might fix the visible symptom, run a build, and report that the task is complete. Yet a different retry scenario might still produce duplicate records.

With UAPK in place, the expected workflow is different:

1. The agent chooses the `bug-fix` playbook and records it on the workplan task with the allowed writes.
2. It reproduces the defect and adds a test that detects duplicate record creation, recording failing evidence on that commit.
3. It fixes the implementation while preserving existing contracts and architectural constraints.
4. It runs the relevant checks; `verify.py` records machine evidence bound to the commit, policy, runner, and playbook, and gates scope, evidence freshness, and configured measurements.
5. It submits the changes for independent review; the reviewer records a separate decision bound to the passing report.

If `verify.py` has been configured, a reviewer can rerun the agreed checks against a specific commit, replay recorded evidence, measure whether checks detect planted defects, and compare results with the requirements.

If the agent's session ends before the task is finished, the next contributor can pick up the work without reconstructing the entire conversation.

## What you get

- **Consistent engineering practices.** Git workflows, requirements, architecture, code quality, security, and documentation follow the same project rules regardless of which agent performs the task.
- **Verifiable results.** Instead of a simple "done", you get clear acceptance criteria, the checks actually performed, machine evidence tied to hashes, replayable observations, known limitations, and the relevant code revision.
- **Enforceable discipline.** Policy version 2 combines structured playbooks and engineering principles with blocking gates for scope, stale or missing evidence, weak checkers (when `measure` is configured and checked by the `full` profile), and self-acceptance.
- **Persistent engineering context.** Important decisions and requirements live in the project rather than only in a chat history.
- **Support for complex development work.** When necessary, you can divide tasks among contributors, coordinate dependencies, and review work through defined acceptance stages (gates).
- **A proportionate process.** For a small fix, rules, a clear task, and tests are enough. You do not need to create an ADR, introduce gates, or fill out every template for every change.
- **Optional GRACE-class traceability.** Requirements, module headers, generated `AGENTS.md` context, structured JSONL logs, semantic contracts, and end-to-end scenarios stay linked to fresh evidence and a trace artifact; choose `light`, `standard`, or `strict` rigor.

## How is UAPK different from a plain AGENTS.md?

`AGENTS.md` is an entry point, not the entire development process. UAPK deliberately keeps this file short: it establishes the core rules and tells the agent where to find additional information relevant to the task at hand.

The `.agents/` directory contains rules, a project profile, guides, examples, templates, and verification tools. Requirements and architecture decisions can remain in your existing project documentation; there is no need to duplicate them.

Where possible, important constraints should be enforced by code, tests, linters, and other project tools rather than relying solely on written instructions. Documentation is useful where code alone cannot explain the intent, the rationale behind a decision, or the conditions for accepting a change.

## Who is UAPK for?

- New projects where an AI agent contributes from the first commit.
- Existing products that need bug fixes and new features without breaking compatibility.
- Teams working with multiple agents or independent reviewers.
- Long-running projects where work continues across sessions and different models.

UAPK is independent of your application's programming language, LLM provider, agent framework, and build system. Your development tool must have access to the repository and be able to follow its instructions. If it does not load `AGENTS.md` automatically, explicitly reference the file in your task prompt.

## What UAPK does not do

UAPK is not an AI agent, an orchestrator, a task management system, or a replacement for CI. It does not run models, automatically assign work, or guarantee that an agent will follow its instructions.

Its scripts check configured commands, playbook evidence rules, real diff scope against a work plan, optional checker measurements on planted defects, replay consistency, the structure of architecture records, and conflicts declared in a work plan. The optional GRACE extension adds requirement, context, log, and semantic-contract checks, but it is still a practical traceability mechanism rather than a formal proof assistant and cannot prove that trusted requirements match the real business world. They do not replace application tests, substantive code review, environment-level permission controls, or independent acceptance. Reviewer identity is procedural and not cryptographically authenticated; the project owner remains responsible for defining acceptance criteria and deciding who may approve the results. Verification policy version 2 is required; version 1 policies are rejected with an explicit migration message.

The scripts require **Python 3.10+ and Git**, with no third-party dependencies. You are free to choose your application's language and build system.

The README is available in English and Russian. Both editions describe the same kit. The installation guide, engineering instructions, templates, and command-line messages are in English.

## Installation

You can ask your AI agent to install UAPK (recommended), or install it yourself. Both approaches use the same `install.py` installer, which checks the integrity of the distribution and refuses to overwrite existing files.

### Option 1: Install with your AI agent

You do not need to learn the KIT's directory structure, copy files by hand, or configure its rules yourself. Your preferred agent can do this for you: Codex, Claude Code, Cursor, OpenCode, Gemini CLI, GitHub Copilot in agent mode, or another tool with access to the project files and a terminal. Support for loading project instructions depends on the tool and its configuration.

1. Download the KIT ZIP archive or clone its repository. Use a trusted source. If your agent cannot inspect a ZIP archive before extraction, provide a separate checkout instead.
2. Open **your own project** in the agent, not the KIT repository. Give the agent access to the archive or distribution directory and permission to modify your project files.
3. Copy the following prompt and replace the placeholders with your actual paths. If you provided an archive, specify its path instead of a directory.

```text
Install Universal Agent Project Kit (UAPK) in my project.
KIT source: [path to the extracted KIT or ZIP archive]
Target project: [path to my project's root directory]
Use only these paths. A missing target is a new project. Never search other directories for a project or archive.
Preserve the current branch, HEAD and index. Do not create or switch branches. If installation requires a branch change, stop and ask me.
For either a directory or a ZIP, first create a private workspace outside the source and target with tempfile.mkdtemp() or mktemp -d. Print its path and use it directly without saving it to a file. Keep every temporary file there, including preflight logs and file lists. Never use fixed paths in a shared temporary directory.
Before extracting any ZIP entry, inspect every name and file type in memory.
If any entry has an absolute path, drive prefix, backslash, parent traversal, link, special file or duplicate destination, reject the entire archive. Report BLOCKED and stop without extracting or installing anything, even if duplicates are identical. Never skip or repair entries.
If verification is impossible, stop. Extract into a new subdirectory of the private workspace. Never reuse or clear an existing directory.
Read INSTALL.md from the distribution and follow its installation protocol. Leave existing decision registries read-only.
Preserve existing instructions, settings, and my changes.
Verify the result and report the installation status, any conflicts, and remaining configuration work.
GRACE is optional and off by default. Do not create `.agents/grace/` unless my message explicitly asks you to set it up.
In the final report, state whether `verification.json` is `draft` or `configured`, and whether GRACE is not configured or configured with its chosen rigor profile.
Do not begin application development, push changes, or merge anything.
```

[INSTALL.md](INSTALL.md) is the sole entry point for initial installation. The agent determines the appropriate installation scenario, runs a preflight check, transfers the files, examines your project, fills in the profile using confirmed information, and verifies the result. If conflicting rules require your decision, it reports the conflict instead of overwriting existing instructions.

**Installing the KIT does not turn GRACE on.** Without `.agents/grace/`, the project uses base verification policy v2, and `python3 .agents/tools/grace.py check` exits with code `2` because no GRACE model is configured. This is normal: a useful model has to reflect the project's own requirements, module headers, log events, contracts, and scenarios, so the KIT leaves it for the project to define. To set GRACE up, ask your agent to follow `.agents/guides/grace.md`, agree on `light`, `standard`, or `strict` rigor with the project owner, and run `python3 .agents/tools/grace.py check` when the model is ready. Once `.agents/grace/` exists next to `verification.json`, GRACE is picked up automatically by `verify.py run`, `verify.py replay`, and `verify.py measure`; there is no extra switch to flip. Do not reuse the example identifiers or the sample checkout model without adapting them.

If you are starting a new project, specify the path to its future directory. The installer can create that directory, but it does not initialize Git or generate an application. If you have an existing project, the agent must preserve its rules, README, tests, architecture records, and unfinished changes.

**Important:** a chat-only AI without access to your computer cannot modify your local repository. Use an agent mode with access to the working directory and terminal, or follow the manual commands below. The scripts require Python 3.10+ and Git.

### What to expect after agent-assisted installation

The agent reports one of four statuses: `INSTALLED` (installed and verified), `ALREADY_INSTALLED` (already present; no repeat installation), `BLOCKED` (installation not completed; no changes made), or `PARTIAL` (some changes made; installation not completed). Its report should include actual paths, changes, verification results, and unresolved questions.

After a plain installation, the policy stays in `draft` unless you asked for it to be configured, and GRACE is not configured because `.agents/grace/` is absent. Neither is a defect. In its report, the agent should state the policy state (`draft` or `configured`) and the GRACE state (`not configured`, or `configured` with `light`, `standard`, or `strict` rigor). Installing UAPK does not configure your project commands, enable GRACE, or run your application tests.

### Option 2: Manual installation

Extract the archive or clone the KIT repository alongside your project. From the KIT directory, run the following commands, replacing `../my-project` with the path to your project:

```sh
python3 install.py --dry-run ../my-project
python3 install.py ../my-project
```

Run the second command only if the preflight check succeeds and there are no conflicts with the project's existing rules. On Windows, you can use `py -3` instead of `python3`, provided it launches Python 3.10 or later. The installer creates the target directory if it does not exist, verifies checksums, and copies three components.

| Path in your project | Purpose |
|---|---|
| `AGENTS.md` | Concise instructions for the agent |
| `.agents/` | Configuration, rules, templates, examples, and scripts |
| `docs/adr/README.md` | Initial index for architecture decision records |

If your project already has a decision registry or does not need one, add `--no-adr` to both commands. If a registry is in use, record its actual path in the project profile and verification policy. The installer does not initialize Git, add hooks, or modify CI. `INSTALL.md`, the distribution's README files, `LICENSE`, `install.py`, distribution tests, and the checksum manifest are not copied into your project; the manifest verifies `LICENSE` as part of the distribution itself.

If a path conflict is detected, the installer exits with code `2` without overwriting files. If `AGENTS.md` or `.agents/` already exists, follow the integration procedure in [INSTALL.md](INSTALL.md): install the KIT into an empty temporary directory, compare the files, and reconcile the rules while preserving the project's requirements. Do not delete files to bypass the installer's refusal.

After copying the files, complete the initial configuration and checks described in sections 3 and 4 of [INSTALL.md](INSTALL.md). You will not need that file for ordinary development tasks afterward.

Manual installation has the same two defaults: `verification.json` stays in `draft`, and GRACE is not configured because `.agents/grace/` is absent. The GRACE scripts, guide, and examples are copied, but they do nothing until you add a model for your project. To enable GRACE manually:

1. Read `.agents/guides/grace.md` and choose `light`, `standard`, or `strict` for your project.
2. Create the requirements, log schema, contracts, and scenarios in `.agents/grace/`; do not copy `.agents/examples/grace/` identifiers or the sample checkout model without adapting them.
3. Add module headers to the relevant source files, run `python3 .agents/tools/grace.py context --write`, and commit the model and generated context.
4. Run `python3 .agents/tools/grace.py check`, then `verify.py run --profile full`.

Once `.agents/grace/` exists beside `verification.json`, GRACE is active automatically in `verify.py run`, `verify.py replay`, and `verify.py measure`; there is no extra switch.

## Which instructions should you use, and when?

| File | When to use it |
|---|---|
| [`INSTALL.md`](INSTALL.md) in the source distribution | Only when explicitly asked to install the KIT for the first time or complete an interrupted initial installation. Not copied into the project. |
| `AGENTS.md` in the target project | The entry point for ordinary development tasks, including the first task and subsequent sessions. |
| [`.agents/PROJECT.md`](.agents/PROJECT.md) | The factual project profile, refined as needed. Not an installation instruction. |
| [`.agents/guides/kit-lifecycle.md`](.agents/guides/kit-lifecycle.md) | Maintenance of an installed KIT: configuration, upgrades, recovery, and removal. |
| [`.agents/guides/playbooks.md`](.agents/guides/playbooks.md) | Playbook routing, required evidence, measure, replay, and reviewer decisions. |
| [`.agents/guides/grace.md`](.agents/guides/grace.md) | Optional requirement graph, generated context, structured logs, semantic contracts, and rigor profiles. |
| [`.agents/rules/principles.md`](.agents/rules/principles.md) | Six engineering principles, their triggers, and how each is enforced. |
| [`.agents/templates/START_PROMPT.md`](.agents/templates/START_PROMPT.md) | An optional development task template, not an installation prompt. |

In the previous version, `.agents/guides/bootstrap.md` covered both installation and maintenance. Initial installation now has its own `INSTALL.md`, and the guide inside the project has been renamed to `kit-lifecycle.md`. When upgrading an existing project, follow the upgrade section of that guide and preserve your own changes.

## Your first task

Once UAPK is installed, continue working with your preferred agent. Do not ask it to reinstall the KIT or load `INSTALL.md` into every session. If your tool does not read the root instructions automatically, start your prompt with: "Read `AGENTS.md` at the root of this project and complete the task according to its rules."

1. Open your project directory. In the [project profile](.agents/PROJECT.md), identify where the requirements live, how to prepare the environment, and what the agent is permitted to do.
2. If your tool does not load `AGENTS.md` automatically, reference the file in your task prompt.
3. Describe the expected behavior and how to verify it. For example, in an interval library:

   > Fix interval merging. The half-open intervals `[1, 3)` and `[3, 5)` must remain separate. Add a regression test and run the module's tests.

For a task like this, you can use the existing project tests immediately. You do not need to configure automated acceptance beforehand.

## Tools

Run the following commands from your project's root directory.

| Task | Command |
|---|---|
| [Validate policy and playbooks](.agents/guides/verification.md) | `python3 .agents/tools/verify.py validate` |
| [Measure a configured checker on planted defects](.agents/guides/playbooks.md#measure) | `python3 .agents/tools/verify.py measure --check unit --out ../measure-unit` |
| [Run verification for a commit](.agents/guides/verification.md) | `python3 .agents/tools/verify.py run --profile full --base "$BASE_SHA" --plan plan.json --task T-01 --out ../checks-full-01` |
| [Replay recorded evidence](.agents/guides/playbooks.md#replay-and-review) | `python3 .agents/tools/verify.py replay --evidence ../checks-full-01/evidence.json --out ../replay-01` |
| [Check the optional GRACE model](.agents/guides/grace.md) | `python3 .agents/tools/grace.py check` |
| [Record a reviewer decision](.agents/guides/playbooks.md#replay-and-review) | `python3 .agents/tools/verify.py review --report ../checks-full-01/report.json --decision review.json --out ../review-01` |
| [Check architecture decision records](.agents/guides/adr.md) | `python3 .agents/tools/adr.py check` |
| [Find conflicts between parallel tasks](.agents/guides/coordination.md) | `python3 .agents/tools/workplan.py plan.json` |

By default, the [verification policy](.agents/verification.json) is in the `draft` state with policy version 2. In this state, `validate` returns exit code `2`. To enable verification, map the requirements to real project commands using the [example configuration](.agents/examples/verification.example.json), assign an `evidence_kind` to each check, and declare a playbook on each verified workplan task. Make sure the commands detect failures and agree on the transition to `configured`. Projects with policy version 1 must migrate following the [verification guide](.agents/guides/verification.md).

For instructions on running checks against a specific commit, pass `--base`, `--plan`, and `--task`; add `--evidence` for playbook chains or measurements as described in the [verification guide](.agents/guides/verification.md) and [playbooks guide](.agents/guides/playbooks.md). The `measure` command requires a check with a configured `measure` bench and `min_kill_rate`; the shipped example includes one under `.agents/examples/measure-bench/`. A successful run confirms only the selected commands and gates, and only a `full` `PASS` report can be reviewed. Independent review is required before merging; `verify.py review` records the reviewer's separate decision.

## GRACE model

For projects that need requirement traceability, generated agent context, structured logs, semantic contracts, and end-to-end scenarios, the optional [GRACE extension](.agents/guides/grace.md) adds an `.agents/grace/` model with `light`, `standard`, and `strict` profiles. GRACE is switched on by that directory, not by a separate flag: without `.agents/grace/` the base policy v2 works as before, and once it exists beside `verification.json`, it is loaded automatically by `grace.py check`, `verify.py run`, `verify.py replay`, and `verify.py measure`. A plain installation leaves it out because a useful model has to describe the real project's requirements, module headers, log schemas, contracts, and scenarios rather than example data. Keep the model, module headers, and generated context in Git as part of the trusted baseline.

```sh
python3 .agents/tools/grace.py check
python3 .agents/tools/grace.py context --write
python3 .agents/tools/grace.py graph --format markdown
python3 .agents/tools/grace.py logs summarize --file events.jsonl
```

## Developing the KIT

To test installation and the first development task in separate agent sessions, follow the [agent evaluation procedure](docs/agent-evaluation.md).

Run the tests from the root of the KIT repository.

```sh
python3 -B -m unittest
```

<details>
<summary>Updating checksums after changing the KIT</summary>

The installer checks files against `SHA256SUMS.txt`. If you modify the KIT itself, review the distribution contents and regenerate the checksums from the repository root.

```sh
python3 -B - <<'PYTHON'
from hashlib import sha256
from pathlib import Path
from install import ROOT, sources

lines = [f"{sha256(p.read_bytes()).hexdigest()}  ./{p.relative_to(ROOT).as_posix()}"
         for p in sorted(sources(), key=lambda p: p.as_posix())]
Path("SHA256SUMS.txt").write_bytes(("\n".join(lines) + "\n").encode())
PYTHON
```

</details>

[Agent-assisted installation](INSTALL.md) · [KIT maintenance](.agents/guides/kit-lifecycle.md) · [Task-specific rules](.agents/rules/README.md) · [Templates](.agents/templates/README.md) · [Changelog](CHANGELOG.md)
