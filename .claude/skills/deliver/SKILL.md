---
name: deliver
description: Push an approved AEGIS ticket or epic branch, open its pull request, follow CI, and merge it where the repo has opted in. Use after a standalone ticket's commit or an APPROVED epic validation.
---

# Deliver

A standalone ticket gets one pull request; an epic gets one for
`aegis/<EPIC>`, after its validation. Without a GitHub remote or a signed-in
`gh`, stop at the commit and say so in the report.

The **approved commit** is one the validator returned `APPROVED` for: for an
epic, the commit it ran on; for a ticket, the one whose
`git rev-parse HEAD^{tree}` prints the tree noted before validating. Anything
else needs a new validation, and an override leaves the merge to the human.

Commit any merge with resolved conflicts as `[ID] Merge <branch>`: CI refuses
git's own subject there.

1. **Push** the approved commit, never to the default branch.
2. **Open** it with `gh pr create`: the title is the commit subject or the
   epic's `outcome`, the body the completion report.
3. **Follow CI** with `gh pr checks <n> --watch`. Checks can take minutes to
   appear; if none do, look for a conflict and merge the base in. If your
   change broke a check, write the ID of the ticket whose scope holds the fix
   to `.aegis/active-ticket`, fix, have a fresh subagent validate, add a new
   `[ID]` commit, validate an epic again, push. After three rounds, or for a
   red check with another cause, ask the human.
4. **Merge** only if all of this holds; else leave the pull request open and
   report which condition failed:
   - `AEGIS merge: auto` is a line of `AGENTS.md` on the default branch,
     outside the aegis block. Only the human adds it.
   - The pull request's head is the approved commit.
   - On it, at least one check passed, and none failed, was cancelled or is
     pending.
   - No ticket in it has the `merge` gate or a `manual_checks` entry.
   - Merging starts no deploy or release.
   - It changes none of the rules it is judged by: `AGENTS.md`, `.claude/`,
     `.githooks/`, `.github/workflows/`, `tools/aegis_testcheck.py`.

   `gh pr merge <n> --merge --match-head-commit <approved SHA>`, or
   `--squash` or `--rebase` if the repo requires it. Never use `--admin` or
   `--auto`. Then delete a ticket's merged branch and worktree; leave an
   epic's branch.

Add the link, the CI result and merged, or why not, to the report's `Notes`.
