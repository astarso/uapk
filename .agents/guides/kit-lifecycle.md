# Maintaining an installed KIT

Use this guide **after installation** to configure, update, repair, or remove the KIT. Starting a session or working on an ordinary task requires no installation. For initial setup, use `INSTALL.md` in the original distribution. That file stays outside the project. For development, follow the [root AGENTS.md](../../AGENTS.md).

## Configuration

- Confirm that the agent can read the root `AGENTS.md`. Check instructions in the task directory as well.
- Link requirements and owner decisions in the [project profile](../PROJECT.md). Start with the information the first task depends on.
- Before automating acceptance, configure [verification](verification.md) and agree on who reviews changes to rules, tests, and commands. Preserve the active policy across agents and sessions.
- GRACE is optional and active only when `.agents/grace/` exists. Enable or disable it explicitly with owner approval by maintaining that tracked model; follow the [GRACE guide](grace.md) and never copy the fictional example model unchanged.

## Interrupted installation

The installer attempts to remove files it created if an error occurs. A crash may leave files behind. Compare them with the original project and a clean installation in a separate temporary directory. Remove only confirmed remnants within your authority. Preserve other people's changes. To finish installation, follow the conflict resolution procedure in the distribution's `INSTALL.md`. Never rerun the installer over existing files.

## Updates and removal

Proceed only at the user's explicit request. Check the working tree, current branch, and applicable instructions. Follow the [Git rules](../rules/git.md) and preserve other people's changes.

The installer refuses to overwrite files. Compare releases and apply updates on a separate branch. If necessary, preview with `--dry-run` and install the new distribution in an empty temporary directory. Preserve project settings, commands, and decision history. Repeat checks with known good and bad inputs. Changes to controls require independent review. Check the purpose of any references to `.agents/guides/bootstrap.md` before redirecting them here. Remove the old file only after confirming it belongs to the original KIT and contains no project changes worth retaining.

Before removal, replace script calls in CI and preserve project materials. If a separate commit introduced the KIT, assess whether `git revert` can undo it. Otherwise remove only KIT files and references in shared documents. Preserve shared directories, history, ADRs, and user settings. Review the changes and report the result.
