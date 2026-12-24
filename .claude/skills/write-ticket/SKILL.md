---
name: write-ticket
description: Draft an AEGIS ticket, or an epic of ordered tickets, from an idea, bug report, or feature request, with explicit file scope, checkable acceptance criteria, and real verification commands. Use before any implementation when no ticket exists, or when the user asks to plan, scope, break down, or ticket work. Asks clarifying questions instead of guessing intent.
---

# Write Ticket

Turn a request into a ticket a validator can check and, when asked, a human
can approve. `ticket-format.md` beside this file has the ticket, short ticket
and epic formats and the kinds; `test-reference.md` has the `tests` and
`environment` blocks. This skill only plans: don't edit project code.

## 1. Ground it in the code

Before drafting, read enough of the project to name real things:

- the files the change will touch, and their tests;
- the project's own test, lint and type-check commands, from its manifest,
  `Makefile`, CI config or README;
- risky neighbors: migrations, public interfaces, generated files, lockfiles,
  shared configuration.

## 2. Ask before guessing

Stop and ask when any of these hold:

- plausible designs would behave differently for the user or the
  architecture;
- the user, workflow, or outcome the change serves isn't stated;
- a domain term is ambiguous or used inconsistently;
- the module or layer boundary the change must respect is unclear;
- the request is vague: "improve", "clean up", "add support for", "handle edge
  cases".

Ask the fewest questions that remove the ambiguity, at most five, each with a
recommended answer. Never write an implementation-ready ticket on guessed
intent. Draft the part that is clear and list the open questions for the rest.

**Design tickets.** When the request is for a new screen, flow, or app
feature whose design is still open, draft a design ticket (`kind: design`,
always `human_gates: [ticket, merge]`; see the `design-track` skill)
instead of implementation tickets. Your questions must cover these points:
- who uses it: personas from `.aegis/personas.yaml`, or three drafted
  personas for the human to confirm;
- the 3 to 5 key tasks, and what success looks like for each;
- the data it shows: realistic ranges, and the empty, error, and extreme
  cases;
- devices and fidelity: phone, desktop, and what the prototype must show;
- the no-gos and the appetite.

When you turn a frozen `spec.md` into an epic, give every ticket
`design_ref: <ID>#<flow>`. Give the epic's last ticket a `smoke` step that
runs the `ux-test` inspection on the served build, covering the spec's tasks
at 390x844 and 1440x900.

## 3. Size and slice it

One ticket is one story or bug: a diff a human can review in a few minutes.
Split when there are more than about five acceptance criteria, when
`allowed_areas` spans unrelated modules, or when one part could ship alone.
Steps that only make sense together are `tasks`.

More than one ticket is an epic. Write its file first:

1. **Outcome first:** what is different for whom, and `done_when`, the one
   end-to-end check that shows it. What it doesn't need goes in
   `out_of_scope`.
2. **Slice through the layers.** Each story delivers something a user or
   caller can use on its own: "export one invoice", not "add the export
   table". A purely technical story needs a later story that uses it; say
   which.
3. **Riskiest first:** the unknown API, the unproven design. Prefer a first
   story that is the thinnest path working end to end.
4. **Order it:** sequential IDs, and `depends_on` only for real dependencies,
   so the others can run in parallel.

## 4. Write the fields

- `id`: `<PREFIX>-<NNN>`, with the prefix used in `.aegis/tickets/` and the
  next free number.
- `kind`: what the ticket must prove; pick it from the format's table. Leave
  it out only for a short ticket.
- `goal`: the outcome, not the activity. "Invoices show VAT per line", not
  "update invoice code".
- `story`: for a feature, who wants what and why, in one sentence.
- `context`: the design intent or architecture boundary the implementation
  must keep, and why the work matters if `story` doesn't say it.
- `human_gates`: from the human's words or an issue label. Default `[]`;
  never invent a gate, and never drop one they asked for.
- `allowed_areas`: as narrow as you can name, in real paths: directories end
  with `/`, no globs. Always include the ticket's own file and the tests the
  change needs.
- `must_not_touch`: the risky neighbors from step 1, inside or next to
  `allowed_areas`.
- `non_goals`: the adjacent work a helpful agent would be tempted to do.
- `acceptance_criteria`: each one checkable by reading the diff or running a
  command. Name behavior, not effort: "returns 422 with field errors for
  invalid input", not "handles errors".
- `tests`: for each criterion, write one concrete example, an input and the
  output it must give ("`add(2, 3)` returns `5`"), and name the test that
  checks it in `criteria_map`. A criterion no test can check gets a reason
  under `manual`. One with neither is a question for the human. List the new
  tests under `fail_to_pass`; for a bug, fill `reproduction.command` now; the
  implementer's red run fills `observed_on_base`. Name every existing test the
  change may alter in `existing_tests_changed`, with its reason.
- `tasks`: the steps, when their order matters.
- `verify`: commands that exist in this project and cover the criteria,
  including the new tests.
- `smoke`: ordered steps that start the dev environment and check the change
  in it, on a free port with a per-ticket database. `[]` when there is nothing
  to run.
- `manual_checks`: only what a human has to look at, such as UI, real data, or
  external systems. `[]` if none.

**UI tickets.** If the change touches what users see, add two acceptance
criteria and one smoke step:
- each touched task works at 390x844 and at 1440x900, with the same
  information and actions;
- labels match the glossary in `DESIGN.md`;
- a `smoke` step that checks both widths.

Without a `DESIGN.md`, keep the first criterion and propose a design ticket
to create it.

## 5. Check, then present

Before showing the ticket, confirm:

- every path in `allowed_areas` exists, or is a new file under a directory
  that exists;
- no `must_not_touch` entry blocks a file the work needs;
- every `verify` command runs today (run each once; failures caused by the
  missing change are expected) and needs no file outside `allowed_areas`;
- no `smoke` step uses a fixed port or shared data;
- every criterion has an example and a `verify` command, `smoke` step or
  manual check; with a `tests` block, it is in `criteria_map` or `manual`;
- an epic's `stories` lists exactly the tickets that name it, and their
  criteria together make `done_when` pass;
- nothing in `goal` or `acceptance_criteria` depends on an unanswered question.

Present the ticket as YAML; for an epic, the epic first, then each ticket.
Commit an epic's files as its Plan. Then create the first ticket's worktree,
save a standalone ticket there, and write the ID to its `.aegis/active-ticket`:
once set, it blocks other commits. If
`human_gates` includes `ticket`, save only after the human approves, and don't
implement in the same turn unless told to; otherwise go on with the loop.
