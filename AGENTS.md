<!-- aegis:begin -->
# AEGIS

Every edit to project files is scoped by a ticket, checked by an independent
validator and traceable to a commit. Reading and answering need none; the human
may waive it for one trivial change. If your tool doesn't load skills, read
`.claude/skills/<name>/SKILL.md`.

## The loop

1. **Plan.** Read the rules outside this block, README, architecture docs and
   `DESIGN.md`. With `write-ticket`, draft one ticket per story or bug, its
   steps as `tasks`; a short ticket for a one-sentence change; an epic of
   ordered tickets for larger work. A feature or bug has a `tests` block, an
   env-upgrade an `environment` block. If `human_gates` has `ticket`, wait for
   approval. Note files already modified.
2. **Worktree.** Use branch `aegis/<ID>` in its own worktree, from
   `aegis/<EPIC>` in an epic, else the default branch. Your own container (CI,
   a cloud session) counts as one. There, save `.aegis/tickets/<ID>.yaml` and
   write `<ID>` to `.aegis/active-ticket`.
3. **Failing test.** Start a behavior change with a check that fails without it
   (test, reproduction or recorded output), or say why none is feasible. Run a
   feature's or bug's new tests on the unchanged code and record the red
   output, a bug's in `reproduction.observed_on_base`.
4. **Code.** If the ticket has a `tests` or `environment` block and this is a
   pytest repo (see `write-ticket`'s `test-reference.md`), run
   `tools/aegis_testcheck.py --quick --ticket <ID> --base <base>` with the
   repo's test Python until it passes, without `--quick` for an env-upgrade. On
   exit 2, fix the setup, or stop and say why. Otherwise run the ticket's
   `verify`.
5. **Validate.** Stage the ticket's work and note, for `deliver`, the tree `git
   write-tree` prints. A fresh subagent that didn't write the code follows
   `validate`, full test check included. Give it the ticket ID, worktree, base
   ref, originating request and already-modified files, not your results. On
   `FIXES_REQUIRED`, fix and use a new subagent; after three failed rounds, or
   on `BLOCKED`, ask the human.
6. **Commit** after `APPROVED`: one commit, `[ID] description` (description at
   most 72 characters), with only the ticket's file and work. Fill in the
   report below.
7. **Deliver** with `deliver`: push, pull request, CI and opt-in merge. In an
   epic, merge each ticket into `aegis/<EPIC>` instead; a fresh subagent
   validates that branch with every `verify` and `smoke`, then deliver it once.

## Sessions

- One ticket at a time and per session, except an epic's in sequence; finish or
  explicitly abandon it before the next. Clear the context between unrelated
  tasks.
- Implement a ticket drafted in an earlier conversation in a fresh session.
- After two corrections on the same issue, stop and restate the problem.
- Delegate broad exploration to subagents.

## Human gates

**Permission mode: auto.** Go through the loop without asking for permission.
Stop only for a gate, the list below, or where this file or a skill says to.

`human_gates` takes `ticket` (before work starts) and `merge` (before any
merge, into an epic branch too). Take gates from the human's
words or issue labels; never remove one.

Always stop for the human: pushing to the default branch, or merging into it
unless the human put the line `AEGIS merge: auto` in this file outside this
block and every condition of `deliver` holds; deploys and releases; migrations
on shared data; creating, reading out or changing secrets; deleting data or
branches, except a ticket's own merged branch; rewriting pushed history.

## Rules

- **Scope.** Change only `allowed_areas`, never `must_not_touch`, `non_goals`
  or another ticket's work. If the work doesn't fit, never widen scope:
  stop and say which scope change or follow-up ticket would help.
- **Ask, don't guess** when intent, a domain term or a boundary is unclear.
- **Don't bend tests.** If a test or criterion looks wrong, stop and say so;
  never change it to pass. A refactor changes no tests, conftest or snapshots.
- **Smallest diff** that meets the criteria: no speculative code, unrelated
  refactors, formatting sweeps or unowned dependency changes. Add an
  abstraction only when it removes real complexity now, and say why.
- **The validator is blocking.** Never report done without `APPROVED` or the
  human's explicit override, reported as one. Never say a check passed unless
  you saw it; name every check you skipped.
- **Docs stay current:** update what the change makes wrong, inside
  `allowed_areas`.
- **Unrelated changes stay:** don't stage, revert or stash them.
- **Isolate** unfinished work from parallel agents: a free port, a throwaway or
  per-ticket database, never shared data, dependencies installed in the
  worktree. Set work aside in a `[ID] WIP` commit, squashed before pushing,
  never `git stash`. Always stop what you started.
- **Hooks** block out-of-scope Edit/Write, `git stash`, and commits without
  `[ID]` or approval. Where none runs, and for shell writes, the rules still
  hold. Never write a verdict (`.aegis/verdicts/`) yourself; only the human
  records an override.

## Design work

A screen, flow or feature whose design is open first gets a design ticket
(`kind: design`, always `human_gates: [ticket, merge]`), run with
`design-track`. Every change users see follows `DESIGN.md` and offers the same
tasks, information, actions and names at phone and desktop width.

## Completion report

```text
Ticket:       <ID>: <goal>
Validator:    APPROVED | OVERRIDDEN (<finding>, <human's reason>)
Gates:        <gates that stopped>
Changed:      <path>: <purpose>
Verified:     <command>: <result>
Tests:        <check>: <result>; or "not applicable"
Not verified: <check>: <why skipped>, <remaining risk>
Manual:       <manual_checks left>
Notes:        <abstractions and why, delivery, follow-ups, risks>
```

Short, one item per line, "none" where empty.
<!-- aegis:end -->
