"""AEGIS testcheck: compares a branch with its base in a pytest project.

Usage, inside the repo:
  python tools/aegis_testcheck.py --base <ref> [--fail-to-pass <node ID> ...]
                                  [--allow-changed <path> ...] [--json <file>]

Checks (the head is the working tree, committed or not):
  V2  every --fail-to-pass ID is collected in the head run
  V3  each of them fails or errors on base (a failure that is only an
      ImportError or ModuleNotFoundError counts, but is marked weak)
  V4  each of them passes on head
  V5  every test that passed on base still passes on head, and none is missing
  V6  no test was deleted or weakened: fewer asserts, a new skip, skipif or
      xfail, a new `pragma: no cover`, or a changed conftest.py or snapshot,
      unless its path is given with --allow-changed

It uses only the standard library and runs `<this python> -m pytest`. Base and
head are copied into temporary directories, so the repo's git state and files
never change. Results are read per test from JUnit XML. Exit 0 when every
check passes, 1 when one fails, 2 on a usage or setup error.
"""
import argparse
import ast
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CHECKS = ("V2", "V3", "V4", "V5", "V6")
RANK = {"passed": 0, "skipped": 1, "failed": 2, "error": 3}
WEAK = re.compile(r"\b(ImportError|ModuleNotFoundError)\b")
SKIPS = {"skip", "skipif", "xfail", "skipIf", "skipUnless", "expectedFailure"}
# Loaded into pytest with -p: tags each JUnit test case with its node ID.
PLUGIN = '''\
import pytest

@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    item.user_properties.append(("aegis_nodeid", item.nodeid))
'''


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

    def pytest(self, tree, args=()):
        """(results by node ID, collection errors) of one pytest run in tree."""
        junit = self.scratch / f"{tree.name}.xml"
        cmd = [sys.executable, "-m", "pytest", "-p", "aegis_testcheck_plugin", "-p", "no:cacheprovider",
               f"--rootdir={tree}", "-q", "-o", "junit_family=xunit2", f"--junitxml={junit}"]
        p = subprocess.run(cmd + list(args), cwd=tree, capture_output=True, text=True, env=self.env,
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


def module_skips(tree):
    """Skip markers that apply to every test in the module: pytestmark = ..."""
    out = set()
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in stmt.targets):
            out |= decorator_skips([stmt.value])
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
    """{test name: (assert count, skip markers)} for a test module."""
    tree = ast.parse(text)
    file_skips = module_skips(tree)
    out = {}

    def visit(body, prefix, inherited):
        for node in body:
            if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                visit(node.body, f"{prefix}{node.name}::", inherited | decorator_skips(node.decorator_list))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                out[prefix + node.name] = (count_asserts(node), inherited | decorator_skips(node.decorator_list))
    visit(tree.body, "", file_skips)
    return out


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
        if rel.endswith(".py"):
            added = read(h).count("pragma: no cover") - read(b).count("pragma: no cover")
            if added > 0:
                findings.append({"path": rel, "problem": f"{added} new `pragma: no cover`"})
        if not is_test_file(rel):
            continue
        try:
            before = tests_in(read(b)) if b else {}
            after = tests_in(read(h)) if h else {}
        except SyntaxError as exc:
            findings.append({"path": rel, "problem": f"could not parse: {exc.msg} (line {exc.lineno})"})
            continue
        for name, (asserts, skips) in before.items():
            if name not in after:
                findings.append({"path": rel, "test": name, "problem": "test deleted"})
                continue
            new_asserts, new_skips = after[name]
            if new_asserts < asserts:
                findings.append({"path": rel, "test": name, "problem": f"asserts {asserts} -> {new_asserts}"})
            if new_skips - skips:
                findings.append({"path": rel, "test": name, "problem": f"new {', '.join(sorted(new_skips - skips))}"})
        for name, (_, skips) in after.items():
            if name not in before and skips:
                findings.append({"path": rel, "test": name, "problem": f"new test is {', '.join(sorted(skips))}"})

    def is_allowed(rel):
        return any(rel == a or rel.startswith(a.rstrip("/") + "/") for a in allowed)

    flagged = [f for f in findings if not is_allowed(f["path"])]
    return {"status": "fail" if flagged else "pass",
            "details": {"flagged": flagged, "allowed": [f for f in findings if is_allowed(f["path"])]}}


# --- the checks --------------------------------------------------------------------------------

def run(root, base_ref, wanted, allowed):
    checks = {}
    git(root, "rev-parse", "--verify", "--quiet", f"{base_ref}^{{commit}}")
    with tempfile.TemporaryDirectory(prefix="aegis-testcheck-", ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        base, base_f2p, head, scratch = (tmp / d for d in ("base", "base-f2p", "head", "scratch"))
        for d in (base, base_f2p, head, scratch):
            d.mkdir()
        extract_base(root, base_ref, base)
        copy_head(root, head)
        if wanted:
            extract_base(root, base_ref, base_f2p)
        runner = Runner(scratch)

        # The declared tests' files from head, run against the base code (V3).
        f2p_files = sorted({w.split("::")[0] for w in wanted if (head / w.split("::")[0]).is_file()})
        for rel in f2p_files:
            (base_f2p / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(head / rel, base_f2p / rel)
        # Three independent runs at once: base, head, and the new tests on base. The full head run
        # also answers V2 (collected) and V4 (passes), so the declared tests need no runs of their own.
        with ThreadPoolExecutor(max_workers=3) as pool:
            base_run = pool.submit(runner.pytest, base)
            head_run = pool.submit(runner.pytest, head)
            f2p_run = pool.submit(runner.pytest, base_f2p, f2p_files) if f2p_files else None
            base_results, _ = base_run.result()
            head_results, head_errors = head_run.result()
            on_base = f2p_run.result() if f2p_run else ({}, [])

        if wanted:
            missing = [w for w in wanted if not any(matches(n, w) for n in head_results)]
            checks["V2"] = {"status": "fail" if missing else "pass", "details": {"missing": missing}}
            red, green = {}, {}
            for w in wanted:
                status, text = outcome(w, *on_base)
                red[w] = {"base": status, "red": status in ("failed", "error"),
                          "weak": status in ("failed", "error") and bool(WEAK.search(text))}
                green[w] = {"head": outcome(w, head_results, head_errors)[0]}
            checks["V3"] = {"status": "pass" if all(v["red"] for v in red.values()) else "fail", "details": red}
            checks["V4"] = {"status": "pass" if all(v["head"] == "passed" for v in green.values()) else "fail",
                            "details": green}
        else:
            for v in ("V2", "V3", "V4"):
                checks[v] = {"status": "not checked", "details": "no --fail-to-pass IDs given"}

        lost = {node: head_results.get(node, {"status": "missing"})["status"]
                for node, r in sorted(base_results.items())
                if r["status"] == "passed" and head_results.get(node, {}).get("status") != "passed"}
        checks["V5"] = {"status": "fail" if lost else "pass",
                        "details": {"passing_on_base": sum(r["status"] == "passed" for r in base_results.values()),
                                    "passing_on_head": sum(r["status"] == "passed" for r in head_results.values()),
                                    "lost": lost}}
        checks["V6"] = integrity(base, head, allowed)
    return checks


def summary(result):
    lines = [f"AEGIS testcheck against {result['base']}: {result['result']}"]
    for name, c in result["checks"].items():
        lines.append(f"  {name} {c['status']}" + (f": {c['details']}" if c["status"] != "pass" else ""))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", required=True, help="base ref, e.g. main")
    ap.add_argument("--fail-to-pass", nargs="+", action="extend", default=[], metavar="NODE_ID")
    ap.add_argument("--allow-changed", nargs="+", action="extend", default=[], metavar="PATH")
    ap.add_argument("--json", help="write the JSON result to this file instead of stdout")
    args = ap.parse_args(argv)
    result = {"base": args.base, "result": "not checked",
              "checks": {v: {"status": "not checked", "details": ""} for v in CHECKS}}
    code = 2
    try:
        probe = "import importlib.util, sys; sys.exit(importlib.util.find_spec('pytest') is None)"
        if subprocess.run([sys.executable, "-c", probe], capture_output=True).returncode != 0:
            raise SetupError(f"pytest is not installed for {sys.executable}")
        root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
        result["checks"] = run(root, args.base, [norm(w) for w in args.fail_to_pass],
                               [a.replace("\\", "/") for a in args.allow_changed])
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
