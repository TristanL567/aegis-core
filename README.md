# AEGIS

> **Frozen:** replaced by [EasyProcess](https://github.com/TristanL567/EasyProcess).
> No new work here.

**Scoped, independently validated, traceable changes from AI coding agents.**

AI coding agents drift. They widen scope, refactor code nobody asked them to
touch, approve their own work, and report checks that never ran. AEGIS is a
short rule set that agents carry inside each repo. One prompt becomes a
ticket, a tested change that a second agent has validated, and a pull request
with green CI.

It's for developers who use Claude Code, Codex, or similar agents on real
codebases and want to control what changes without steering every step.

To use one part in another repo, type `Consider <part> from aegis-core
<link to CONSIDER.md>`; agents read [`CONSIDER.md`](CONSIDER.md) first.

## How to use

1. **Install, once per repo.** Paste the
   [bootstrap prompt](PROMPTS.md#bootstrap) into an agent working in your
   repo. It shows you the diff before anything is committed and keeps your
   own `AGENTS.md` text outside the AEGIS block.
2. **Start work** with a [start-work prompt](PROMPTS.md#start-work) or an
   issue. The agent stops only where it must and sends you a completion
   report. Do the manual checks it lists, then merge.
3. **Start a design** with the [design prompt](PROMPTS.md#start-a-design) when
   a screen, flow or feature is still open. It ends in a frozen spec that
   becomes a build epic.

By default you approve nothing before the merge. You can add
[human gates](PROMPTS.md#ask-for-human-gates); a design ticket always has
both. What always stops for you is listed under "Human gates" in
[`AGENTS.md`](AGENTS.md).

**Merging is yours unless you opt in.** Put the line `AEGIS merge: auto` in the
repo's `AGENTS.md`, outside the AEGIS block, and agents merge their own pull
requests under the conditions of the
[`deliver`](.claude/skills/deliver/SKILL.md) skill. Leave it out where a merge
deploys.

## How it works

```text
plan: epic, story or bug, tasks
│ gate "ticket"? human approves
v
failing test, then code <────┐
│  (testcheck --quick)       │
v                            │
validate (fresh subagent,    │
│  full test check)          │
├─ FIXES_REQUIRED ───────────┘
├─ BLOCKED ──> human decides
└─ APPROVED ─> commit
   │
   v
   pull request and CI
   ├─ opted in ──> agent merges
   └─ else ──────> human merges
```

The rules behind each step are in [`AGENTS.md`](AGENTS.md); the ticket and
epic formats, with examples, in
[`ticket-format.md`](.claude/skills/write-ticket/ticket-format.md).

## The parts

| Part | What it does |
| --- | --- |
| [`AGENTS.md`](AGENTS.md) | The whole workflow, always loaded. |
| [`write-ticket`](.claude/skills/write-ticket/SKILL.md) | Turns a request into a ticket or an epic, and asks instead of guessing. |
| [`validate`](.claude/skills/validate/SKILL.md) | The independent, blocking review. |
| [`deliver`](.claude/skills/deliver/SKILL.md) | Push, pull request, CI, and the opt-in merge. |
| [`design-track`](.claude/skills/design-track/SKILL.md) | A design ticket from brief to frozen spec. |
| [`ux-test`](.claude/skills/ux-test/SKILL.md) | Tests a prototype or build like a user, at phone and desktop width; [`ux-persona`](.claude/agents/ux-persona.md) is its optional screen-only subagent. |
| [`tools/aegis_testcheck.py`](tools/aegis_testcheck.py) | Compares a branch with its base in a pytest project: new tests red then green, old tests still passing, none weakened, no flakes, changed lines covered. `--quick` runs only the ticket's tests while coding. |
| Hooks | [`.claude/hooks/`](.claude/hooks/) blocks Edit/Write outside the ticket's scope (not shell writes) and `git stash`, and records the verdict. [`.githooks/`](.githooks/) refuses a commit without `[ID]` or that verdict and clears the active ticket after its commit. |
| [`tools/ci/aegis.yml`](tools/ci/aegis.yml) | The GitHub workflow: every commit in a pull request names its ticket and stays in its scope, and the repo's tests pass. |
| [`tools/install_hooks.py`](tools/install_hooks.py) | Installs the hooks, test check and workflow without switching off a repo's own hooks. |
| [`PROMPTS.md`](PROMPTS.md) | Prompts to copy: install, start, validate, gates, update. |

Once installed, a repo carries `AGENTS.md`, the skills, the persona agent, the
hooks, the test check and the workflow itself.

GitHub takes a workflow file from the pull request itself, so look at any
change under `.github/workflows/` before you merge it.

### Overriding the validator

Only you can let a commit through against the validator. Write the override
yourself in a terminal, as UTF-8 (Git Bash; in Windows PowerShell 5.1,
`> file` writes UTF-16, so use `Set-Content -Encoding utf8`):

```sh
echo "OVERRIDDEN <date> by <your name>: <finding>, <reason>" > .aegis/verdicts/<ID>
```

### As a Claude Code plugin

This repository is also a Claude Code plugin, `aegis`, and its own
marketplace:

```text
/plugin install aegis --marketplace TristanL567/aegis-core
```

It gives Claude Code the skills (as `/aegis:write-ticket` and so on) and the
`ux-persona` agent. It has no version number, so every commit to `main` is an
update. It brings no hooks and no `AGENTS.md`: those belong to the repo and
come from the bootstrap prompt. To add only the hooks, test check and workflow,
run `tools/install_hooks.py`, then fill in the workflow's test commands.

## Design

One product, two layouts: the parity rule is under "Design work" in
[`AGENTS.md`](AGENTS.md).

The product's design contract is `DESIGN.md` in your repo: breakpoints,
navigation, touch and input, formats, glossary. The first design ticket drafts
it from the [template](.claude/skills/design-track/DESIGN-template.md) and from
saved [presets](.claude/skills/design-track/presets/) such as `finance-eu`, and
you approve it.

```text
design ticket, gate "ticket"
│
v
prototype (one HTML file) <──┐
│                            │
v                            │
ux-test (fresh subagent)     │
│                            │
v                            │
decide each finding          │
├─ fix (max 3 rounds) ───────┘
└─ passes ─> gate "merge"
   freezes the spec, then
   write-ticket: build epic
```

The prototype never ships. AI test results are evidence, not user validation,
so the design ticket keeps a short real-user check for you.
