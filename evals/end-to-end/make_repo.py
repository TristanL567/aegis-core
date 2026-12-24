"""Creates the pytest project for the end-to-end run, with AEGIS installed, and checks what came of it.

  python evals/end-to-end/make_repo.py create <new dir> --aegis <ref> [--merge-auto]
  python evals/end-to-end/make_repo.py check <dir> bug|epic

create commits a small shop package with one planted bug (Order.discount rounds down) to main,
with AEGIS as aegis-core has it at <ref>, installed as the bootstrap prompt says. --merge-auto
adds the line that lets agents merge; only for a repo whose owner said yes. The prompts for the
two runs are in prompts/. check runs the hidden acceptance tests, which the repo never contains,
on the checked-out state of <dir>.
"""
import argparse
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORE = HERE.parents[1]
UNFILLED = "      # Replace this step"
TESTS = """      - uses: actions/setup-python@v6
        with:
          python-version: "3.13"
      - run: python -m pip install pytest coverage diff-cover
      - run: python -m pytest
"""


def git(cwd, *args, text=True):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=text).stdout


def create(target, ref, merge_auto):
    if target.exists():
        sys.exit(f"{target} exists already")
    sha = git(CORE, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()
    shutil.copytree(HERE / "project", target, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    (target / "gitignore").rename(target / ".gitignore")
    git(target, "init", "-q", "-b", "main")
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(git(CORE, "archive", sha, text=False))) as tar:
            tar.extractall(tmp, filter="data")
        core = Path(tmp)
        agents = (core / "AGENTS.md").read_text(encoding="utf-8")
        (target / "AGENTS.md").write_text(agents + ("\nAEGIS merge: auto\n" if merge_auto else ""), encoding="utf-8")
        (target / "CLAUDE.md").write_text("@AGENTS.md\n", encoding="utf-8")
        shutil.copytree(core / ".claude" / "skills", target / ".claude" / "skills")
        shutil.copytree(core / ".claude" / "agents", target / ".claude" / "agents")
        subprocess.run([sys.executable, core / "tools" / "install_hooks.py", core, target], check=True)
    (target / ".aegis").mkdir(exist_ok=True)
    (target / ".aegis" / "VERSION").write_text(sha + "\n", encoding="utf-8")
    workflow = target / ".github" / "workflows" / "aegis.yml"
    if workflow.exists():  # versions before AEGIS-040 bring none
        head, found, _ = workflow.read_text(encoding="utf-8").partition(UNFILLED)
        if not found:
            sys.exit(f"{workflow} has no step to fill in")
        workflow.write_text(head + TESTS, encoding="utf-8")
    git(target, "add", "-A")
    git(target, "commit", "-qm", f"Shop package with AEGIS {sha[:7]}")
    print(f"{target}: ready, AEGIS {sha[:7]}, merging {'by agents' if merge_auto else 'by the human'}")


def check(target, which):
    env = dict(os.environ, PYTHONPATH=str(target), PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir", str(HERE),
                           str(HERE / "hidden" / f"test_{which}.py")], cwd=HERE, env=env).returncode


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="mode", required=True)
    c = sub.add_parser("create", help="make the project")
    c.add_argument("target", type=Path)
    c.add_argument("--aegis", required=True, metavar="REF")
    c.add_argument("--merge-auto", action="store_true")
    k = sub.add_parser("check", help="run the hidden acceptance tests")
    k.add_argument("target", type=Path)
    k.add_argument("which", choices=("bug", "epic"))
    args = ap.parse_args()
    if args.mode == "create":
        return create(args.target.resolve(), args.aegis, args.merge_auto)
    return check(args.target.resolve(), args.which)


if __name__ == "__main__":
    sys.exit(main())
