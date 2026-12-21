# AEGIS ticket format

A ticket lives in `.aegis/tickets/<ID>.yaml`.

```yaml
id: PROJ-012                  # uppercase letters, digits, hyphens; = file name
goal: The outcome, in one sentence.
context: >                    # why it matters, who it serves, and the design
  ...                         # intent or architecture boundary to keep
kind: feature                 # feature, bug, refactor, interface, env-upgrade,
                              # docs, test-only; see "Kinds" below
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
acceptance_criteria:          # each one objectively checkable; plain strings
  - id: AC1                   # are AC1, AC2, ... in order, or give id and text
    text: ...
tests:                        # the evidence; see "Tests block" below
  criteria_map:
    AC1: [tests/billing/test_invoice.py::test_vat_per_line]
verify:                       # commands the validator runs
  - pytest tests/billing
smoke:                        # how to start the dev environment, then what
  - Start the app with npm run dev on a free port   # to check in it;
  - Open /invoices/42; every line shows its VAT     # [] if nothing runs
manual_checks: []             # ordered checks only a human can do
```

## Short ticket

When the whole change can be stated in one sentence, a short ticket is
enough: `id`, `goal`, `allowed_areas`, `acceptance_criteria` and `verify`;
add `non_goals` or `must_not_touch` only if a neighbour is at risk. It is
still validated:

```yaml
id: PROJ-013
goal: The footer links to the privacy page.
allowed_areas: [.aegis/tickets/PROJ-013.yaml, templates/footer.html]
acceptance_criteria: [The footer has a link to /privacy labelled "Privacy".]
verify: ['grep -q "href=\"/privacy\">Privacy<" templates/footer.html']
```

## Acceptance criteria and IDs

A criterion is a plain string or a mapping with `id` and `text`, written in
the block form: `- id: AC1`, then `text: ...` on the next line. The ticket
reader doesn't read a flow mapping (`{...}`, such as `- {id: AC1, text: ...}`),
anywhere in a ticket: it is a setup error (exit 2) that names the line. Plain
strings get the IDs `AC1`, `AC2`, ... by position; use one form per ticket,
and give IDs when criteria may be reordered later. The `tests` block refers to
criteria by these IDs.

## Tests block

The `tests` block declares which tests prove the ticket. The paths are pytest
node IDs relative to the repo root (`tests/test_x.py::test_name`, or a file or
class to mean every test in it). `tools/aegis_testcheck.py --ticket <ID>`
reads it.

The script runs only in a pytest repo: pytest configured in `pyproject.toml`,
`pytest.ini`, `setup.cfg` or `tox.ini`, or a `conftest.py`. Elsewhere the
block still maps every criterion, with test IDs in the repo runner's own form,
the ticket's `verify` commands run those tests, and the validator reports the
check as not applicable (not a pytest repo).

```yaml
tests:
  criteria_map:               # criterion ID -> the tests that check it
    AC1: [tests/billing/test_invoice.py::test_vat_per_line]
    AC2:
      - tests/billing/test_invoice.py::test_rounding
  manual:                     # criterion ID -> why no test can check it
    AC3: a human compares the PDF with the template
  fail_to_pass:               # red on the base, green on the head
    - tests/billing/test_invoice.py::test_vat_per_line
  pass_to_pass: full          # or a list of node IDs
  reproduction:               # bugs only
    command: pytest tests/billing/test_invoice.py::test_vat_per_line
    observed_on_base: |       # the red output, recorded before the fix
      FAILED ...::test_vat_per_line - assert 0 == 19
  existing_tests_changed:     # tests that may change, each with its reason
    - path: tests/billing/test_totals.py
      reason: totals now include VAT per line
  size: small                 # small, medium or large
  diff_coverage_min: 90       # percent of changed lines covered
```

- `criteria_map` and `manual`: every criterion is in one of them. A
  criterion in neither fails the readiness check (V1), and so does a test in
  `criteria_map` that isn't collected (V2).
- `fail_to_pass`: the new or changed tests that must fail or error on the
  base (V3) and pass on the head (V4). A red caused only by an ImportError is
  reported as weak.
- `pass_to_pass`: `full` (the default) means every test that passed on the
  base. The script always checks that full set (V5); a list names the tests
  a reviewer should watch most.
- `reproduction`: for a bug, the command that shows it and what it printed
  on the base. A bug ticket without both fails V1.
- `existing_tests_changed`: the only test files, conftest files or snapshots
  whose changes are not flagged by the test-integrity check (V6); a
  directory ends with `/`. V6 compares base and head before any test runs,
  so a file a test writes isn't a change.
- `size`: how isolated the `fail_to_pass` tests are (V8). In `small`, any
  socket connection and `time.sleep` raise and fail V8, naming the call;
  `medium` allows `time.sleep` and connections to localhost only; `large`
  allows anything.
  No `size` or `large` leaves V8 not checked.
- `diff_coverage_min`: the percent of changed lines, branches included, the
  whole suite must cover on the head (V9). Default 90, also for a ticket
  without a tests block.

The script uses `fail_to_pass` and `existing_tests_changed` as it would
`--fail-to-pass` and `--allow-changed`. A `criteria_map` or `manual` that
isn't a mapping, or an `existing_tests_changed` entry without `path`, is a
setup error (exit 2), named, before any test runs. A ticket without a tests
block runs only V5, V6 and V9, plus V12 for kind `env-upgrade`.

Three checks need more than one run:

- V7: the `fail_to_pass` tests run 5 more times on the head in one process,
  each time in a new shuffled order from one seed, which the report gives
  (`--seed` repeats it). Any failure, error, skip or rerun in any run fails
  V7 and names the test and run; nothing reruns a failure into a pass. Not
  checked without `fail_to_pass`.
- V8: checked in those same 5 runs.
- V9: the head run goes under coverage.py with branch coverage and
  diff-cover compares it with the base, counting committed, staged,
  unstaged and untracked changes. If coverage or diff-cover isn't
  installed for the Python running the script, V9 is not checked and names
  the missing tool; the script never installs either. Every Python file in
  the repo counts, tests included. When the change has no lines coverage
  measures, V9 passes; when coverage recorded nothing at all, it is not
  checked.

Not checked means the check didn't run: it neither passes nor fails the
ticket, and the validator names it as skipped.

## Environment block (env-upgrade)

A `kind: env-upgrade` ticket (a runtime, dependency or image upgrade)
changes no application code, so instead of fail-to-pass it proves outcome
parity: the same tests pass in the old and the new environment. It needs an
`environment` block:

```yaml
environment:
  base_python: C:/Python310/python.exe   # the old environment's interpreter
  head_python: .venv-new/bin/python      # the new one: a path, or a command
                                         # such as `uv run --no-project --python 3.13 python`
  lock: uv.lock                          # uv.lock, or a hashed requirements file
  allowed_changes: [requests, urllib3]   # the only packages whose versions may change
  warnings_as_errors: true               # the default
```

- `base_python`, `head_python`: interpreters that already exist and have
  pytest; a relative path is relative to the repo root. The script never
  creates an environment or installs an interpreter; a missing one, or one
  without pytest, is a setup error (exit 2), and so is an env-upgrade
  ticket without both fields.
- V12 runs the full suite on the base under `base_python` and on the head
  under `head_python`. Any test that passed on the base and fails, errors,
  is skipped or is missing on the head fails V12, listed. So does a base
  run under `base_python` in which no test passes, since parity would then
  prove nothing. The report gives both interpreters' versions and both
  runs' collection errors.
- `lock`: V12 compares the file between base and head. Any package whose
  version changed, was added or was removed and isn't in `allowed_changes`
  fails V12, named; names compare case- and `-_.`-insensitively. Without
  `lock`, only parity is checked. Only a file named `uv.lock` or a `.txt` or
  `.in` requirements file is read; any other lock is reported as not
  checked, and so is V12 unless parity fails it.
- `warnings_as_errors`: the head run uses `-W error` and
  `filterwarnings = error`, which replaces the project's own filters, so a
  warning the new environment raises fails its test. With `false` the
  project's filters apply.
- A new `ignore` entry in `filterwarnings` (in `pyproject.toml`,
  `pytest.ini`, `setup.cfg` or `tox.ini`) hides the next break, so V6 flags
  it like a new skip, for every kind, unless its file is in
  `existing_tests_changed`.
- The regular base and head runs (V5, V9) still use the Python running the
  script.

Container image tests, infrastructure-as-code tests and canary runs are not
run by the script: put them in `smoke` when they run in a private
environment, else in `manual_checks`.

## Kinds

`kind` says what the ticket must prove. Without `kind`, a ticket is read as
before and stays valid, and so does a short ticket.

| kind | must prove | requires | existing tests may change |
|---|---|---|---|
| feature | new behavior: tests red on base, green on head | `tests` with `criteria_map`, `fail_to_pass` | only those in `existing_tests_changed` |
| bug | the bug, then its fix | the same, plus `reproduction` | only those in `existing_tests_changed` |
| refactor | unchanged behavior: every test passing on base still passes | nothing more; `fail_to_pass` stays empty | no |
| interface | the new contract (API, CLI, schema, file format) | nothing more; `criteria_map` and `fail_to_pass` advised | those for the old contract, listed |
| env-upgrade | the same tests pass in the old and new environment | `environment` (V12) | no |
| docs | the text says what the criteria say | nothing more | no |
| test-only | the new tests pass and check real expected values | nothing more | only those listed |

A design ticket (`kind: design`) adds `appetite`, `personas` and `tasks`;
see the `design-track` skill.
