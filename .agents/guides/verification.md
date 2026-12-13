# Project verification

`verify.py` runs commands from [verification.json](../verification.json) and records results for a specific commit. You need Python 3.10 or later and Git. Install project dependencies separately.

## Configuration

Start with the [example](../examples/verification.example.json). Supply your own requirements, paths, and commands.

| Field | Value |
|---|---|
| `version` | File format version, currently `1` |
| `state` | `draft` during setup and `configured` after approval |
| `requirements` | A unique `id`, a `source`, a `description`, and a verification `method` for each requirement |
| `checks` | Commands and the requirement IDs they verify |
| `protected_paths` | Files and directories whose changes require separate review |

Use `machine` for automated checks and `manual` for human review. If both apply, split the requirement into two criteria. Each automated criterion needs at least one command. The reviewer assesses manual criteria separately.

The following example checks one criterion in a Python project.

```json
{
  "id": "storage",
  "argv": ["python3", "-B", "-m", "unittest", "tests.test_storage.StorageContract.test_atomic_publish"],
  "cwd": ".",
  "timeout_seconds": 120,
  "tier": "fast",
  "requirements": ["R-EX-01"]
}
```

- Put each argument in a separate `argv` element. The script does not interpret pipelines, redirection, or shell variables. Use trusted commands and arguments.
- Set `cwd` relative to the project root. Specify an integer timeout from 1 to 86400 seconds.
- The `fast` profile runs only fast checks. Define at least one. The `full` profile runs both groups.
- Set `requirements` to a nonempty list of automated criterion IDs. Confirm that the command actually runs those tests and returns a nonzero exit code on failure. Check what happens when the test selection is empty.

Include both `AGENTS.md` and `.agents` in `protected_paths`. Add requirements, acceptance tests, reference data, CI configuration, and build scripts. If the decision registry lives outside `docs/adr`, specify its actual path.

## Running checks

Run commands from the project root. Before running `full`, set `BASE_SHA` to the full SHA of the trusted commit the reviewer selected. It must be an ancestor of the commit under test. Use a new directory outside the repository for each run.

```sh
python3 .agents/tools/verify.py validate
python3 .agents/tools/verify.py run --profile fast --out ../checks-fast-01
python3 .agents/tools/verify.py run --profile full --base "$BASE_SHA" --out ../checks-full-01
```

`validate` checks the file structure without running commands. It returns `2` for a draft and `0` for a valid `configured` policy. The owner retains authority to approve requirements.

| Exit code from `run` | Result | What to inspect |
|---|---|---|
| 0 | `PASS` | Commands included in the selected profile and remaining manual criteria |
| 1 | `FAIL` | Exit code, timeout, and log for the failed command |
| 2 | `BLOCKED` | Reason in the command output or `report.json` |

Run project tests directly while editing. A report tied to a SHA requires a clean working tree. Use a complete repository copy without `replace` refs, `skip-worktree`, `assume-unchanged`, or the environment variables `GIT_DIR`, `GIT_WORK_TREE`, `GIT_COMMON_DIR`, and `GIT_INDEX_FILE`. Leave other people's indexes untouched.

## Reports

The `--out` directory contains `report.json` and a log for each command that ran. The report includes commit and base SHAs, policy and script hashes, commands, statuses, durations, exit codes, and log hashes.

Inspect `profile`, entries marked `NOT_RUN`, and `manual_requirements`. For example, a client build may pass in `fast` while API compatibility still needs testing in `full`. The field `integration_authorized` is always `false`. Merging requires independent acceptance.

A failed run may produce no report. Save the exit code and stderr. Discard reports that are corrupt, refer to a different SHA, or contradict the exit code.

## Verification in CI

1. Obtain the current protected baseline and the candidate commit. Verify their origins. Use `verify.py` and the policy from the trusted baseline. Prevent candidate code from modifying either file.
2. Run commands in a disposable environment without secrets, write tokens, or production access. Limit network access, processes, time, memory, and disk usage. Record tool, dependency, image, and input versions along with environment settings.
3. Supply paths through CI configuration. Keep the output directory under the reviewer's control.

```sh
python3 "$TRUSTED/.agents/tools/verify.py" \
  --root "$CANDIDATE" --policy "$TRUSTED/.agents/verification.json" \
  run --profile full --base "$BASE_SHA" --out "$EVIDENCE_DIR"
```

Store the report and logs in protected storage. Keep secrets out of command arguments and output. For critical checks, ensure the tests, reference data, and runtime environment are independent of the candidate. Verify the SHA and manual criteria before merging. Repeat verification whenever the candidate changes. Check the final commit and end-to-end scenarios after merging.

### Changes to protected files

The script blocks a normal run if protected files differ from the baseline. An independent reviewer examines the changes, runs previous checks where applicable, and tests new checks against known good and bad inputs. Update the trusted baseline only after approval. Never substitute the candidate SHA for the baseline to bypass a refusal. If CI is unavailable, agree on a local alternative with the owner and record CI as `NOT_RUN`.

## Limitations

- The policy and task plan must be regular UTF-8 files of at most 4 MiB each. A BOM is allowed. Path comparisons are case-sensitive and Git filenames use UTF-8. Use literal paths without `*`, `?`, `[`, `.git` components, or trailing periods or spaces. Check separately for collisions on case-insensitive file systems. Command IDs must be unique regardless of case and must avoid Windows device names.
- The script checks Git state and the integrity of inputs and logs at specific times. It may miss ignored files, temporary changes reversed between checks, and changes made after the report was written. Hashes cannot establish authorship.
- Commands inherit the process environment and permissions. CI provides isolation. On timeout, the script terminates the process group on POSIX and the direct child on Windows. Detached processes require external supervision.
