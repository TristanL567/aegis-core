"""Tests for tools/aegis_testcheck.py on real git repositories.

Run: uv run --no-project --with pytest python evals/testcheck/test_testcheck.py
(the script runs the target repo's tests with this interpreter's pytest).
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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

    def check(self, *args, python=None):
        env = dict(os.environ, TMP=str(self.scratch), TEMP=str(self.scratch), TMPDIR=str(self.scratch))
        out = self.scratch.parent / "result.json"
        p = subprocess.run([python or sys.executable, str(SCRIPT), "--base", "main", "--json", str(out), *args],
                           cwd=self.repo, capture_output=True, text=True, env=env)
        result = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
        if out.exists():
            out.unlink()
        return p.returncode, result, p.stderr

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
