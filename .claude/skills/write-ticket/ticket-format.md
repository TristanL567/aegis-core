# AEGIS ticket and epic format

A story or a bug is one ticket, `.aegis/tickets/<ID>.yaml`, and one commit.
Tasks are steps inside it, never tickets of their own.

```yaml
id: PROJ-012                  # uppercase letters, digits, hyphens; = file name
kind: feature                 # see "Kinds"
goal: The outcome, in one sentence.
story: An accountant wants VAT per invoice line, to reconcile without a calculator.
context: >                    # the design intent or architecture boundary
  ...                         # to keep
epic: null                    # epic ID if the ticket belongs to one
depends_on: []                # ticket IDs or conditions; [] means none
human_gates: []               # ticket, merge; [] means fully automatic
allowed_areas:                # the only paths you may change
  - .aegis/tickets/PROJ-012.yaml
  - src/billing/              # trailing / = directory prefix; no globs
  - tests/billing/test_invoice.py
must_not_touch:               # wins over allowed_areas
  - src/billing/migrations/
non_goals:                    # adjacent work that is explicitly out of scope
  - ...
acceptance_criteria:          # each one checkable, with an example
  - id: AC1
    text: A line of 100.00 at 20% shows 20.00 VAT.
tests:                        # the evidence; see test-reference.md
  criteria_map:
    AC1: [tests/billing/test_invoice.py::test_vat_per_line]
  fail_to_pass: [tests/billing/test_invoice.py::test_vat_per_line]
tasks:                        # the steps, in order
  - Write test_vat_per_line and see it failing.
  - Compute VAT per line and show it.
verify:                       # commands the validator runs
  - pytest tests/billing
smoke:                        # how to start the dev environment, then what
  - Start the app with npm run dev on a free port   # to check in it;
  - Open /invoices/42; every line shows its VAT     # [] if nothing runs
manual_checks: []             # ordered checks only a human can do
```

- `story` (features): who wants what, and why. A bug has `reproduction` in
  its `tests` block instead: how to show it, expected against actual.
- `tasks` (optional): the implementer's checklist. For a feature or bug the
  first task is the failing test. Tasks guide the work; the validator judges
  the criteria.
- The `tests` block, its checks and the `environment` block are described in
  `test-reference.md`; read it when you write either block.

## Short ticket

When the whole change can be stated in one sentence, `id`, `goal`,
`allowed_areas`, `acceptance_criteria` and `verify` are enough; add
`non_goals` or `must_not_touch` only if a neighbour is at risk. It is still
validated:

```yaml
id: PROJ-013
goal: The footer links to the privacy page.
allowed_areas: [.aegis/tickets/PROJ-013.yaml, templates/footer.html]
acceptance_criteria: [The footer has a link to /privacy labelled "Privacy".]
verify: ['grep -q "href=\"/privacy\">Privacy<" templates/footer.html']
```

## Criteria and IDs

A criterion is a plain string or a mapping with `id` and `text`, in the block
form shown above. A flow mapping (`{...}`, such as `- {id: AC1, text: ...}`)
anywhere in a ticket is a setup error (exit 2) that names the line. Plain
strings get the IDs `AC1`, `AC2`, ... by position; use one form per ticket,
and give IDs when criteria may be reordered later. The `tests` block refers to
criteria by these IDs.

## Epic

Work that needs more than one ticket gets `.aegis/epics/<ID>.yaml`. Its tickets
name it in `epic`. The epic branch starts with one commit, `[<EPIC>] Plan`,
holding only these files, made before any ticket is active:

```yaml
id: PROJ-E2
outcome: Accountants close the month from the app, without a spreadsheet.
for: Accountants at small firms.
why: Month-end takes two days, mostly copying VAT by hand.
out_of_scope: [Payroll, Changing the PDF layout]
stories:                      # tickets in order: usable on their own,
  - PROJ-012                  # riskiest first
  - PROJ-014
done_when: pytest tests/e2e/test_month_end.py   # one end-to-end check
```

`done_when` is a command, or steps a validator can follow, that shows the
outcome itself and not just that each ticket passed.

## Kinds

`kind` says what the ticket must prove. A ticket without `kind`, such as a
short one, stays valid.

| kind | must prove | requires | existing tests may change |
|---|---|---|---|
| feature | new behavior: tests red on base, green on head | `tests` with `criteria_map`, `fail_to_pass` | only those in `existing_tests_changed` |
| bug | the bug, then its fix | the same, plus `reproduction` | only those in `existing_tests_changed` |
| refactor | unchanged behavior: every test passing on base still passes | nothing more; `fail_to_pass` stays empty | no |
| interface | the new contract (API, CLI, schema, file format) | nothing more; `criteria_map` and `fail_to_pass` advised | those for the old contract, listed |
| env-upgrade | the same tests pass in the old and new environment | `environment` (V12) | no |
| docs | the text says what the criteria say | nothing more | no |
| test-only | the new tests pass and check real expected values | nothing more | only those listed |

A design ticket (`kind: design`) adds `appetite`, `personas` and `tasks`, the
users' key tasks; see the `design-track` skill.
