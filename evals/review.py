#!/usr/bin/env python3
"""Measure how many known bugs a reviewer finds with the brief in SKILL.md.

  python3 evals/review.py OUT_DIR [--seats astra-medium,terra-high] [--cases snooze] [--runs 2] [--parallel 6]

The cases are six real T3 Code bugs, collected by Omar Ibrahim for ostack (MIT), downloaded at a fixed commit.
A bug counts as caught only if a test that the reviewer wrote fails on the buggy code and passes on the real fix.
No model does the grading. Reviewers use your own logins and usage. Needs git and Node 22.18 or later.
"""
import argparse
import json
import re
import shutil
import statistics
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

OSTACK = "https://github.com/omaribrahim6/ostack"
COMMIT = "f4fdc38e4091f7ec8f253af03d3c1f989a9734b6"
SEATS = {
    "luna-xhigh": "codex exec --skip-git-repo-check -s workspace-write -m gpt-6-luna -c model_reasoning_effort=xhigh -",
    "luna-medium": "codex exec --skip-git-repo-check -s workspace-write -m gpt-6-luna -c model_reasoning_effort=medium -",
    "astra-medium": "codex exec --skip-git-repo-check -s workspace-write -m gpt-6.3-astra -c model_reasoning_effort=medium -",
    "sol-high": "codex exec --skip-git-repo-check -s workspace-write -m gpt-6.2-sol -c model_reasoning_effort=high -",
    "terra-high": "codex exec --skip-git-repo-check -s workspace-write -m gpt-6.1-terra -c model_reasoning_effort=high -",
    "haiku": "claude -p --safe-mode --model claude-haiku-5-5 --permission-mode auto",
    "opus": "claude -p --safe-mode --model claude-opus-5-6 --permission-mode auto",
}
EXTRA = """
Name the test files finding-1.mjs, finding-2.mjs, and so on, in the root of the worktree, one bug in each. Each one
imports ./module.ts, uses node:assert/strict, runs with `node finding-N.mjs`, and exits 0 once its bug is fixed.
Do not search the web or other folders for the original project.

What the code must do:
"""


def git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=eval", "-c", "user.email=eval@example.com", *args],
                   cwd=cwd, check=True, capture_output=True)


def brief(repo):
    skill = (Path(__file__).resolve().parent.parent / "skills/mstack/SKILL.md").read_text()
    section = skill.split("### Brief for the reviewer and the tester")[1]
    text = "\n".join(line[2:] for line in re.search(r"(?:^>.*\n)+", section, re.M)[0].splitlines())
    for blank, value in {
        "<one sentence>": "add module.ts, which must do what is described at the end",
        "<base>...<commit>": "main...HEAD",
        "<worktree path>": str(repo),
        '<each dropped finding and the reason, or "nothing">': "nothing",
    }.items():
        assert text.count(blank) == 1, blank
        text = text.replace(blank, value)
    return text + "\n" + EXTRA


def passes(test, module):
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "package.json").write_text('{"type":"module"}')
        shutil.copy(module, Path(d) / "module.ts")
        shutil.copy(test, Path(d) / "finding.mjs")
        try:
            return subprocess.run(["node", "finding.mjs"], cwd=d, capture_output=True, timeout=20).returncode == 0
        except subprocess.TimeoutExpired:
            return False


def grade(test, case):
    if passes(test, case / "buggy.ts"):
        return "false alarm"  # the test does not fail on the code it was written for
    return "caught" if passes(test, case / "fixed.ts") else "other"  # other: fails on the real fix too


def review(job):
    seat, case, number, out = job
    folder = out / f"{seat}-{case.name}-{number}"
    repo = folder / "repo"
    repo.mkdir(parents=True)
    git("init", "-qb", "main", cwd=repo)
    (repo / "package.json").write_text('{"type":"module"}')
    git("add", ".", cwd=repo)
    git("commit", "-qm", "start", cwd=repo)
    git("checkout", "-qb", "change", cwd=repo)
    shutil.copy(case / "buggy.ts", repo / "module.ts")
    git("add", ".", cwd=repo)
    git("commit", "-qm", "add module", cwd=repo)
    started = time.monotonic()
    with open(folder / "output.txt", "wb") as log:
        try:
            code = subprocess.run(SEATS[seat].split(), cwd=repo, stdout=log, stderr=subprocess.STDOUT, timeout=1200,
                                  input=(brief(repo) + (case / "intent.md").read_text()).encode()).returncode
        except subprocess.TimeoutExpired:
            code = "timeout"
    verdicts = {t.name: grade(t, case) for t in sorted(repo.glob("finding-*.mjs"))}
    row = {"seat": seat, "case": case.name, "run": number, "exit": code, "caught": "caught" in verdicts.values(),
           "seconds": round(time.monotonic() - started), "findings": verdicts}
    print(json.dumps(row), flush=True)
    return row


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--seats", default="astra-medium,terra-high", help=", ".join(SEATS))
    ap.add_argument("--cases", default="", help="default: all")
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--parallel", type=int, default=6)
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)  # stops if it exists, so results never mix
    source = out / "ostack"
    git("clone", "-q", OSTACK, str(source), cwd=out)
    git("checkout", "-q", COMMIT, cwd=source)
    cases = [c for c in sorted((source / "evals/cases").iterdir())
             if c.is_dir() and (not args.cases or c.name in args.cases.split(","))]
    for case in cases:  # the grader must work before it grades anyone
        assert grade(case / "known.mjs", case) == "caught", f"{case.name}: the known test does not separate bug from fix"
    jobs = [(seat, case, n, out) for n in range(1, args.runs + 1) for case in cases for seat in args.seats.split(",")]
    with ThreadPoolExecutor(args.parallel) as pool:
        rows = list(pool.map(review, jobs))
    (out / "results.json").write_text(json.dumps(rows, indent=1) + "\n")
    for seat in args.seats.split(","):
        for n in range(1, args.runs + 1):
            mine = [r for r in rows if r["seat"] == seat and r["run"] == n]
            alarms = sum(v == "false alarm" for r in mine for v in r["findings"].values())
            print(f"{seat} run {n}: caught {sum(r['caught'] for r in mine)} of {len(mine)}, false alarms {alarms}, "
                  f"median {statistics.median(r['seconds'] for r in mine):g} s, "
                  f"failed runs {sum(r['exit'] != 0 for r in mine)}")


if __name__ == "__main__":
    main()
