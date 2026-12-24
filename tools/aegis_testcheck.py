"""AEGIS testcheck: compares a branch with its base in a pytest project.

Usage, inside the repo:
  python tools/aegis_testcheck.py --base <ref> [--ticket <ID>] [--fail-to-pass <node ID> ...]
                                  [--allow-changed <path> ...] [--seed <n>] [--json <file>] [--quick]

--ticket reads .aegis/tickets/<ID>.yaml: its tests block's fail_to_pass and
existing_tests_changed paths are added to --fail-to-pass and --allow-changed,
its size and diff_coverage_min drive V8 and V9, and a kind env-upgrade
ticket's environment block drives V12.

--quick, for use while coding, runs only V1, V2, V3, V4 and V6, in at most two
pytest runs of the declared tests alone; V4 then covers the criteria_map tests
too. It never replaces the full check, which a quick pass says is still needed.

Checks (the head is the working tree, committed or not):
  V1  the ticket is ready: every acceptance criterion (plain strings are AC1,
      AC2, ...) is in tests.criteria_map or tests.manual, and a bug ticket has
      tests.reproduction with command and observed_on_base
  V2  every --fail-to-pass ID, and every test in criteria_map, is collected in
      the head run
  V3  each of them fails or errors on base (a failure that is only an
      ImportError or ModuleNotFoundError counts, but is marked weak)
  V4  each of them passes on head
  V5  every test that passed on base still passes on head, and none is missing,
      except one V6 found deleted in a file given with --allow-changed, where
      the tests that are new must then pass
  V6  no test was deleted or weakened: fewer asserts, a new skip, skipif or
      xfail, a new `pragma: no cover`, a new ignore entry in filterwarnings
      (pyproject.toml, pytest.ini, setup.cfg, tox.ini), or a changed
      conftest.py or snapshot, unless its path is given with --allow-changed
  V7  the --fail-to-pass tests pass 5 times more on head, in one process, each
      time in a new order shuffled from one seed (--seed, else random; in the
      report); any failure, error, skip or rerun fails, and nothing is retried
  V8  in those runs, a ticket's size small blocks socket connections and
      time.sleep, and medium allows time.sleep and connections to localhost
      only; a blocked call fails, named. Not checked without a size or for large
  V9  with coverage.py and diff-cover importable, the head run goes under
      branch coverage and diff-cover's changed-line coverage against base
      must reach the ticket's diff_coverage_min (default 90); without either
      tool, not checked. They are never installed
  V12 env-upgrade only: the full suite runs on base under base_python and on
      head under head_python (with warnings_as_errors, the default, under
      -W error and filterwarnings = error); every test passing on base must
      pass on head, and at least one must pass on base. The lock file (uv.lock,
      or a .txt or .in requirements file pinned with ==) may change only the
      versions of packages in allowed_changes; another lock file is not read,
      and leaves V12 not checked unless parity fails. The interpreters must
      exist and have pytest; none is ever created

It uses only the standard library and runs `<this python> -m pytest`. Base and
head are copied into temporary directories, so the repo's git state and files
never change. Results are read per test from JUnit XML. Exit 0 when every
check passes, 1 when one fails, 2 on a usage or setup error (a malformed tests
block included). V6 compares the trees before any test runs. A ticket without
a tests block runs V5, V6 and V9 only, and V12 if it is an env-upgrade.
"""
import argparse
import ast
import io
import json
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CHECKS = ("V1", "V2", "V3", "V4", "V5", "V6", "V7", "V8", "V9", "V12")
FULL_ONLY = ("V5", "V7", "V8", "V9", "V12")  # not checked with --quick
RANK = {"passed": 0, "skipped": 1, "failed": 2, "error": 3}
# A red that is only an import failure: the failure message itself, not any mention in a traceback.
WEAK = re.compile(r"(?:collection failure\n)?(?:ImportError|ModuleNotFoundError)\b")
SKIPS = {"skip", "skipif", "xfail", "skipIf", "skipUnless", "expectedFailure"}
# Loaded into pytest with -p: tags each JUnit test case with its node ID, and for V7 and V8 repeats the
# fail-to-pass tests in shuffled order, records every non-pass, and blocks calls a test's size forbids.
# For --quick it keeps only the declared tests.
PLUGIN = '''\
import json, os, random, socket, time
import pytest

@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    item.user_properties.append(("aegis_nodeid", item.nodeid))

def belongs(node, ids):
    return any(node == w or node.startswith(w + "[") or node.startswith(w + "::") for w in ids)

# --quick: the only tests to run.
ONLY = json.loads(os.environ.get("AEGIS_TESTCHECK_ONLY") or "null")
if ONLY:
    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(items):
        items[:] = [i for i in items if belongs(i.nodeid, ONLY)]

# V7 and V8: set only for the repeated run of the fail-to-pass tests.
REPEAT = json.loads(os.environ.get("AEGIS_TESTCHECK_REPEAT") or "null")
if REPEAT:
    schedule, reports, blocked, current = [], [], [], [None]

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(items):
        chosen, rng = [i for i in items if belongs(i.nodeid, REPEAT["wanted"])], random.Random(REPEAT["seed"])
        items[:] = []
        for run in range(1, REPEAT["runs"] + 1):
            order = chosen[:]
            rng.shuffle(order)
            items.extend(order)
            schedule.extend([run] * len(order))

    from _pytest.runner import runtestprotocol

    # The same item runs again, so each run tears down every fixture (nextitem=None) and sets it up anew.
    # Running the protocol here also leaves no other plugin a chance to rerun a failure.
    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_protocol(item, nextitem):
        current[0] = (item.nodeid, schedule.pop(0))
        item.ihook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
        runtestprotocol(item, nextitem=None, log=True)
        item.ihook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)
        current[0] = None
        return True

    def pytest_runtest_logreport(report):
        if report.when == "call" or report.outcome != "passed":
            run = current[0][1] if current[0] else None
            reports.append({"test": report.nodeid, "run": run, "when": report.when, "outcome": report.outcome,
                            "text": str(report.longrepr)[-1000:] if report.longrepr else ""})

    def pytest_unconfigure(config):
        with open(REPEAT["out"], "w", encoding="utf-8") as f:
            json.dump({"reports": reports, "blocked": blocked}, f)

    if REPEAT["size"] in ("small", "medium"):
        real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex

        def block(call):
            blocked.append({"test": current[0][0] if current[0] else None, "call": call})
            raise RuntimeError(f"AEGIS testcheck: {call} is not allowed in a size {REPEAT['size']} test")

        def allowed(address):
            if REPEAT["size"] == "small":
                return False
            host = address[0] if isinstance(address, tuple) else None
            return isinstance(address, (str, bytes)) or host in ("localhost", "::1") or str(host).startswith("127.")

        def connect(self, address):
            if not allowed(address):
                block(f"socket.connect({address!r})")
            return real_connect(self, address)

        def connect_ex(self, address):
            if not allowed(address):
                block(f"socket.connect_ex({address!r})")
            return real_connect_ex(self, address)

        def sleep(seconds):
            block(f"time.sleep({seconds!r})")

        socket.socket.connect, socket.socket.connect_ex = connect, connect_ex
        if REPEAT["size"] == "small":
            time.sleep = sleep
'''
RUNS = 5  # V7: how often the fail-to-pass tests run on head
SIZES = ("small", "medium", "large")
WARNINGS_AS_ERRORS = ("-W", "error", "-o", "filterwarnings=error")  # V12's head run
CONFIGS = {"pyproject.toml", "pytest.ini", "setup.cfg", "tox.ini"}  # where V6 looks for filterwarnings


class SetupError(Exception):
    pass


def git(root, *args, binary=False):
    p = subprocess.run(["git", *args], cwd=root, capture_output=True)
    if p.returncode != 0:
        raise SetupError(f"git {' '.join(args)} failed: {p.stderr.decode('utf-8', 'replace').strip()}")
    return p.stdout if binary else p.stdout.decode("utf-8", "replace")


def norm(node_id):
    node_id = node_id.replace("\\", "/")
    while node_id.startswith("./"):
        node_id = node_id[2:]
    return node_id


def matches(node_id, wanted):
    """A collected node ID belongs to a wanted ID: equal, a parametrization, or inside it."""
    return node_id == wanted or node_id.startswith(wanted + "[") or node_id.startswith(wanted + "::")


def extract_base(root, ref, dest):
    data = git(root, "archive", "--format=tar", ref, binary=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        if hasattr(tarfile, "data_filter"):
            tar.extractall(dest, filter="data")
        else:
            tar.extractall(dest)


def copy_head(root, dest):
    """The working tree as it is: tracked and untracked files, ignored ones left out."""
    for rel in git(root, "ls-files", "-z", "-c", "-o", "--exclude-standard").split("\0"):
        src = root / rel
        if rel and src.is_file():
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest / rel)


def files(tree):
    return {p.relative_to(tree).as_posix(): p for p in tree.rglob("*") if p.is_file()}


class Runner:
    def __init__(self, scratch):
        self.scratch = scratch
        plugin_dir = scratch / "plugin"
        plugin_dir.mkdir()
        (plugin_dir / "aegis_testcheck_plugin.py").write_text(PLUGIN, encoding="utf-8")
        self.env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
                        PYTHONPATH=os.pathsep.join(filter(None, [str(plugin_dir), os.environ.get("PYTHONPATH")])))

    def pytest(self, tree, args=(), env=None, coverage_rc=None, python=None):
        """(results by node ID, collection errors) of one pytest run in tree, under coverage if coverage_rc,
        with this Python or the interpreter command python."""
        junit = self.scratch / f"{tree.name}.xml"
        cmd = [*(python or [sys.executable]), "-m",
               *(["coverage", "run", f"--rcfile={coverage_rc}", "-m"] if coverage_rc else []),
               "pytest", "-p", "aegis_testcheck_plugin", "-p", "no:cacheprovider",
               f"--rootdir={tree}", "-q", "-o", "junit_family=xunit2", f"--junitxml={junit}"]
        p = subprocess.run(cmd + list(args), cwd=tree, capture_output=True, text=True, env=dict(self.env, **(env or {})),
                           encoding="utf-8", errors="replace")
        if not junit.exists():
            raise SetupError(f"pytest exited {p.returncode} without results: {(p.stdout + p.stderr)[-500:]}")
        return parse_junit(junit)


def parse_junit(path):
    results, collect_errors = {}, []
    for case in ET.parse(path).iter("testcase"):
        props = {p.get("name"): p.get("value") for p in case.iter("property")}
        status, text = "passed", ""
        for child in case:
            if child.tag in ("failure", "error", "skipped"):
                kind = {"failure": "failed", "error": "error", "skipped": "skipped"}[child.tag]
                if RANK[kind] > RANK[status]:
                    status, text = kind, f"{child.get('message', '')}\n{child.text or ''}"
        node = props.get("aegis_nodeid")
        if node is None:  # not a test: a module that failed to collect
            collect_errors.append({"name": case.get("name", ""), "classname": case.get("classname", ""),
                                   "status": status, "text": text})
            continue
        old = results.get(node)
        if old is None or RANK[status] > RANK[old["status"]]:
            results[node] = {"status": status, "text": text}
    return results, collect_errors


def outcome(wanted, results, collect_errors):
    """Worst status of the tests a wanted ID names, with its failure text; ('missing', '') if none ran."""
    found = [r for node, r in results.items() if matches(node, wanted)]
    if found:
        worst = max(found, key=lambda r: RANK[r["status"]])
        return worst["status"], worst["text"]
    module = wanted.split("::")[0]
    dotted = module[:-3].replace("/", ".") if module.endswith(".py") else module.replace("/", ".")
    for e in collect_errors:
        if e["status"] == "error" and (e["name"] in (dotted, module) or e["classname"] in (dotted, module)
                                       or module in e["text"]):
            return "error", e["text"]
    return "missing", ""


# --- V6: what happened to the tests themselves -------------------------------------------------

def is_test_file(rel):
    name = rel.rsplit("/", 1)[-1]
    return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def is_guarded(rel):
    return rel.rsplit("/", 1)[-1] == "conftest.py" or "__snapshots__/" in rel or ".approved." in rel


def decorator_skips(decorators):
    out = set()
    for d in decorators:
        for node in ast.walk(d):
            name = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else None
            if name in SKIPS:
                out.add(name)
    return out


def module_marks(tree):
    """The markers that apply to every test in the module: pytestmark = ..."""
    out = []
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in stmt.targets):
            out += stmt.value.elts if isinstance(stmt.value, (ast.List, ast.Tuple)) else [stmt.value]
    return out


def count_asserts(fn):
    n = 0
    for node in ast.walk(fn):
        if isinstance(node, ast.Assert):
            n += 1
        elif isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
            if name.startswith("assert") or name in ("raises", "warns", "approx"):
                n += 1
    return n


def tests_in(text):
    """({test name: (assert count, skip markers by place)}, every place) for a test module. A place is
    the scope, "" for the module, "TestX::" for a class or the test's name, with the marker's code."""
    tree = ast.parse(text)
    out, places = {}, set()

    def marks(scope, decorators):
        found = {(scope, ast.dump(d)): decorator_skips([d]) for d in decorators}
        places.update(found)
        return found

    def visit(body, prefix, inherited):
        for node in body:
            if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                scope = f"{prefix}{node.name}::"
                visit(node.body, scope, {**inherited, **marks(scope, node.decorator_list)})
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                name = prefix + node.name
                out[name] = (count_asserts(node), {**inherited, **marks(name, node.decorator_list)})
    visit(tree.body, "", marks("", module_marks(tree)))
    return out, places


def skip_names(marks):
    return set().union(*marks.values())


STRING = re.compile(r'"((?:[^"\\]|\\.)*)"|\'([^\']*)\'')


def filter_ignores(text):
    """The ignore entries of every filterwarnings setting in a pytest config file: a TOML string or
    list of strings, or an ini value with its indented continuation lines."""
    entries, lines = [], text.splitlines()

    def unclosed(t):  # brackets inside strings don't count
        bare = STRING.sub("", t)
        return bare.count("[") > bare.count("]")

    for i, line in enumerate(lines):
        m = re.match(r"\s*filterwarnings\s*=\s*(.*)$", line)
        if not m:
            continue
        rest, j = m.group(1).strip(), i + 1
        if rest[:1] in ("[", '"', "'"):
            while unclosed(rest) and j < len(lines):
                rest, j = rest + "\n" + lines[j], j + 1
            entries += [a or b for a, b in STRING.findall(rest)]
            continue
        if rest:
            entries.append(rest)
        while j < len(lines) and lines[j][:1] in (" ", "\t") and lines[j].strip():
            if lines[j].strip()[:1] not in ("#", ";"):
                entries.append(lines[j].strip())
            j += 1
    return [e.strip() for e in entries if e.split(":", 1)[0].strip() == "ignore"]


def integrity(base_tree, head_tree, allowed):
    base, head = files(base_tree), files(head_tree)
    findings = []

    def read(p):
        return p.read_text(encoding="utf-8", errors="replace") if p else ""

    for rel in sorted(set(base) | set(head)):
        b, h = base.get(rel), head.get(rel)
        if b and h and b.read_bytes() == h.read_bytes():
            continue
        if is_guarded(rel):
            findings.append({"path": rel, "problem": "deleted" if not h else "added" if not b else "changed"})
            continue
        if rel.rsplit("/", 1)[-1] in CONFIGS:
            new = Counter(filter_ignores(read(h))) - Counter(filter_ignores(read(b)))
            findings += [{"path": rel, "problem": f"new filterwarnings ignore: {e}"} for e in new.elements()]
        if rel.endswith(".py"):
            added = read(h).count("pragma: no cover") - read(b).count("pragma: no cover")
            if added > 0:
                findings.append({"path": rel, "problem": f"{added} new `pragma: no cover`"})
        if not is_test_file(rel):
            continue
        try:
            before, on_base = tests_in(read(b)) if b else ({}, set())
            after, _ = tests_in(read(h)) if h else ({}, set())
        except SyntaxError as exc:
            findings.append({"path": rel, "problem": f"could not parse: {exc.msg} (line {exc.lineno})"})
            continue
        for name, (asserts, marks) in before.items():
            if name not in after:
                findings.append({"path": rel, "test": name, "problem": "test deleted"})
                continue
            new_asserts, skips, new_skips = after[name][0], skip_names(marks), skip_names(after[name][1])
            if new_asserts < asserts:
                findings.append({"path": rel, "test": name, "problem": f"asserts {asserts} -> {new_asserts}"})
            if new_skips - skips:
                findings.append({"path": rel, "test": name, "problem": f"new {', '.join(sorted(new_skips - skips))}"})
        for name, (_, marks) in after.items():  # a marker its class or module had on base isn't new
            skips = skip_names({place: m for place, m in marks.items() if place not in on_base})
            if name not in before and skips:
                findings.append({"path": rel, "test": name, "problem": f"new test is {', '.join(sorted(skips))}"})

    def is_allowed(rel):
        return any(rel == a or rel.startswith(a.rstrip("/") + "/") for a in allowed)

    flagged = [f for f in findings if not is_allowed(f["path"])]
    return {"status": "fail" if flagged else "pass",
            "details": {"flagged": flagged, "allowed": [f for f in findings if is_allowed(f["path"])]}}


# --- reading a ticket: the subset of YAML that tickets use, with the standard library ---------

KEY = re.compile(r"^([A-Za-z_][\w.-]*)\s*:(?:\s+|$)(.*)$")


def strip_comment(s):
    quote = None
    for i, ch in enumerate(s):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "'\"" and (i == 0 or s[i - 1] in " [,{:"):
            quote = ch
        elif ch == "#" and (i == 0 or s[i - 1] in " \t"):
            return s[:i].rstrip()
    return s.rstrip()


def split_flow(s):
    """Items of a flow list's inside, split on commas outside quotes and brackets."""
    items, buf, quote, depth = [], [], None, 0
    for ch in s:
        if quote:
            quote = None if ch == quote else quote
        elif ch in "'\"" and not "".join(buf).strip():
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == "," and depth == 0:
            items.append("".join(buf).strip())
            buf = []
            continue
        buf.append(ch)
    if "".join(buf).strip():
        items.append("".join(buf).strip())
    return items


def scalar(s):
    s = s.strip()
    if s.startswith("[") and s.endswith("]"):
        return [scalar(v) for v in split_flow(s[1:-1])]
    if s == "{}":
        return {}
    if s.startswith("{") and s.endswith("}"):
        raise ValueError(f"flow mapping {s} is not supported; write it in the block form, one `key: value` per line")
    if len(s) >= 2 and s[0] == s[-1] == '"':
        return re.sub(r'\\(["\\])', r"\1", s[1:-1])
    if len(s) >= 2 and s[0] == s[-1] == "'":
        return s[1:-1].replace("''", "'")
    if s in ("", "~", "null"):
        return None
    if s in ("true", "false"):
        return s == "true"
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    return s


def parse_yaml(text):
    """Mappings, block and flow lists, quoted and plain scalars, and > or | text."""
    lines = []  # (indent, content without comment, raw line)
    for raw in text.splitlines():
        content = strip_comment(raw)
        lines.append((len(raw) - len(raw.lstrip(" ")), content.strip(), raw))
    pos = 0

    def skip():
        nonlocal pos
        while pos < len(lines) and not lines[pos][1]:
            pos += 1

    def is_item(content):
        return content == "-" or content.startswith("- ")

    def block_text(indent, style):
        nonlocal pos
        body = []
        while pos < len(lines) and (not lines[pos][2].strip() or lines[pos][0] > indent):
            body.append(lines[pos][2])
            pos += 1
        while body and not body[-1].strip():
            body.pop()
        cut = min((len(b) - len(b.lstrip(" ")) for b in body if b.strip()), default=0)
        body = [b[cut:] for b in body]
        if style.startswith("|"):
            return "\n".join(body) + "\n"
        paragraphs = "\n".join(b.strip() for b in body).split("\n\n")
        return "\n".join(" ".join(p.split("\n")) for p in paragraphs) + "\n"

    def value(rest, indent):
        """The value after `key:` or `- ` on a line whose children are deeper than indent."""
        nonlocal pos
        if rest[:1] in (">", "|"):
            return block_text(indent, rest)
        if rest:  # a scalar, maybe continued on deeper lines
            line, parts = pos, [rest]
            while pos < len(lines) and lines[pos][1] and lines[pos][0] > indent:
                parts.append(lines[pos][1])
                pos += 1
            try:
                return scalar(" ".join(parts))
            except ValueError as exc:
                raise ValueError(f"line {line}: {exc}")
        skip()
        if pos < len(lines) and (lines[pos][0] > indent or (lines[pos][0] == indent and is_item(lines[pos][1]))):
            return node(lines[pos][0])
        return None

    def node(indent):
        skip()
        if pos < len(lines) and is_item(lines[pos][1]):
            return seq(indent)
        return mapping(indent)

    def seq(indent):
        nonlocal pos
        out = []
        while True:
            skip()
            if pos >= len(lines) or lines[pos][0] != indent or not is_item(lines[pos][1]):
                return out
            rest = lines[pos][1][1:].strip()
            if KEY.match(rest):  # `- key: value` starts a mapping at the item's text
                inner = len(lines[pos][2]) - len(lines[pos][2].lstrip(" -"))
                lines[pos] = (inner, rest, " " * inner + rest)
                out.append(mapping(inner))
            else:
                pos += 1
                out.append(value(rest, indent))

    def mapping(indent):
        nonlocal pos
        out = {}
        while True:
            skip()
            if pos >= len(lines) or lines[pos][0] != indent:
                return out
            m = KEY.match(lines[pos][1])
            if not m:
                raise ValueError(f"line {pos + 1}: expected `key: value`, got {lines[pos][2].strip()!r}")
            pos += 1
            out[m.group(1)] = value(m.group(2).strip(), indent)

    result = node(0)
    skip()
    if pos < len(lines):
        raise ValueError(f"line {pos + 1}: unexpected indentation")
    return result


def load_ticket(root, tid):
    path = root / ".aegis" / "tickets" / f"{tid}.yaml"
    try:
        ticket = parse_yaml(path.read_text(encoding="utf-8-sig"))
    except OSError:
        raise SetupError(f"ticket {tid}: cannot read .aegis/tickets/{tid}.yaml")
    except ValueError as exc:
        raise SetupError(f"ticket {tid}: {exc}")
    if not isinstance(ticket, dict):
        raise SetupError(f"ticket {tid}: not a mapping")
    tests = ticket.get("tests")
    if tests is not None and not isinstance(tests, dict):
        raise SetupError(f"ticket {tid}: tests must be a mapping")
    for field in ("criteria_map", "manual") if tests else ():
        if tests.get(field) is not None and not isinstance(tests[field], dict):
            raise SetupError(f"ticket {tid}: tests.{field} must be a mapping of criterion IDs")
    for e in as_list(tests.get("existing_tests_changed")) if tests else ():
        if isinstance(e, list) or isinstance(e, dict) and not e.get("path"):
            raise SetupError(f"ticket {tid}: every tests.existing_tests_changed entry needs a path")
    return ticket


def as_list(v):
    return [] if v is None else v if isinstance(v, list) else [v]


def readiness(ticket):
    """V1: every criterion has tests or a manual reason; a bug has its reproduction."""
    tests = ticket["tests"]
    mapped = tests.get("criteria_map") or {}
    manual = tests.get("manual") or {}
    ids = []
    for n, c in enumerate(as_list(ticket.get("acceptance_criteria")), 1):
        ids.append(str(c["id"]) if isinstance(c, dict) and c.get("id") else f"AC{n}")
    unmapped = [i for i in ids if not as_list(mapped.get(i)) and not manual.get(i)]
    problems = [f"{i} is in neither criteria_map nor manual" for i in unmapped]
    if ticket.get("kind") == "bug":
        repro = tests.get("reproduction") or {}
        if not isinstance(repro, dict) or not repro.get("command") or not repro.get("observed_on_base"):
            problems.append("a bug ticket needs tests.reproduction with command and observed_on_base")
    return {"status": "fail" if problems else "pass", "details": {"criteria": ids, "problems": problems}}


# --- V7, V8, V9 --------------------------------------------------------------------------------

def repeated(wanted, out, seed, size):
    """V7 and V8 from the repeated run's record."""
    data = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {"reports": [], "blocked": []}
    failures = [r for r in data["reports"] if r["outcome"] != "passed"]
    ran = [r["test"] for r in data["reports"] if r["when"] == "call"]
    missing = [w for w in wanted if not any(matches(t, w) for t in ran)]
    v7 = {"status": "fail" if failures or missing else "pass",
          "details": {"seed": seed, "runs": RUNS, "executed": len(ran), "failures": failures, "not_run": missing}}
    if size in ("small", "medium"):
        v8 = {"status": "fail" if data["blocked"] else "pass", "details": {"size": size, "blocked": data["blocked"]}}
    else:
        v8 = {"status": "not checked", "details": f"size {size} allows anything" if size else "no size given"}
    return v7, v8


# V9 in one interpreter, saving a start: coverage's XML in head, whose paths are repo-relative, then
# diff-cover in the repo, where it reads the git diff. Exit 3: coverage recorded nothing.
COVER = """\
import os, sys
import coverage
from diff_cover.diff_cover_tool import main
rc, head, xml, root = sys.argv[1:5]
os.chdir(head)
cov = coverage.Coverage(config_file=rc)
cov.load()
try:
    cov.xml_report(outfile=xml)
except Exception as exc:
    print(exc)
    sys.exit(3)
os.chdir(root)
sys.exit(main(["diff-cover", xml, *sys.argv[5:]]))
"""


def changed_coverage(root, base_ref, head, scratch, rc, minimum):
    """V9: diff-cover's changed-line coverage of the head run's coverage data, against minimum."""
    xml, report = scratch / "coverage.xml", scratch / "diff-cover.json"
    p = subprocess.run([sys.executable, "-c", COVER, str(rc), str(head), str(xml), str(root),
                        f"--compare-branch={base_ref}", "--include-untracked", "--branch-coverage", "-q",
                        f"--format=json:{report}"],
                       cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode == 3:
        return {"status": "not checked", "details": f"coverage recorded nothing: {(p.stdout + p.stderr).strip()[-300:]}"}
    if p.returncode != 0 or not report.exists():
        raise SetupError(f"diff-cover exited {p.returncode}: {(p.stdout + p.stderr).strip()[-500:]}")
    data = json.loads(report.read_text(encoding="utf-8"))
    percent = data.get("total_percent_covered", 100)
    uncovered = {path: s.get("violation_lines") for path, s in (data.get("src_stats") or {}).items()
                 if s.get("violation_lines")}
    return {"status": "fail" if percent < minimum else "pass",
            "details": {"percent": percent, "min": minimum, "lines": data.get("total_num_lines", 0),
                        "uncovered": uncovered}}


# --- V12: env-upgrade --------------------------------------------------------------------------

def package(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def lock_format(path):
    """uv for uv.lock, requirements for a .txt or .in file, else None: a format V12 doesn't read."""
    name = path.rsplit("/", 1)[-1]
    return "uv" if name == "uv.lock" else "requirements" if name.endswith((".txt", ".in")) else None


def lock_versions(text, path):
    """{package: sorted versions} of uv.lock, or of a requirements file pinned with ==."""
    out = {}
    if lock_format(path) == "uv":
        for block in re.split(r"^\[\[package\]\][ \t]*$", text, flags=re.M)[1:]:
            block = re.split(r"^\[", block, maxsplit=1, flags=re.M)[0]  # up to the package's next table
            name = re.search(r'^name\s*=\s*"([^"]+)"', block, re.M)
            version = re.search(r'^version\s*=\s*"([^"]+)"', block, re.M)
            if name:
                out.setdefault(package(name.group(1)), set()).add(version.group(1) if version else "")
    else:
        for line in text.splitlines():
            m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*===?\s*([^\s;\\#]+)", line)
            if m:
                out.setdefault(package(m.group(1)), set()).add(m.group(2))
    return {name: sorted(v) for name, v in out.items()}


def lock_diff(base_text, head_text, path, allowed):
    """Packages whose versions differ between base and head, and those of them not in allowed."""
    if lock_format(path) is None:
        return {"path": path, "status": "not checked",
                "details": f"{path}: only uv.lock and requirements files (.txt, .in) are read"}
    base, head = lock_versions(base_text, path), lock_versions(head_text, path)
    allowed = {package(a) for a in allowed}
    changed = {n: [base.get(n, []), head.get(n, [])] for n in sorted(set(base) | set(head))
               if base.get(n, []) != head.get(n, [])}
    return {"path": path, "changed": changed, "not_allowed": [n for n in changed if n not in allowed]}


def interpreter(root, spec, field):
    """{command, version} of an existing interpreter with pytest, named by a path or a command."""
    if isinstance(spec, list) and spec:
        cmd = [str(s) for s in spec]
    elif isinstance(spec, str) and spec.strip():
        path = Path(spec) if Path(spec).is_absolute() else root / spec
        if path.is_file():
            cmd = [str(path)]
        else:
            cmd = [c[1:-1] if len(c) > 1 and c[0] == c[-1] and c[0] in "\"'" else c
                   for c in shlex.split(spec, posix=os.name != "nt")]
    else:
        raise SetupError(f"environment.{field} must name an interpreter")
    probe = "import sys, importlib.util as u; print(sys.version.split()[0], bool(u.find_spec('pytest')))"
    try:
        p = subprocess.run(cmd + ["-c", probe], cwd=root, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
    except OSError as exc:
        raise SetupError(f"environment.{field} {spec!r} cannot be run: {exc}")
    out = p.stdout.split()
    if p.returncode != 0 or len(out) < 2:
        raise SetupError(f"environment.{field} {spec!r} exited {p.returncode}: {(p.stdout + p.stderr)[-300:]}")
    if out[-1] != "True":
        raise SetupError(f"environment.{field} {spec!r} has no pytest")
    return {"command": spec, "version": out[-2], "cmd": cmd}


def environment(root, ticket, tid):
    """V12's settings from a kind env-upgrade ticket's environment block."""
    env = ticket.get("environment")
    if not isinstance(env, dict) or not env.get("base_python") or not env.get("head_python"):
        raise SetupError(f"ticket {tid}: kind env-upgrade needs an environment block with base_python "
                         f"and head_python")
    warn = env.get("warnings_as_errors", True)
    if not isinstance(warn, bool):
        raise SetupError(f"ticket {tid}: environment.warnings_as_errors must be true or false")
    lock = env.get("lock")
    if lock is not None and not isinstance(lock, str):
        raise SetupError(f"ticket {tid}: environment.lock must be a path")
    return {"base": interpreter(root, env["base_python"], "base_python"),
            "head": interpreter(root, env["head_python"], "head_python"),
            "lock": norm(lock) if lock else None, "allowed": [str(a) for a in as_list(env.get("allowed_changes"))],
            "warnings_as_errors": warn}


def lost_tests(base_results, head_results):
    """Tests passing on base that on head fail, error, are skipped or are missing."""
    return {node: head_results.get(node, {"status": "missing"})["status"]
            for node, r in sorted(base_results.items())
            if r["status"] == "passed" and head_results.get(node, {}).get("status") != "passed"}


def parity(env, base_tree, head_tree, base_run, head_run):
    """V12 from the runs, (results, collection errors), under base_python and head_python, and the lock
    file in both trees."""
    (base_results, base_errors), (head_results, head_errors) = base_run, head_run
    lost = lost_tests(base_results, head_results)
    passing = sum(r["status"] == "passed" for r in base_results.values())
    problems = [] if passing else ["no test passed on base under base_python, so parity proves nothing"]
    lock = "no lock given"
    if env["lock"]:
        b, h = base_tree / env["lock"], head_tree / env["lock"]
        if not b.is_file() and not h.is_file():
            raise SetupError(f"environment.lock {env['lock']} is in neither base nor head")
        b, h = (p.read_text(encoding="utf-8", errors="replace") if p.is_file() else "" for p in (b, h))
        lock = lock_diff(b, h, env["lock"], env["allowed"])
    bad = lost or problems or (isinstance(lock, dict) and lock.get("not_allowed"))
    unread = isinstance(lock, dict) and lock.get("status") == "not checked"
    return {"status": "fail" if bad else "not checked" if unread else "pass",
            "details": {"base_python": {k: env["base"][k] for k in ("command", "version")},
                        "head_python": {k: env["head"][k] for k in ("command", "version")},
                        "warnings_as_errors": env["warnings_as_errors"],
                        "parity": {"passing_on_base": passing,
                                   "passing_on_head": sum(r["status"] == "passed" for r in head_results.values()),
                                   "lost": lost},
                        "problems": problems,
                        "collection_errors": {side: [{"module": e["classname"] or e["name"], "text": e["text"][-300:]}
                                                     for e in errors]
                                              for side, errors in (("base", base_errors), ("head", head_errors))},
                        "lock": lock}}


# --- the checks --------------------------------------------------------------------------------

def declared(wanted, collect, on_base, on_head, green_too=()):
    """V2, V3 and V4 of the wanted tests from two runs, (results, collection errors). collect: more tests
    that V2 must find; green_too: more tests that V4 must see pass."""
    checks, must_collect = {}, list(dict.fromkeys([*wanted, *collect]))
    if must_collect:
        missing = [w for w in must_collect if not any(matches(n, w) for n in on_head[0])]
        checks["V2"] = {"status": "fail" if missing else "pass", "details": {"missing": missing}}
    if wanted:
        red = {}
        for w in wanted:
            status, text = outcome(w, *on_base)
            red[w] = {"base": status, "red": status in ("failed", "error"),
                      "weak": status in ("failed", "error") and bool(WEAK.match(text))}
        checks["V3"] = {"status": "pass" if all(v["red"] for v in red.values()) else "fail", "details": red}
    green = {w: {"head": outcome(w, *on_head)[0]} for w in dict.fromkeys([*wanted, *green_too])}
    if green:
        checks["V4"] = {"status": "pass" if all(v["head"] == "passed" for v in green.values()) else "fail",
                        "details": green}
    return checks


def run_quick(root, base_ref, wanted, allowed, collect):
    """--quick: V2, V3, V4 and V6, running only the wanted tests on base and those and collect on head."""
    git(root, "rev-parse", "--verify", "--quiet", f"{base_ref}^{{commit}}")
    with tempfile.TemporaryDirectory(prefix="aegis-testcheck-", ignore_cleanup_errors=True) as tmp:
        base, head, scratch = (Path(tmp) / d for d in ("base", "head", "scratch"))
        for d in (base, head, scratch):
            d.mkdir()
        extract_base(root, base_ref, base)
        copy_head(root, head)
        v6 = integrity(base, head, allowed)  # before the tests' files are copied into base
        runner = Runner(scratch)

        def only(tree, ids):
            paths = declared_files(head, ids)
            # Without the flag, one module that can't be imported would stop the other modules' tests.
            return runner.pytest(tree, [*paths, "--continue-on-collection-errors"],
                                 {"AEGIS_TESTCHECK_ONLY": json.dumps(ids)}) if paths else ({}, [])

        for rel in declared_files(head, wanted):
            (base / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(head / rel, base / rel)
        with ThreadPoolExecutor(max_workers=2) as pool:
            on_base = pool.submit(only, base, wanted)
            on_head = pool.submit(only, head, [*wanted, *collect])
            checks = declared(wanted, collect, on_base.result(), on_head.result(), green_too=collect)
    checks.setdefault("V3", {"status": "not checked", "details": "no --fail-to-pass IDs given"})
    return {**checks, "V6": v6, **{v: {"status": "not checked", "details": "quick"} for v in FULL_ONLY}}


def declared_files(head, ids):
    return sorted({w.split("::")[0] for w in ids if (head / w.split("::")[0]).is_file()})


def run(root, base_ref, wanted, allowed, collect=(), size=None, minimum=90, seed=0, tools=(), env=None):
    """collect: more node IDs that must be collected (V2), such as a ticket's criteria_map tests.
    size: the fail-to-pass tests' size (V8); minimum: the changed-line coverage floor (V9); seed: V7's
    shuffle; tools: which of coverage and diff_cover are importable; env: V12's settings, from
    environment()."""
    checks = {}
    git(root, "rev-parse", "--verify", "--quiet", f"{base_ref}^{{commit}}")
    with tempfile.TemporaryDirectory(prefix="aegis-testcheck-", ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        base, base_f2p, head, head_f2p, scratch = (tmp / d for d in ("base", "base-f2p", "head", "head-f2p",
                                                                    "scratch"))
        for d in (base, base_f2p, head, head_f2p, scratch):
            d.mkdir()
        extract_base(root, base_ref, base)
        copy_head(root, head)
        checks["V6"] = integrity(base, head, allowed)  # before any run writes into the trees
        if wanted:
            extract_base(root, base_ref, base_f2p)
            copy_head(root, head_f2p)  # its own copy: the head run may write files into head
        base_env, head_env = tmp / "base-env", tmp / "head-env"
        if env:
            for d in (base_env, head_env):
                d.mkdir()
            extract_base(root, base_ref, base_env)
            copy_head(root, head_env)
        runner = Runner(scratch)
        missing_tools = [name for mod, name in (("coverage", "coverage"), ("diff_cover", "diff-cover"))
                         if mod not in tools]
        rc = None
        if not missing_tools:
            rc = scratch / "coveragerc"
            rc.write_text(f"[run]\nbranch = True\nrelative_files = True\nsource = .\n"
                          f"data_file = {(scratch / 'coverage.data').as_posix()}\n", encoding="utf-8")
        repeat_out = scratch / "repeat.json"
        repeat_env = {"AEGIS_TESTCHECK_REPEAT": json.dumps({"wanted": wanted, "runs": RUNS, "seed": seed,
                                                            "size": size, "out": str(repeat_out)})}

        # The declared tests' files from head, run against the base code (V3).
        f2p_files = declared_files(head, wanted)
        for rel in f2p_files:
            (base_f2p / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(head / rel, base_f2p / rel)
        # Four independent runs at once: base; head, under coverage for V9; the new tests on base; and
        # the new tests repeated on head (V7, V8). The full head run also answers V2 (collected) and V4
        # (passes), so the declared tests need no runs of their own. An env-upgrade adds two (V12):
        # base under base_python, and head under head_python.
        with ThreadPoolExecutor(max_workers=6) as pool:
            base_run = pool.submit(runner.pytest, base)
            head_run = pool.submit(runner.pytest, head, coverage_rc=rc)
            f2p_run = pool.submit(runner.pytest, base_f2p, f2p_files) if f2p_files else None
            repeat_run = pool.submit(runner.pytest, head_f2p, f2p_files, repeat_env) if f2p_files else None
            if env:
                base_env_run = pool.submit(runner.pytest, base_env, python=env["base"]["cmd"])
                head_env_run = pool.submit(runner.pytest, head_env, WARNINGS_AS_ERRORS if env["warnings_as_errors"]
                                           else (), python=env["head"]["cmd"])
            base_results, _ = base_run.result()
            head_results, head_errors = head_run.result()
            on_base = f2p_run.result() if f2p_run else ({}, [])
            if repeat_run:
                repeat_run.result()
            if env:
                checks["V12"] = parity(env, base_env, head_env, base_env_run.result(), head_env_run.result())

        checks.update(declared(wanted, collect, on_base, (head_results, head_errors)))
        if wanted:
            checks["V7"], checks["V8"] = repeated(wanted, repeat_out, seed, size)
        for v in ("V2", "V3", "V4", "V7", "V8"):
            checks.setdefault(v, {"status": "not checked", "details": "no --fail-to-pass IDs given"})

        lost = lost_tests(base_results, head_results)
        deleted = [f"{f['path']}::{f['test']}" for f in checks["V6"]["details"]["allowed"]
                   if f["problem"] == "test deleted"]
        planned = [n for n, status in lost.items() if status == "missing" and any(matches(n, d) for d in deleted)]
        lost = {n: status for n, status in lost.items() if n not in planned}
        changed = {n.split("::")[0] for n in planned}  # a renamed test is new there, and must pass
        lost.update({n: r["status"] for n, r in head_results.items() if n not in base_results
                     and n.split("::")[0] in changed and r["status"] in ("failed", "error")})
        checks["V5"] = {"status": "fail" if lost else "pass",
                        "details": {"passing_on_base": sum(r["status"] == "passed" for r in base_results.values()),
                                    "passing_on_head": sum(r["status"] == "passed" for r in head_results.values()),
                                    "lost": lost, "allowed": planned}}
        if missing_tools:
            checks["V9"] = {"status": "not checked",
                            "details": f"{' and '.join(missing_tools)} not installed for {sys.executable}"}
        else:
            checks["V9"] = changed_coverage(root, base_ref, head, scratch, rc, minimum)
        checks.setdefault("V12", {"status": "not checked", "details": "not an env-upgrade ticket"})
    return checks


def summary(result):
    lines = [f"AEGIS testcheck against {result['base']}: {result['result']}"]
    if result["mode"] == "quick" and result["result"] == "pass":
        lines[0] += " (quick; the full check is still needed: run it again without --quick)"
    for name, c in result["checks"].items():
        lines.append(f"  {name} {c['status']}" + (f": {c['details']}" if c["status"] != "pass" else ""))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", required=True, help="base ref, e.g. main")
    ap.add_argument("--ticket", metavar="ID", help="read fail_to_pass, existing_tests_changed and V1 from this ticket")
    ap.add_argument("--fail-to-pass", nargs="+", action="extend", default=[], metavar="NODE_ID")
    ap.add_argument("--allow-changed", nargs="+", action="extend", default=[], metavar="PATH")
    ap.add_argument("--seed", type=int, help="V7's shuffle seed; default: a random one, given in the report")
    ap.add_argument("--quick", action="store_true",
                    help="run only V1-V4 and V6 on the declared tests; the full check is still needed")
    ap.add_argument("--json", help="write the JSON result to this file instead of stdout")
    args = ap.parse_args(argv)
    result = {"base": args.base, "ticket": args.ticket, "mode": "quick" if args.quick else "full",
              "result": "not checked",
              "checks": {v: {"status": "not checked", "details": ""} for v in CHECKS}}
    code = 2
    try:
        probe = ("import importlib.util as u; "
                 "print(' '.join(m for m in ('pytest', 'coverage', 'diff_cover') if u.find_spec(m)))")
        p = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True)
        tools = p.stdout.split() if p.returncode == 0 else []
        if "pytest" not in tools:
            raise SetupError(f"pytest is not installed for {sys.executable}")
        size, minimum = None, 90
        seed = args.seed if args.seed is not None else random.SystemRandom().randrange(2 ** 32)
        root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
        wanted, allowed, collect, v1, env = list(args.fail_to_pass), list(args.allow_changed), [], None, None
        if args.ticket:
            ticket = load_ticket(root, args.ticket)
            if ticket.get("kind") == "env-upgrade":
                if args.quick:
                    raise SetupError(f"ticket {args.ticket}: --quick can't check kind env-upgrade, whose V12 needs "
                                     f"the full suite")
                env = environment(root, ticket, args.ticket)
            if ticket.get("tests") is not None:
                tests = ticket["tests"]
                v1 = readiness(ticket)
                wanted += [str(w) for w in as_list(tests.get("fail_to_pass"))]
                allowed += [str(e["path"]) if isinstance(e, dict) else str(e)
                            for e in as_list(tests.get("existing_tests_changed")) if e]
                collect = [str(t) for ids in (tests.get("criteria_map") or {}).values() for t in as_list(ids)]
                size, minimum = tests.get("size"), tests.get("diff_coverage_min", 90)
                if size is not None and size not in SIZES:
                    raise SetupError(f"ticket {args.ticket}: tests.size must be one of {', '.join(SIZES)}")
                if isinstance(minimum, bool) or not isinstance(minimum, (int, str)):
                    raise SetupError(f"ticket {args.ticket}: tests.diff_coverage_min must be a number")
                try:
                    minimum = float(minimum) if isinstance(minimum, str) else minimum
                except ValueError:
                    raise SetupError(f"ticket {args.ticket}: tests.diff_coverage_min must be a number")
        wanted, allowed, collect = ([norm(i) for i in ids] for ids in (wanted, allowed, collect))
        if args.quick and not wanted + collect:
            raise SetupError("--quick has no test to run: name some in the ticket's fail_to_pass or criteria_map, "
                             "or with --fail-to-pass")
        if args.quick:
            checks = run_quick(root, args.base, wanted, allowed, collect)
        else:
            checks = run(root, args.base, wanted, allowed, collect, size, minimum, seed, tools, env)
        why = "no tests block in the ticket" if args.ticket else "no --ticket given"
        checks["V1"] = v1 or {"status": "not checked", "details": why}
        result["checks"] = {v: checks[v] for v in CHECKS}
        if args.ticket and v1 is None and not args.quick:
            for v in ("V2", "V3", "V4", "V7", "V8"):
                if result["checks"][v]["status"] == "not checked":
                    result["checks"][v]["details"] = why
        failed = any(c["status"] == "fail" for c in result["checks"].values())
        result["result"], code = ("fail", 1) if failed else ("pass", 0)
    except SetupError as exc:
        for c in result["checks"].values():
            c["details"] = str(exc)
        result["error"] = str(exc)
    text = json.dumps(result, indent=2)
    if args.json:
        Path(args.json).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    print(summary(result) if "error" not in result else f"AEGIS testcheck: {result['error']}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
