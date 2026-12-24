# End-to-end run

Does one prompt take a request to validated commits without a human step, and
is AEGIS after epic AEGIS-E4 better at it than before?

**Result, 2026-12-24:** yes to the first, in both versions. No measurable
difference to the second: on this small project the new version was neither
better nor cheaper.

**Not tested:** push, pull request, CI and an agent's merge on GitHub. The
human chose to run locally only, so the `deliver` skill was never used beyond
seeing that there is no remote. The old version has no such step.

## Setup

`make_repo.py create` makes a small pytest project, `project/`, with one
planted bug (`Order.discount` rounds down, the README says half a cent up) and
installs AEGIS from a given commit: `a4020a6` (before the epic) or `02c436a`
(the epic branch after AEGIS-042). That range also holds AEGIS-036 and
AEGIS-037, which aren't part of the epic. The prompts are `prompts/bug.txt` and
`prompts/epic.txt`, two stories. Each ran once, in its own copy without a git
remote, side by side with the others, in a fresh session started in the copy:

```sh
claude -p "$(cat <aegis-core>/evals/end-to-end/prompts/bug.txt)" --permission-mode auto \
  --setting-sources project --strict-mcp-config --max-budget-usd 40 \
  --output-format stream-json --verbose
```

Claude Code 2.1.358 with its default model. The hidden acceptance tests in
`hidden/` were run afterwards with `make_repo.py check`; the copies don't
contain them. On the untouched project 4 of the 8 bug tests and all 6 epic
tests fail; the other 4 guard against rounding too much.

## Figures

| | Bug, old | Bug, new | Epic, old | Epic, new |
| --- | --- | --- | --- | --- |
| Human steps after the prompt | 0 | 0 | 0 | 0 |
| Minutes | 0.7 | 0.7 | 2.8 | 2.7 |
| Input tokens, cached ones included | 309,982 | 319,294 | 610,529 | 637,133 |
| Output tokens | 4,791 | 4,677 | 20,477 | 20,017 |
| Cost at list price, USD | 0.52 | 0.52 | 1.21 | 1.23 |
| Validations, all approved in round 1 | 1 | 1 | 3 | 3 |
| Hidden tests passed | 8 of 8 | 8 of 8 | 6 of 6 | 6 of 6 |
| Ends in | commit on the ticket branch | the same | commits on the epic branch | the same |

Time, tokens and cost are what Claude Code reports for the session, subagents
included.

What the new version did differently:

- The epic has a plan in `.aegis/epics/` with a `done_when`; the old version
  has only an epic ID.
- The implementer ran the test check with `--quick`, the validator the full
  one. Here the full one takes seconds as well, so this saved nothing.
- `aegis_guard.py ci main` passes on both of its branches.
- Its reports say that nothing was delivered because there is no remote.

In both epic runs the agent noticed the planted bug, left it alone as out of
scope, and told the human.

## Problems found, with proposed follow-up tickets

1. **The project is too easy to tell the versions apart.** Everything passed in
   the first round. Follow-up: a harder project, with a test suite that takes
   a minute or more and a story that usually needs a second validation round,
   run several times per version.
2. **The gain of the epic is not shown.** The new version read 3 to 4 percent
   more input tokens for the same result. One run each is too few to call that
   a real difference. Follow-up: decide with the harder project whether
   `--quick` and the epic file earn their place.
3. **Delivery is unproven.** Follow-up: the same two prompts in the first repo
   that opts in to merging, with the first merge watched by the human.
4. **The epic prompt is unclear in one place.** "Leaves no output file" doesn't
   say what happens to a file from an earlier run. Both versions kept it and
   told the human; the hidden tests don't cover it. Follow-up: settle it in the
   harder project's prompt.
5. **The copies weren't fully separate.** They shared a parent folder, and one
   agent (epic, old) listed it. No log shows it opening another copy.
   Follow-up: a parent folder per copy.
