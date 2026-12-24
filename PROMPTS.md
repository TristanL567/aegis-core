# AEGIS prompts

Copy a prompt, fill in the `<placeholders>`, and paste it into an agent
working in the target repo. After the bootstrap the repo carries AEGIS itself.

## Bootstrap

```text
Install AEGIS from https://github.com/TristanL567/aegis-core (branch main) into this repo. This setup step needs no ticket.
1. Clone it to a new, uniquely named temporary directory outside this repo and note its commit SHA.
2. Copy its AGENTS.md here. If AGENTS.md exists, replace its <!-- aegis:begin --> ... <!-- aegis:end --> block, or add the block at the top if there is none; keep everything else.
3. Copy each folder in its .claude/skills/ into .claude/skills/ here, replacing only skills with the same name, and copy its .claude/agents/ux-persona.md into .claude/agents/ here (create the folder if missing).
4. If CLAUDE.md exists and doesn't contain @AGENTS.md, add that line at its top; if there is no CLAUDE.md, create CLAUDE.md containing only @AGENTS.md.
5. Run `python <clone>/tools/install_hooks.py <clone> .` (or `py -3` instead of `python`) and show me its report. It installs the hooks, the test check tools/aegis_testcheck.py and, if missing, .github/workflows/aegis.yml, adds .gitignore entries, and keeps this repo's own hooks, settings and files.
6. If it added the workflow, replace the failing step of its tests job with this repo's own install and test commands, taken from its manifest, README or other workflows. Ask me if you can't find them.
7. Write the SHA to .aegis/VERSION. Tickets will go in .aegis/tickets/ and epics in .aegis/epics/.
8. Ask me whether agents may merge their own pull requests here, and say whether a merge starts a deploy. The default is no. Only if I say yes, give me the line `AEGIS merge: auto` to add to AGENTS.md myself, outside the AEGIS block.
9. Remove the temporary clone (it is not project data), show me the diff, and commit only when I ask.
```

If you install by pull request, its `aegis` check fails this once: the commit
has no ticket.

## Start work

For an issue, bug, feature or epic; the agent sizes it:

```text
Follow AGENTS.md for <issue URL or description>. human_gates: []
```

A ticket that already exists in `.aegis/tickets/`:

```text
Implement ticket <ID> per AGENTS.md.
```

## Start a design

For a screen, flow, or feature whose design is still open:

```text
Follow the design-track skill for <screen, flow, or feature>. Draft a design ticket with the write-ticket skill (kind: design, human_gates: [ticket, merge]) and show it to me. After I approve it, run the rounds, then stop at the merge gate with DESIGN.md, spec.md, findings.yaml, and decisions.md.
```

For a high-stakes design, add `Include a persona pass.` It costs about three
times as much as the standard inspection.

## Save a design preset

Run in aegis-core, to reuse a product's design conditions in later products:

```text
Follow AGENTS.md: as a ticket, save a design preset <name> from the <sections> of <repo path>/DESIGN.md into .claude/skills/design-track/presets/<name>.md. Keep only what is generic: no product names. Start it with what it is for and when not to use it, and keep DESIGN.md's section headings.
```

## Validate

After you changed something by hand:

```text
Start a fresh subagent that did not write this change and have it follow .claude/skills/validate/SKILL.md for ticket <ID>: worktree <path>, base ref <ref>, originating request "<issue text>", already-modified files <paths or none>. Report its verdict unchanged.
```

For an epic branch, say `in epic mode for epic <EPIC-ID>` instead of
`for ticket <ID>`.

## Ask for human gates

In any prompt, use `human_gates: [ticket]` (you approve the ticket before work
starts), `[merge]` (you approve before the branch merges) or both, or label
the GitHub issue `aegis:gate-ticket` or `aegis:gate-merge`. What always stops
for you is under "Human gates" in [`AGENTS.md`](AGENTS.md).

## Update AEGIS from upstream

```text
Update AEGIS in this repo from https://github.com/TristanL567/aegis-core (branch main), as an AEGIS ticket. Clone it to a new, uniquely named temporary directory outside this repo and remove the clone afterwards. Replace only the <!-- aegis:begin --> ... <!-- aegis:end --> block in AGENTS.md, and every skill folder from aegis-core's .claude/skills/ (replacing same-named ones). Add or replace .claude/agents/ux-persona.md, creating .claude/agents/ if missing. Run `python <clone>/tools/install_hooks.py <clone> .` and include its report; it may change .claude/hooks/, .githooks/, tools/aegis_testcheck.py, .claude/settings.json, .gitignore, a missing .github/workflows/aegis.yml and the repo's commit-msg and post-commit hooks (for example .husky/commit-msg), so put those in the ticket's allowed_areas. If it added the workflow, fill in this repo's install and test commands. Write the new commit SHA to .aegis/VERSION, and summarize which rules changed.
```
