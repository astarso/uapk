# Git and code review

## Working branch

Run `git status --short`, `git branch -vv`, and `git worktree list`. Identify the main branch from project settings. Check it against the remote if you have access and permission.

After the initial commit, work on a separate branch. Never change the main branch directly, bypass review, force an update, or delete it. Leave branch protection intact. Preserve other people's work. Do not switch branches in an occupied worktree with pending changes, reset it, or rewrite someone else's history.

## Commits

Follow project conventions for language, branch names, and commit format. Explain what changed and why. Review the file list and run `git diff --cached` and `git diff --cached --check`. Exclude secrets and private data. Preserve authorship and run all hooks. You may use the [merge request template](../templates/MR.md).

## Merging

- An independent reviewer checks the changes and test results against the requirements. Include the full SHA in the [review](../templates/REVIEW.md). If policy version 2 verification is used, record the acceptance or rejection with `verify.py review` bound to the report hash and SHA. If the commit changes, recheck affected areas and confirm the final revision.
- The owner defines required checks and the trusted baseline. Changes to acceptance tests, CI, requirements, reference data, and verification scripts require [separate assessment](../guides/verification.md).
- If CI or external approval is unavailable, only the owner may approve independent review and local checks as a substitute. Record skipped CI runs as `NOT_RUN`.
- An authorized contributor may merge once all required checks pass and all blockers are resolved. Verify the actual SHA and integration result against the remote repository.
