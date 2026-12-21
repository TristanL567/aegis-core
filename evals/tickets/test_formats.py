"""Tests for the ticket and epic formats: the examples parse, the epics match their tickets.

Run: python evals/tickets/test_formats.py
"""
import importlib.util
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SKILL = REPO / ".claude" / "skills" / "write-ticket"
FORMAT, REFERENCE = SKILL / "ticket-format.md", SKILL / "test-reference.md"
EPIC_FIELDS = {"id", "outcome", "for", "why", "out_of_scope", "stories", "done_when"}

spec = importlib.util.spec_from_file_location("testcheck", REPO / "tools" / "aegis_testcheck.py")
testcheck = importlib.util.module_from_spec(spec)
spec.loader.exec_module(testcheck)


def parse(path):
    return testcheck.parse_yaml(path.read_text(encoding="utf-8"))


def examples(path):
    return [testcheck.parse_yaml(b) for b in re.findall(r"^```yaml\n(.*?)^```", path.read_text(encoding="utf-8"), re.M | re.S)]


def words(path):
    return len(path.read_text(encoding="utf-8").split())


class Formats(unittest.TestCase):
    def test_every_example_parses(self):
        for path in (FORMAT, REFERENCE):
            found = examples(path)
            self.assertTrue(found, path.name)
            for example in found:
                self.assertIsInstance(example, dict, path.name)

    def test_epic_example_has_exactly_the_epic_fields(self):
        epics = [e for e in examples(FORMAT) if "stories" in e]
        self.assertEqual([set(e) for e in epics], [EPIC_FIELDS])

    def test_ticket_example_shows_story_and_tasks(self):
        full = examples(FORMAT)[0]
        self.assertIsInstance(full["story"], str)
        self.assertIn("failing", full["tasks"][0])

    def test_sizes(self):
        self.assertLessEqual(words(FORMAT), 800)
        self.assertLessEqual(words(SKILL / "SKILL.md"), 1200)


class Epics(unittest.TestCase):
    def test_every_epic_file_lists_exactly_its_tickets(self):
        tickets = {p.stem: parse(p) for p in (REPO / ".aegis" / "tickets").glob("*.yaml")}
        files = list((REPO / ".aegis" / "epics").glob("*.yaml"))
        self.assertTrue(files)
        for path in files:
            epic = parse(path)
            self.assertEqual(epic["id"], path.stem)
            self.assertLessEqual(EPIC_FIELDS, set(epic), path.name)
            self.assertIsInstance(epic["done_when"], str)
            self.assertEqual(len(epic["stories"]), len(set(epic["stories"])), "a story is listed twice")
            self.assertEqual(set(epic["stories"]), {t for t, v in tickets.items() if v.get("epic") == epic["id"]})


if __name__ == "__main__":
    unittest.main(verbosity=1)
