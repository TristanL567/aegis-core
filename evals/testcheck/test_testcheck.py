"""Tests for tools/aegis_testcheck.py on real git repositories.

Run: uv run --no-project --with pytest --with coverage --with diff-cover python evals/testcheck/test_testcheck.py
(the script runs the target repo's tests with this interpreter's pytest).
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

CORE = Path(__file__).resolve().parents[2]
SCRIPT = CORE / "tools" / "aegis_testcheck.py"

CALC = "def add(a, b):\n    return a - b  # bug\n\n\ndef sub(a, b):\n    return a - b\n"
CALC_FIXED = CALC.replace("a - b  # bug", "a + b")
TESTS = (
    "from calc import add, sub\n\n\n"
    "def test_sub():\n    assert sub(3, 1) == 2\n    assert sub(1, 1) == 0\n\n\n"
    "def test_add_zero():\n    assert add(0, 0) == 0\n"
)
NEW_TEST = "\n\ndef test_add_fix():\n    assert add(2, 3) == 5\n"
FIX_ID = "tests/test_calc.py::test_add_fix"

# A feature ticket with every field of the tests block.
FULL_TICKET = """id: T-1
goal: add() adds.
kind: feature
allowed_areas:
  - calc.py
  - tests/
acceptance_criteria:
  - id: AC1
    text: "add(2, 3) returns 5"   # an example
  - id: AC2
    text: The README says so.
tests:
  criteria_map:
    AC1: [tests/test_calc.py::test_add_fix]
  manual:
    AC2: a human reads the README
  fail_to_pass:
    - tests/test_calc.py::test_add_fix
  pass_to_pass: full
  existing_tests_changed:
    - path: tests/test_calc.py
      reason: test_sub's second assert duplicated the first
  size: small
  diff_coverage_min: 90
verify: [pytest]
"""
PLAIN_TICKET = """id: T-1
goal: add() adds.
kind: feature
acceptance_criteria:
  - add(2, 3) returns 5
  - "sub still subtracts: sub(3, 1) == 2"
tests:
  criteria_map:
    AC1: [tests/test_calc.py::test_add_fix]
    AC2:
      - tests/test_calc.py::test_sub
  fail_to_pass: [tests/test_calc.py::test_add_fix]
"""
NO_TESTS_TICKET = """id: T-1
goal: add() adds.
context: >
  Folded text: with a colon.
acceptance_criteria: [add(2, 3) returns 5]
verify: [pytest]
"""

BASE_VERSION = tuple(sys.version_info[:2])


def other_python():
    """(command, version) of an installed Python other than this one that uv can give pytest, or None.
    uv never downloads an interpreter here."""
    if not shutil.which("uv"):
        return None
    for version in ("3.14", "3.13", "3.12", "3.11", "3.10"):
        if tuple(map(int, version.split("."))) == BASE_VERSION:
            continue
        command = f"uv run --no-project --no-python-downloads --python {version} --with pytest python"
        p = subprocess.run(command.split() + ["-c", "import sys, pytest; print(*sys.version_info[:2])"],
                           capture_output=True, text=True, cwd=tempfile.gettempdir())
        if p.returncode == 0 and tuple(map(int, p.stdout.split())) == tuple(map(int, version.split("."))):
            return command, version
    return None


def load_script():
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        import aegis_testcheck
    finally:
        sys.path.pop(0)
    return aegis_testcheck


OTHER = other_python()
NEEDS_TWO = unittest.skipUnless(OTHER, "needs a second installed Python that uv can run pytest with")
UV_LOCK = """version = 1
requires-python = ">=3.10"

[[package]]
name = "requests"
version = "{requests}"
source = {{ registry = "https://pypi.org/simple" }}
dependencies = [
    {{ name = "urllib3" }},
]

[[package]]
name = "urllib3"
version = "{urllib3}"
source = {{ registry = "https://pypi.org/simple" }}
"""
ENV_TICKET = """id: T-1
goal: The project runs on the new Python.
kind: env-upgrade
acceptance_criteria:
  - every test passing under the old Python passes under the new one
environment:
  base_python: '{base}'
  head_python: {head}
  lock: uv.lock
  allowed_changes: [Requests]
{extra}verify: [pytest]
"""


@unittest.skipUnless(shutil.which("git"), "git not installed")
class TestCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "repo"
        self.scratch = Path(self.tmp.name) / "scratch"  # the script's temp dirs go here
        self.repo.mkdir()
        self.scratch.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.invalid")
        self.git("config", "user.name", "t")
        self.git("config", "core.hooksPath", os.devnull)  # never this checkout's AEGIS hooks
        self.write("pytest.ini", "[pytest]\npythonpath = .\n")
        self.write("calc.py", CALC)
        self.write("tests/test_calc.py", TESTS)
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.git("switch", "-qc", "work")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        p = subprocess.run(["git", *args], cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def write(self, rel, text):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def check(self, *args, python=None, env=None, inline=False):
        """Run the script; inline: in this process, so that V9's coverage run sees it."""
        # When testcheck runs this file, its own settings must not reach the script under test.
        outer = {k: v for k, v in os.environ.items() if not k.startswith("AEGIS_TESTCHECK_")}
        env = dict(outer, TMP=str(self.scratch), TEMP=str(self.scratch), TMPDIR=str(self.scratch), **(env or {}))
        out = self.scratch.parent / "result.json"
        args = ["--base", "main", "--json", str(out), *args]
        if inline:
            stderr, cwd = io.StringIO(), os.getcwd()
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(tempfile, "tempdir", str(self.scratch)), \
                    contextlib.redirect_stderr(stderr):
                os.chdir(self.repo)
                try:
                    code = load_script().main(args)
                finally:
                    os.chdir(cwd)
            err = stderr.getvalue()
        else:
            p = subprocess.run([python or sys.executable, str(SCRIPT), *args],
                               cwd=self.repo, capture_output=True, text=True, env=env)
            code, err = p.returncode, p.stderr
        result = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
        if out.exists():
            out.unlink()
        return code, result, err

    def state(self):
        """HEAD, index entries, status and every file's bytes outside .git."""
        files = {}
        for path in sorted(self.repo.rglob("*")):
            if path.is_file() and ".git" not in path.relative_to(self.repo).parts:
                files[path.relative_to(self.repo).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
        return (self.git("rev-parse", "HEAD"), self.git("ls-files", "-s"),
                self.git("status", "--porcelain=v1", "-uall", "--ignored"), files)

    def fix(self, commit=True):
        self.write("calc.py", CALC_FIXED)
        self.write("tests/test_calc.py", TESTS + NEW_TEST)
        if commit:
            self.git("add", "-A")
            self.git("commit", "-qm", "fix")

    def test_correct_fix_passes(self):
        self.fix()
        code, r, err = self.check("--fail-to-pass", "tests/test_calc.py::test_add_fix")
        self.assertEqual(code, 0, err)
        self.assertEqual(r["result"], "pass", r)
        for v in ("V2", "V3", "V4", "V5", "V6"):
            self.assertEqual(r["checks"][v]["status"], "pass", (v, r["checks"][v]))
        self.assertFalse(r["checks"]["V3"]["details"]["tests/test_calc.py::test_add_fix"]["weak"])
        self.assertEqual(r["checks"]["V12"]["status"], "not checked", r["checks"]["V12"])

    def test_uncommitted_work_is_checked(self):
        self.fix(commit=False)
        code, r, err = self.check("--fail-to-pass", "tests/test_calc.py::test_add_fix")
        self.assertEqual(code, 0, (err, r))

    def test_test_passing_on_base_fails_v3(self):
        self.fix()
        code, r, _ = self.check("--fail-to-pass", "tests/test_calc.py::test_sub")
        self.assertEqual(code, 1)
        self.assertEqual(r["checks"]["V3"]["status"], "fail", r)

    def test_missing_id_fails_v2(self):
        self.fix()
        code, r, _ = self.check("--fail-to-pass", "tests/test_calc.py::test_nowhere")
        self.assertEqual(code, 1)
        self.assertEqual(r["checks"]["V2"]["status"], "fail")
        self.assertIn("tests/test_calc.py::test_nowhere", json.dumps(r["checks"]["V2"]))

    def test_import_error_red_is_weak(self):
        self.write("calc.py", CALC + "\n\ndef mul(a, b):\n    return a * b\n")
        self.write("tests/test_mul.py", "from calc import mul\n\n\ndef test_mul():\n    assert mul(2, 3) == 6\n")
        code, r, err = self.check("--fail-to-pass", "tests/test_mul.py::test_mul")
        self.assertEqual(r["checks"]["V3"]["status"], "pass", (err, r))
        self.assertTrue(r["checks"]["V3"]["details"]["tests/test_mul.py::test_mul"]["weak"], r)
        self.assertEqual(code, 0, r)

    def test_broken_existing_test_fails_v5(self):
        self.write("calc.py", CALC.replace("def sub(a, b):\n    return a - b", "def sub(a, b):\n    return 0"))
        code, r, _ = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(r["checks"]["V5"]["status"], "fail")
        self.assertIn("tests/test_calc.py::test_sub", json.dumps(r["checks"]["V5"]))
        self.assertEqual(r["checks"]["V3"]["status"], "not checked")

    def test_weakened_tests_fail_v6(self):
        cases = {
            "deleted test": TESTS.replace("def test_add_zero():\n    assert add(0, 0) == 0\n", ""),
            "removed assert": TESTS.replace("    assert sub(1, 1) == 0\n", ""),
            "new skip": "import pytest\n" + TESTS.replace("def test_sub", "@pytest.mark.skip\ndef test_sub"),
            "new pragma": TESTS.replace("def test_add_zero():", "def test_add_zero():  # pragma: no cover"),
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.write("tests/test_calc.py", text)
                code, r, _ = self.check()
                self.assertEqual(r["checks"]["V6"]["status"], "fail", (name, r["checks"]["V6"]))
                self.assertEqual(code, 1, name)
                code, r, _ = self.check("--allow-changed", "tests/")
                self.assertEqual(r["checks"]["V6"]["status"], "pass", (name, r["checks"]["V6"]))
                self.assertTrue(r["checks"]["V6"]["details"]["allowed"], name)

    def test_file_written_by_a_test_is_not_flagged_by_v6(self):
        self.fix()
        self.write("tests/test_calc.py", TESTS + NEW_TEST.replace(
            "    assert", "    import pathlib\n    snap = pathlib.Path(__file__).parent / '__snapshots__'\n"
            "    snap.mkdir(exist_ok=True)\n    (snap / 'written.ambr').write_text('x')\n    assert"))
        code, r, err = self.check("--fail-to-pass", FIX_ID)
        self.assertEqual(r["checks"]["V4"]["status"], "pass", (err, r["checks"]["V4"]))
        self.assertEqual(r["checks"]["V6"]["status"], "pass", r["checks"]["V6"])
        self.assertEqual(r["checks"]["V6"]["details"]["allowed"], [], r["checks"]["V6"])
        self.assertEqual(code, 0, r)

    def test_conftest_and_snapshot_changes_fail_v6(self):
        self.write("tests/conftest.py", "")
        self.write("tests/__snapshots__/test_calc.ambr", "x\n")
        code, r, _ = self.check()
        text = json.dumps(r["checks"]["V6"])
        self.assertEqual(r["checks"]["V6"]["status"], "fail")
        self.assertIn("conftest.py", text)
        self.assertIn("__snapshots__", text)

    def test_repo_unchanged_and_temp_removed(self):
        self.fix(commit=False)
        before = self.state()
        self.check("--fail-to-pass", "tests/test_calc.py::test_add_fix")
        self.check("--fail-to-pass", "tests/test_calc.py::test_sub")  # a failing run
        self.assertEqual(self.state(), before)
        self.assertEqual(list(self.scratch.iterdir()), [], "temporary directories left behind")

    def test_bad_base_ref_is_a_setup_error(self):
        env = dict(os.environ, TMP=str(self.scratch), TEMP=str(self.scratch), TMPDIR=str(self.scratch))
        p = subprocess.run([sys.executable, str(SCRIPT), "--base", "no-such-ref"], cwd=self.repo,
                           capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 2, p.stderr)

    def test_allow_changed_strips_leading_dot_slash(self):
        self.write("tests/test_calc.py", TESTS.replace("    assert sub(1, 1) == 0\n", ""))
        code, r, _ = self.check("--allow-changed", "./tests/")
        self.assertEqual(r["checks"]["V6"]["status"], "pass", r["checks"]["V6"])
        self.assertEqual(code, 0, r)

    def test_assertion_mentioning_import_error_is_not_weak(self):
        self.fix()
        self.write("tests/test_calc.py", TESTS + NEW_TEST.replace("== 5", '== 5, "no ImportError here"'))
        code, r, err = self.check("--fail-to-pass", FIX_ID)
        self.assertEqual(r["checks"]["V3"]["status"], "pass", (err, r))
        self.assertFalse(r["checks"]["V3"]["details"][FIX_ID]["weak"], r)

    # --- --ticket ---------------------------------------------------------------------------

    def ticket(self, text, tid="T-1"):
        self.write(f".aegis/tickets/{tid}.yaml", text)

    def test_ticket_with_full_tests_block(self):
        self.fix()
        # existing_tests_changed allows this weakened test (V6), fail_to_pass drives V2-V4.
        self.write("tests/test_calc.py", TESTS.replace("    assert sub(1, 1) == 0\n", "") + NEW_TEST)
        self.ticket(FULL_TICKET)
        code, r, err = self.check("--ticket", "T-1")
        for v in ("V1", "V2", "V3", "V4", "V5", "V6"):
            self.assertEqual(r["checks"][v]["status"], "pass", (v, err, r["checks"][v]))
        self.assertIn(FIX_ID, r["checks"]["V3"]["details"])
        self.assertTrue(r["checks"]["V6"]["details"]["allowed"])
        self.assertEqual(code, 0, r)

    def test_ticket_with_plain_string_criteria(self):
        self.fix()
        self.ticket(PLAIN_TICKET)
        code, r, err = self.check("--ticket", "T-1")
        self.assertEqual(r["checks"]["V1"]["status"], "pass", (err, r["checks"]["V1"]))
        self.assertEqual(r["checks"]["V4"]["status"], "pass", r["checks"]["V4"])
        self.assertEqual(code, 0, r)

    def test_ticket_without_tests_block_runs_v5_and_v6_only(self):
        self.fix()
        self.ticket(NO_TESTS_TICKET)
        code, r, err = self.check("--ticket", "T-1")
        for v in ("V1", "V2", "V3", "V4"):
            self.assertEqual(r["checks"][v]["status"], "not checked", (v, err, r["checks"][v]))
        for v in ("V5", "V6"):
            self.assertEqual(r["checks"][v]["status"], "pass", (v, r["checks"][v]))
        self.assertEqual(code, 0, r)

    def test_unmapped_criterion_fails_v1(self):
        self.fix()
        self.ticket(FULL_TICKET.replace("  manual:\n    AC2: a human reads the README\n", ""))
        code, r, _ = self.check("--ticket", "T-1")
        self.assertEqual(r["checks"]["V1"]["status"], "fail", r["checks"]["V1"])
        problems = json.dumps(r["checks"]["V1"]["details"]["problems"])
        self.assertIn("AC2", problems)
        self.assertNotIn("AC1", problems)
        self.assertEqual(code, 1)

    def test_bug_without_reproduction_fails_v1(self):
        self.fix()
        bug = PLAIN_TICKET.replace("kind: feature", "kind: bug")
        self.ticket(bug)
        code, r, _ = self.check("--ticket", "T-1")
        self.assertEqual(r["checks"]["V1"]["status"], "fail", r["checks"]["V1"])
        self.assertIn("reproduction", json.dumps(r["checks"]["V1"]))
        self.assertEqual(code, 1)
        self.ticket(bug + "  reproduction:\n    command: pytest tests/test_calc.py\n"
                          "    observed_on_base: |\n      FAILED tests/test_calc.py::test_add_fix - assert -1 == 5\n")
        code, r, err = self.check("--ticket", "T-1")
        self.assertEqual(r["checks"]["V1"]["status"], "pass", (err, r["checks"]["V1"]))
        self.assertEqual(code, 0, r)

    def test_uncollected_criteria_map_id_fails_v2(self):
        self.fix()
        self.ticket(PLAIN_TICKET.replace("      - tests/test_calc.py::test_sub", "      - tests/test_calc.py::test_gone"))
        code, r, _ = self.check("--ticket", "T-1")
        self.assertEqual(r["checks"]["V2"]["status"], "fail", r["checks"]["V2"])
        self.assertIn("tests/test_calc.py::test_gone", json.dumps(r["checks"]["V2"]))
        self.assertEqual(code, 1)

    def test_missing_ticket_is_a_setup_error(self):
        code, r, _ = self.check("--ticket", "T-404")
        self.assertEqual(code, 2)
        self.assertIn("T-404", r["error"])

    def test_malformed_tests_block_is_a_setup_error(self):
        cases = {
            "criteria_map": FULL_TICKET.replace("    AC1: [tests/test_calc.py::test_add_fix]\n",
                                                "    - tests/test_calc.py::test_add_fix\n"),
            "manual": FULL_TICKET.replace("  manual:\n    AC2: a human reads the README\n",
                                          "  manual: [a human reads the README]\n"),
            "existing_tests_changed": FULL_TICKET.replace("    - path: tests/test_calc.py\n      reason", "    - reason"),
        }
        for field, text in cases.items():
            with self.subTest(field):
                self.assertNotEqual(text, FULL_TICKET)
                self.ticket(text)
                code, r, err = self.check("--ticket", "T-1")
                self.assertEqual(code, 2, err)
                self.assertIn(f"tests.{field}", r["error"])
                self.assertTrue(all(c["status"] == "not checked" for c in r["checks"].values()), r)

    def test_every_repo_ticket_parses(self):
        """The reader handles every ticket AEGIS itself has written."""
        sys.path.insert(0, str(SCRIPT.parent))
        try:
            import aegis_testcheck
        finally:
            sys.path.pop(0)
        tickets = sorted((CORE / ".aegis" / "tickets").glob("*.yaml"))
        self.assertTrue(tickets)
        for path in tickets:
            with self.subTest(path.name):
                t = aegis_testcheck.parse_yaml(path.read_text(encoding="utf-8-sig"))
                self.assertEqual(t["id"], path.stem)
                self.assertIsInstance(t["allowed_areas"], list)
                self.assertTrue(all(isinstance(c, (str, dict)) for c in t["acceptance_criteria"]))

    def test_flow_mapping_is_a_setup_error_naming_its_line(self):
        """A `{...}` mapping is refused by line, not read as a string that renumbers the criteria."""
        self.fix()
        cases = {
            "list item": ("acceptance_criteria:\n  - {id: X1, text: plain words}\n", 4),
            "plain value": ("context: {a: b}\nacceptance_criteria:\n  - add(2, 3) returns 5\n", 3),
        }
        for name, (body, line) in cases.items():
            with self.subTest(name):
                self.ticket(f"id: T-1\ngoal: add() adds.\n{body}"
                            f"tests:\n  criteria_map:\n    X1: [{FIX_ID}]\n")
                code, r, err = self.check("--ticket", "T-1")
                self.assertEqual(code, 2, (err, r))
                self.assertIn("T-1", r["error"])
                self.assertIn(f"line {line}", r["error"])
                self.assertIn("flow mapping", r["error"])
                self.assertTrue(all(c["status"] == "not checked" for c in r["checks"].values()), r)
        parse_yaml = load_script().parse_yaml  # in-process too, so coverage sees the reader
        with self.assertRaisesRegex(ValueError, r"^line 2: flow mapping \{id: X1, text: a\} is not supported"):
            parse_yaml("ac:\n  - {id: X1, text: a}\n")
        with self.assertRaisesRegex(ValueError, r"^line 1: flow mapping"):
            parse_yaml("context: {a: b}\n")
        self.assertEqual(parse_yaml("a: {}\n"), {"a": {}})

    # --- V7 repeated runs, V8 size, V9 changed-line coverage ------------------------------

    def size_ticket(self, size, extra=""):
        self.ticket(f"id: T-1\ngoal: add() adds.\nkind: feature\nacceptance_criteria:\n  - add(2, 3) returns 5\n"
                    f"tests:\n  criteria_map:\n    AC1: [{FIX_ID}]\n  fail_to_pass: [{FIX_ID}]\n"
                    f"  size: {size}\n{extra}")

    def test_stable_new_test_passes_v7_with_seed(self):
        self.fix()
        code, r, err = self.check("--fail-to-pass", FIX_ID, "--seed", "7")
        v7 = r["checks"]["V7"]
        self.assertEqual(v7["status"], "pass", (err, v7))
        self.assertEqual(v7["details"]["seed"], 7)
        self.assertEqual(v7["details"]["runs"], 5)
        self.assertEqual(v7["details"]["executed"], 5, v7)
        self.assertEqual(code, 0, r)

    def test_new_test_with_fixtures_is_set_up_fresh_each_run(self):
        self.fix()
        self.write("tests/test_calc.py", "import pytest\n" + TESTS + (
            "\n\n@pytest.fixture\ndef box():\n    return []\n\n\n"
            "def test_add_fix(tmp_path, box):\n    box.append(1)\n    (tmp_path / 'x').write_text('x')\n"
            "    assert len(box) == 1\n    assert len(list(tmp_path.iterdir())) == 1\n"
            "    assert add(2, 3) == 5\n"))
        code, r, err = self.check("--fail-to-pass", FIX_ID)
        v7 = r["checks"]["V7"]
        self.assertEqual(v7["status"], "pass", (err, v7))
        self.assertEqual(v7["details"]["executed"], 5, v7)
        self.assertEqual(code, 0, r)

    def test_new_test_failing_on_one_of_five_runs_fails_v7(self):
        self.fix()
        flaky = ("\n\ndef test_add_fix():\n    import pathlib\n"
                 "    p = pathlib.Path(__file__).with_name('runs.txt')\n"
                 "    n = int(p.read_text()) + 1 if p.exists() else 1\n    p.write_text(str(n))\n"
                 "    assert add(2, 3) == 5\n    assert n != 3, 'third run'\n")
        self.write("tests/test_calc.py", TESTS + flaky)
        code, r, err = self.check("--fail-to-pass", FIX_ID)
        self.assertEqual(r["checks"]["V4"]["status"], "pass", (err, r["checks"]["V4"]))
        v7 = r["checks"]["V7"]
        self.assertEqual(v7["status"], "fail", v7)
        self.assertIsInstance(v7["details"]["seed"], int)
        self.assertEqual([(f["test"], f["run"]) for f in v7["details"]["failures"]], [(FIX_ID, 3)], v7)
        self.assertEqual(code, 1)

    def test_small_test_that_sleeps_or_connects_fails_v8(self):
        # The socket test swallows the error, so only V8 can see the attempt.
        cases = {"time.sleep": "    import time\n    time.sleep(0.01)\n",
                 "socket.connect": "    import socket\n    try:\n"
                                   "        socket.create_connection(('127.0.0.1', 9), timeout=1)\n"
                                   "    except Exception:\n        pass\n"}
        self.fix()
        for call, body in cases.items():
            with self.subTest(call):
                self.write("tests/test_calc.py", TESTS + NEW_TEST + body)
                self.size_ticket("small")
                code, r, err = self.check("--ticket", "T-1")
                v8 = r["checks"]["V8"]
                self.assertEqual(v8["status"], "fail", (err, v8))
                self.assertEqual(v8["details"]["size"], "small")
                self.assertTrue(any(b["test"] == FIX_ID and b["call"].startswith(call)
                                    for b in v8["details"]["blocked"]), v8)
                self.assertEqual(code, 1)

    def test_medium_test_sleeping_and_reaching_localhost_passes_v8(self):
        self.fix()
        self.write("tests/test_calc.py", TESTS + (
            "\n\ndef test_add_fix():\n    import socket, time\n    assert add(2, 3) == 5\n    time.sleep(0.01)\n"
            "    server = socket.socket()\n    server.bind(('127.0.0.1', 0))\n    server.listen(1)\n"
            "    client = socket.create_connection(server.getsockname(), timeout=5)\n"
            "    client.close()\n    server.close()\n"))
        self.size_ticket("medium")
        code, r, err = self.check("--ticket", "T-1")
        self.assertEqual(r["checks"]["V8"]["status"], "pass", (err, r["checks"]["V8"]))
        self.assertEqual(r["checks"]["V7"]["status"], "pass", r["checks"]["V7"])
        self.assertEqual(code, 0, r)

    def test_changed_lines_coverage_above_floor_passes_v9(self):
        self.fix()
        code, r, err = self.check("--fail-to-pass", FIX_ID)
        v9 = r["checks"]["V9"]
        self.assertEqual(v9["status"], "pass", (err, v9))
        self.assertEqual(v9["details"]["min"], 90)
        self.assertEqual(v9["details"]["percent"], 100, v9)
        self.assertEqual(code, 0, r)

    def test_changed_lines_coverage_below_floor_fails_v9(self):
        self.fix()
        self.write("calc.py", CALC_FIXED + "\n\ndef mul(a, b):\n    return a * b\n")  # never called
        code, r, err = self.check("--fail-to-pass", FIX_ID)
        v9 = r["checks"]["V9"]
        self.assertEqual(v9["status"], "fail", (err, v9))
        self.assertLess(v9["details"]["percent"], 90)
        self.assertIn("calc.py", json.dumps(v9["details"]["uncovered"]))
        self.assertEqual(code, 1)
        # The ticket's own floor replaces the default.
        self.size_ticket("large", "  diff_coverage_min: 50\n")
        code, r, err = self.check("--ticket", "T-1")
        self.assertEqual(r["checks"]["V9"]["status"], "pass", (err, r["checks"]["V9"]))
        self.assertEqual(r["checks"]["V9"]["details"]["min"], 50)
        self.assertEqual(r["checks"]["V8"]["status"], "not checked")

    def test_missing_diff_cover_leaves_v9_not_checked(self):
        hide = Path(self.tmp.name) / "hide"  # makes diff_cover unimportable for every child Python
        hide.mkdir()
        (hide / "sitecustomize.py").write_text("import sys\nsys.modules['diff_cover'] = None\n", encoding="utf-8")
        self.fix()
        env = {"PYTHONPATH": os.pathsep.join(filter(None, [str(hide), os.environ.get("PYTHONPATH")]))}
        code, r, err = self.check("--fail-to-pass", FIX_ID, env=env)
        v9 = r["checks"]["V9"]
        self.assertEqual(v9["status"], "not checked", (err, v9))
        self.assertIn("diff-cover", json.dumps(v9["details"]))
        self.assertEqual(r["checks"]["V4"]["status"], "pass", r["checks"]["V4"])
        self.assertEqual(code, 0, r)

    # --- V12 env-upgrade: parity across interpreters, lockfile, warnings ---------------------

    def env_base(self, calc_extra="", tests=None):
        """A base commit with uv.lock, and calc.py code that behaves differently on another Python."""
        self.git("switch", "-q", "main")
        self.write("calc.py", "import sys\nimport warnings\n\nOLD = sys.version_info[:2] == "
                   f"{BASE_VERSION!r}\n\n" + CALC + calc_extra)
        self.write("uv.lock", UV_LOCK.format(requests="2.31.0", urllib3="2.0.7"))
        for rel, text in (tests or {}).items():
            self.write(rel, text)
        self.git("add", "-A")
        self.git("commit", "-qm", "env base")
        self.git("switch", "-qC", "work")

    def env_ticket(self, extra=""):
        self.ticket(ENV_TICKET.format(base=sys.executable, head=OTHER[0], extra=extra))

    @NEEDS_TWO
    def test_env_upgrade_parity_passes_with_listed_lock_change(self):
        self.env_base()
        self.write("uv.lock", UV_LOCK.format(requests="2.32.3", urllib3="2.0.7"))
        self.env_ticket()
        code, r, err = self.check("--ticket", "T-1")
        v12 = r["checks"]["V12"]
        self.assertEqual(v12["status"], "pass", (err, v12))
        d = v12["details"]
        self.assertEqual(d["base_python"]["version"].rsplit(".", 1)[0], "%d.%d" % BASE_VERSION, d)
        self.assertEqual(d["head_python"]["version"].rsplit(".", 1)[0], OTHER[1], d)
        self.assertEqual(d["parity"]["passing_on_base"], 2, d)
        self.assertEqual(d["parity"]["lost"], {}, d)
        self.assertEqual(d["lock"]["changed"], {"requests": [["2.31.0"], ["2.32.3"]]}, d)
        self.assertEqual(d["lock"]["not_allowed"], [], d)
        self.assertTrue(d["warnings_as_errors"])
        self.assertEqual(code, 0, r)

    @NEEDS_TWO
    def test_env_upgrade_fails_on_test_broken_by_head_python_and_unlisted_lock_change(self):
        # The same code and tests on both sides: base_python passes test_mul, head_python doesn't.
        self.env_base("\n\ndef mul(a, b):\n    return a * b if OLD else None\n",
                      {"tests/test_mul.py": "from calc import mul\n\n\ndef test_mul():\n    assert mul(2, 3) == 6\n"})
        self.write("uv.lock", UV_LOCK.format(requests="2.32.3", urllib3="2.2.1"))
        self.env_ticket()
        code, r, err = self.check("--ticket", "T-1")
        v12 = r["checks"]["V12"]
        self.assertEqual(v12["status"], "fail", (err, v12))
        self.assertEqual(v12["details"]["parity"]["lost"], {"tests/test_mul.py::test_mul": "failed"}, v12)
        self.assertEqual(v12["details"]["lock"]["not_allowed"], ["urllib3"], v12)
        self.assertEqual(r["checks"]["V5"]["status"], "pass", r["checks"]["V5"])  # one Python: nothing lost
        self.assertEqual(code, 1)

    @NEEDS_TWO
    def test_env_upgrade_new_deprecation_warning_fails_head_and_new_ignore_is_flagged(self):
        self.env_base("\n\ndef neg(a):\n    if not OLD:\n"
                      "        warnings.warn('neg() is deprecated', DeprecationWarning)\n    return -a\n",
                      {"tests/test_neg.py": "from calc import neg\n\n\ndef test_neg():\n    assert neg(2) == -2\n"})
        # Hiding the warning: V6 flags the new ignore, and the head run still treats it as an error.
        self.write("pytest.ini", "[pytest]\npythonpath = .\nfilterwarnings =\n    ignore::DeprecationWarning\n")
        self.env_ticket()
        code, r, err = self.check("--ticket", "T-1")
        v12 = r["checks"]["V12"]
        self.assertEqual(v12["status"], "fail", (err, v12))
        self.assertEqual(v12["details"]["parity"]["lost"], {"tests/test_neg.py::test_neg": "failed"}, v12)
        v6 = r["checks"]["V6"]
        self.assertEqual(v6["status"], "fail", v6)
        self.assertEqual([(f["path"], f["problem"]) for f in v6["details"]["flagged"]],
                         [("pytest.ini", "new filterwarnings ignore: ignore::DeprecationWarning")], v6)
        self.assertEqual(code, 1)
        # Listed in existing_tests_changed and without warnings as errors, both pass.
        self.env_ticket("  warnings_as_errors: false\ntests:\n  manual:\n    AC1: parity is V12\n"
                        "  existing_tests_changed:\n    - path: pytest.ini\n      reason: a known warning\n")
        code, r, err = self.check("--ticket", "T-1")
        self.assertEqual(r["checks"]["V12"]["status"], "pass", (err, r["checks"]["V12"]))
        self.assertFalse(r["checks"]["V12"]["details"]["warnings_as_errors"])
        self.assertEqual(r["checks"]["V6"]["status"], "pass", r["checks"]["V6"])
        self.assertEqual(code, 0, r)

    def test_env_upgrade_with_no_test_passing_on_base_fails_v12(self):
        """One Python for both sides: base_python collects nothing, so parity would prove nothing."""
        self.git("switch", "-q", "main")
        self.write("calc.py", "import sys\n\nif sys.version_info[:2] == " f"{BASE_VERSION!r}:\n"
                   "    raise ImportError('needs the new Python')\n" + CALC)
        self.write("Pipfile.lock", '{"default": {"requests": {"version": "==2.31.0"}}}\n')
        self.git("add", "-A")
        self.git("commit", "-qm", "env base")
        self.git("switch", "-qC", "work")
        self.write("Pipfile.lock", '{"default": {"requests": {"version": "==2.32.3"}}}\n')
        self.ticket(ENV_TICKET.format(base=sys.executable, head=f"'{sys.executable}'", extra="")
                    .replace("lock: uv.lock", "lock: Pipfile.lock"))
        code, r, err = self.check("--ticket", "T-1")
        v12 = r["checks"]["V12"]
        self.assertEqual(v12["status"], "fail", (err, v12))
        d = v12["details"]
        self.assertEqual(d["parity"]["passing_on_base"], 0, d)
        self.assertIn("no test passed on base under base_python", json.dumps(d["problems"]), d)
        self.assertIn("needs the new Python", json.dumps(d["collection_errors"]["base"]), d)
        self.assertEqual(d["lock"]["status"], "not checked", d)
        self.assertIn("Pipfile.lock", d["lock"]["details"], d)
        self.assertEqual(code, 1)

    def test_lock_in_an_unread_format_leaves_v12_not_checked(self):
        tc = load_script()
        base, head = Path(self.tmp.name) / "b", Path(self.tmp.name) / "h"
        for tree, version in ((base, "2.31.0"), (head, "2.32.3")):
            tree.mkdir()
            (tree / "poetry.lock").write_text(f'[[package]]\nname = "requests"\nversion = "{version}"\n',
                                              encoding="utf-8")
        env = {"lock": "poetry.lock", "allowed": [], "warnings_as_errors": True,
               "base": {"command": "py", "version": "3.10.0"}, "head": {"command": "py", "version": "3.14.0"}}
        passed = ({"tests/test_a.py::test_a": {"status": "passed", "text": ""}}, [])
        v12 = tc.parity(env, base, head, passed, passed)
        self.assertEqual(v12["status"], "not checked", v12)
        self.assertEqual(v12["details"]["lock"]["status"], "not checked", v12)
        self.assertEqual(v12["details"]["parity"]["lost"], {}, v12)
        lost = tc.parity(env, base, head, passed, ({}, []))
        self.assertEqual(lost["status"], "fail", lost)

    def test_env_upgrade_ticket_errors_are_setup_errors(self):
        """Caught before any test runs, so this needs no second Python."""
        cases = {
            "environment": ENV_TICKET.split("environment:")[0] + "verify: [pytest]\n",
            "no-such-python": ENV_TICKET.format(base=sys.executable, head="no-such-python-xyz", extra=""),
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.ticket(text)
                code, r, _ = self.check("--ticket", "T-1")
                self.assertEqual(code, 2, r)
                self.assertIn(name, r["error"])

    def test_lock_diff_reads_uv_lock_and_hashed_requirements(self):
        tc = load_script()
        d = tc.lock_diff(UV_LOCK.format(requests="2.31.0", urllib3="2.0.7"),
                         UV_LOCK.format(requests="2.31.0", urllib3="2.2.1"), "uv.lock", ["requests"])
        self.assertEqual(d["changed"], {"urllib3": [["2.0.7"], ["2.2.1"]]})
        self.assertEqual(d["not_allowed"], ["urllib3"])
        base = ("requests==2.31.0 \\\n    --hash=sha256:aa\n"
                "Urllib3==2.0.7 ; python_version >= \"3.8\" \\\n    --hash=sha256:bb\n")
        head = ("requests==2.32.3 \\\n    --hash=sha256:cc\n"
                "urllib3==2.0.7 ; python_version >= \"3.8\" \\\n    --hash=sha256:bb\n"
                "idna==3.6 \\\n    --hash=sha256:dd\n")
        d = tc.lock_diff(base, head, "requirements.txt", ["Requests"])
        self.assertEqual(d["changed"], {"idna": [[], ["3.6"]], "requests": [["2.31.0"], ["2.32.3"]]})
        self.assertEqual(d["not_allowed"], ["idna"])

    def test_new_filterwarnings_ignore_is_flagged_in_each_config_file(self):
        tc = load_script()
        base, head = Path(self.tmp.name) / "b", Path(self.tmp.name) / "h"
        configs = {  # file: (text, the ignore entry head adds in place of {})
            "pyproject.toml": ('[tool.pytest.ini_options]\nfilterwarnings = [\n    "error",\n{}]\n',
                               '    "ignore::UserWarning",\n'),
            "setup.cfg": ("[tool:pytest]\nfilterwarnings =\n    error\n{}", "    ignore:old:DeprecationWarning\n"),
            "tox.ini": ("[pytest]\nfilterwarnings = error\n{}", "    ignore::ResourceWarning\n"),
        }
        for rel, (text, added) in configs.items():
            for tree, extra in ((base, ""), (head, added)):
                (tree / "sub").mkdir(parents=True, exist_ok=True)
                (tree / "sub" / rel).write_text(text.format(extra), encoding="utf-8")
        flagged = tc.integrity(base, head, [])["details"]["flagged"]
        self.assertEqual(sorted((f["path"], f["problem"]) for f in flagged), [
            ("sub/pyproject.toml", "new filterwarnings ignore: ignore::UserWarning"),
            ("sub/setup.cfg", "new filterwarnings ignore: ignore:old:DeprecationWarning"),
            ("sub/tox.ini", "new filterwarnings ignore: ignore::ResourceWarning"),
        ])
        result = tc.integrity(base, head, ["sub/setup.cfg", "sub/tox.ini", "sub/pyproject.toml"])
        self.assertEqual(result["status"], "pass", result)
        self.assertEqual(len(result["details"]["allowed"]), 3)

    # --- --quick ----------------------------------------------------------------------------

    def test_quick_runs_only_the_quick_checks(self):
        self.fix()
        self.ticket(PLAIN_TICKET)
        code, r, err = self.check("--ticket", "T-1", "--quick", inline=True)
        self.assertIsNotNone(r, err)
        for v in ("V1", "V2", "V3", "V4", "V6"):
            self.assertEqual(r["checks"][v]["status"], "pass", (v, err, r["checks"][v]))
        for v in ("V5", "V7", "V8", "V9", "V12"):
            self.assertEqual(r["checks"][v], {"status": "not checked", "details": "quick"}, v)
        self.assertEqual(code, 0, r)

        # A mapped test that isn't in fail_to_pass must still pass on head: V5 isn't there to catch it.
        self.write("calc.py", CALC_FIXED.replace("def sub(a, b):\n    return a - b", "def sub(a, b):\n    return 0"))
        code, r, err = self.check("--ticket", "T-1", "--quick", inline=True)
        self.assertEqual(r["checks"]["V4"]["status"], "fail", (err, r["checks"]["V4"]))
        self.assertEqual(code, 1, r)

        # Red on base is required, and an import error in one module doesn't hide the red of another.
        self.write("calc.py", CALC_FIXED + "\n\ndef mul(a, b):\n    return a * b\n")
        self.write("tests/test_a_mul.py", "from calc import mul\n\n\ndef test_mul():\n    assert mul(2, 3) == 6\n")
        ids = [FIX_ID, "tests/test_a_mul.py::test_mul"]
        code, r, err = self.check("--quick", "--fail-to-pass", *ids, inline=True)
        self.assertEqual(code, 0, (err, r))
        self.assertEqual([r["checks"]["V3"]["details"][i]["weak"] for i in ids], [False, True], r)
        code, r, err = self.check("--quick", "--fail-to-pass", "tests/test_calc.py::test_sub", inline=True)
        self.assertEqual((code, r["checks"]["V3"]["status"]), (1, "fail"), (err, r))

    def test_quick_runs_only_the_tickets_tests(self):
        log = self.scratch.parent / "log"
        log.mkdir()
        self.git("switch", "-q", "main")
        # One file per pytest process, naming its tree and every test it ran.
        self.write("conftest.py", "import os, pathlib\n\n\ndef log(text):\n"
                   "    with open(pathlib.Path(os.environ['PYTEST_LOG']) / str(os.getpid()), 'a') as f:\n"
                   "        f.write(text + '\\n')\n\n\n"
                   "def pytest_sessionstart(session):\n    log(session.config.rootpath.name)\n\n\n"
                   "def pytest_runtest_setup(item):\n    log(item.nodeid)\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "log")
        self.git("switch", "-q", "work")
        self.git("merge", "-q", "main")
        self.fix()
        self.write("tests/test_calc.py", TESTS + NEW_TEST + "\n\ndef test_add_other():\n    assert add(1, 1) == 3\n")
        self.write("tests/test_other.py", "import nowhere\n")
        self.ticket(PLAIN_TICKET)
        code, r, err = self.check("--ticket", "T-1", "--quick", env={"PYTEST_LOG": str(log)}, inline=True)
        self.assertIsNotNone(r, err)
        self.assertEqual(code, 0, (err, r))
        runs = {lines[0]: set(lines[1:]) for lines in (p.read_text().splitlines() for p in log.iterdir())}
        self.assertEqual(len(list(log.iterdir())), 2, runs)
        self.assertEqual(set(runs), {"base", "head"})
        self.assertIn(FIX_ID, runs["base"])
        self.assertLessEqual(runs["base"], {FIX_ID, "tests/test_calc.py::test_sub"})
        self.assertEqual(runs["head"], {FIX_ID, "tests/test_calc.py::test_sub"})

    def test_quick_result_says_it_is_quick(self):
        self.fix()
        code, r, err = self.check("--quick", "--fail-to-pass", FIX_ID)
        self.assertIsNotNone(r, err)
        self.assertEqual((code, r["mode"]), (0, "quick"), (err, r))
        self.assertIn("full check is still needed", err)
        code, r, err = self.check("--fail-to-pass", FIX_ID)
        self.assertEqual((code, r["mode"]), (0, "full"), (err, r))
        self.assertNotIn("still needed", err)

    def test_quick_setup_errors(self):
        self.fix()
        self.ticket(NO_TESTS_TICKET)
        self.ticket(ENV_TICKET.format(base="no-such-python", head="no-such-python", extra=""), "T-2")
        for args, why in (((), "no test to run"), (("--ticket", "T-1"), "no test to run"),
                          (("--ticket", "T-2", "--fail-to-pass", FIX_ID), "env-upgrade")):
            with self.subTest(args):
                code, r, err = self.check("--quick", *args, inline=True)
                self.assertIsNotNone(r, err)
                self.assertEqual((code, r["mode"], r["result"]), (2, "quick", "not checked"), r)
                self.assertIn(why, r["error"])
                self.assertIn("--quick", r["error"])

    def test_inherited_skip_is_not_a_new_skip(self):
        script = load_script()
        marked = ("import pytest, unittest\n\npytestmark = pytest.mark.skipif(False, reason='m')\n\n\n"
                  "@unittest.skipUnless(True, 'git')\nclass TestA(unittest.TestCase):\n"
                  "    def test_old(self):\n        assert True\n")
        plain = "import pytest, unittest\n\n\nclass TestA(unittest.TestCase):\n    def test_old(self):\n        assert True\n"
        new = "\n    def test_new(self):\n        assert True\n"
        skip = "\n    @unittest.skipUnless(False, 'x')\n    def test_new(self):\n        assert True\n"
        listed = marked.replace("= pytest.mark.skipif(False, reason='m')",
                                "= [pytest.mark.skipif(False, reason='m'), pytest.mark.slow]")
        cases = {  # name: (base, head, tests flagged)
            "in a marked class": (marked, marked + new, []),
            "module test": (marked, marked + "\n\ndef test_new():\n    assert True\n", []),
            "another marker beside the module's skip": (marked, listed + new, []),
            "its own marker": (marked, marked + skip, ["TestA::test_new"]),
            "marker added to the class": (plain, marked + new, ["TestA::test_new", "TestA::test_old"]),
            "class marker changed": (marked, marked.replace("(True, 'git')", "(False, 'git')") + new,
                                     ["TestA::test_new"]),
            "new class with a marker": (marked, marked + "\n\n@pytest.mark.skipif(True, reason='x')\nclass TestB:\n"
                                        "    def test_b(self):\n        assert True\n", ["TestB::test_b"]),
            "new file": (None, marked, ["TestA::test_old"]),
        }
        for n, (name, (before, after, flagged)) in enumerate(cases.items()):
            with self.subTest(name):
                trees = [Path(self.tmp.name) / f"{side}{n}" for side in ("before", "after")]
                for tree, text in zip(trees, (before, after)):
                    tree.mkdir()
                    if text is not None:
                        (tree / "test_x.py").write_text(text, encoding="utf-8")
                v6 = script.integrity(*trees, [])
                self.assertEqual(sorted({f["test"] for f in v6["details"]["flagged"]}), flagged, v6)

    DELETED = TESTS.replace("def test_add_zero():\n    assert add(0, 0) == 0\n", "")

    def test_planned_deletion_passes_v5(self):
        zero = "tests/test_calc.py::test_add_zero"
        allow = ("--allow-changed", "tests/test_calc.py")
        self.write("tests/test_calc.py", self.DELETED)
        code, r, err = self.check(*allow, inline=True)
        self.assertEqual((code, r["checks"]["V5"]["status"]), (0, "pass"), (err, r["checks"]["V5"]))
        self.assertEqual(r["checks"]["V5"]["details"]["allowed"], [zero])
        self.assertEqual(r["checks"]["V5"]["details"]["lost"], {})
        code, r, _ = self.check(inline=True)
        self.assertEqual((code, r["checks"]["V5"]["details"]["lost"]), (1, {zero: "missing"}))
        # A listed file excuses only the tests that are gone from it, not those that stopped passing.
        still_defined = {
            "failed": TESTS.replace("add(0, 0) == 0", "add(0, 0) == 1"),
            "skipped": "import pytest\n" + TESTS.replace("def test_add_zero", "@pytest.mark.skip\ndef test_add_zero"),
            "missing": TESTS + "\n\ntest_add_zero.__test__ = False\n",
        }
        for status, text in still_defined.items():
            with self.subTest(status):
                self.write("tests/test_calc.py", text)
                code, r, _ = self.check(*allow, inline=True)
                self.assertEqual((code, r["checks"]["V5"]["details"]["lost"]), (1, {zero: status}))
        # Renaming a test doesn't excuse it from passing.
        self.write("tests/test_calc.py", TESTS.replace("test_add_zero", "test_add_nil").replace("(0, 0) == 0", "(0, 0) == 1"))
        code, r, _ = self.check(*allow, inline=True)
        self.assertEqual((code, r["checks"]["V5"]["details"]["lost"]), (1, {"tests/test_calc.py::test_add_nil": "failed"}))

    def test_sibling_ticket_passes_with_the_epics_listed_paths(self):
        # T-2 of the same epic deleted a test that it lists; T-1 lists nothing.
        self.write("calc.py", CALC_FIXED)
        self.write("tests/test_calc.py", self.DELETED)
        self.write("tests/test_fix.py", "from calc import add\n" + NEW_TEST)
        self.ticket(PLAIN_TICKET.replace("tests/test_calc.py::test_add_fix", "tests/test_fix.py::test_add_fix"))
        code, r, err = self.check("--ticket", "T-1", inline=True)
        failed = {v for v, c in r["checks"].items() if c["status"] == "fail"}
        self.assertEqual((code, failed), (1, {"V5", "V6"}), err)
        code, r, err = self.check("--ticket", "T-1", "--allow-changed", "tests/test_calc.py", inline=True)
        self.assertEqual((code, r["result"]), (0, "pass"), (err, r))

    def test_without_pytest_nothing_is_checked(self):
        bare = Path(self.tmp.name) / "bare-venv"  # a fresh venv has no pytest
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(bare)], check=True)
        python = next(p for p in (bare / "Scripts" / "python.exe", bare / "bin" / "python") if p.exists())
        self.fix()
        code, r, _ = self.check("--fail-to-pass", "tests/test_calc.py::test_add_fix", python=str(python))
        self.assertEqual(code, 2)
        self.assertTrue(all(c["status"] == "not checked" for c in r["checks"].values()), r)


if __name__ == "__main__":
    unittest.main(verbosity=1)
