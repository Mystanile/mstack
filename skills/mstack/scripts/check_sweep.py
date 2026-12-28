#!/usr/bin/env python3
"""Make sure that a full test of an app really covered every feature.

    python3 check_sweep.py [--map testkit/features] .mstack/sweep/results.md

Run it from inside the repository that was tested. The feature map is a folder
of Markdown files. Each journey in it is a line that starts with its name:

    - `cart-remove`: Delete an item while a filter is on. Proof: the others stay.

The results file names the commit, then has one line per journey. The path of
the evidence is relative to the results file:

    commit 3f2c1ab
    PASS cart-remove | cart-remove.png
    FAIL cart-export | cart-export.txt
    SKIP cart-scan | needs a real barcode scanner

Exit codes:
  0  every journey passed on this commit, each with its own evidence
  1  not ready: a journey failed, was skipped, is missing, or has no evidence
  2  cannot tell: the map, the results file, or the repository is not usable
"""

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

JOURNEY = re.compile(r"^[-*] `([^`|]+)`")
RESULT = re.compile(r"^(PASS|FAIL|SKIP) ([^|]+?) \| (\S.*)$")


class Unusable(Exception):
    pass


def git(*args):
    done = subprocess.run(["git", *args], capture_output=True, text=True)
    if done.returncode:
        raise Unusable(done.stderr.strip() or f"git {args[0]} failed")
    return done.stdout.strip()


def read(path):
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise Unusable(f"cannot read {path}: {error}")


def read_map(folder):
    """Return {journey: feature file}."""
    if not folder.is_dir():
        raise Unusable(f"no feature map at {folder}")
    journeys = {}
    for file in sorted(folder.rglob("*.md")):
        if file.name.lower() == "readme.md":
            continue
        names = [m[1] for line in read(file).splitlines() if (m := JOURNEY.match(line))]
        if not names:
            raise Unusable(f"{file} lists no journeys. Start each one with: - `name`: ...")
        for name in names:
            if name in journeys:
                raise Unusable(f"`{name}` is in the map twice: {journeys[name]} and {file}")
            journeys[name] = file
    if not journeys:
        raise Unusable(f"no feature files in {folder}")
    return journeys


def read_results(path):
    """Return the commit and {journey: (status, evidence or reason)}."""
    commit, results = None, {}
    for number, line in enumerate(read(path).splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("commit "):
            if commit:
                raise Unusable(f"{path}:{number} names a second commit")
            commit = line.split()[1]
        elif found := RESULT.match(line):
            status, name, detail = found.groups()
            if name in results:
                raise Unusable(f"{path}:{number} has a second result for `{name}`")
            results[name] = (status, detail.strip())
        else:
            raise Unusable(f"{path}:{number} is not a result line: {line}")
    if not commit:
        raise Unusable(f"{path} does not name the commit that was tested")
    return commit, results


def check(journeys, results, folder, since):
    """Return one message for each reason that the app is not ready."""
    problems, seen = [], {}
    for name, file in journeys.items():
        if name not in results:
            problems.append(f"MISSING {name}: no result ({file})")
            continue
        status, detail = results[name]
        if status == "SKIP":
            problems.append(f"SKIP {name}: {detail}")
            continue
        evidence = (folder / detail).resolve()
        if status == "FAIL":
            problems.append(f"FAIL {name}: see {evidence}")
        elif folder.resolve() not in evidence.parents or evidence.suffix == ".md":
            problems.append(f"NO EVIDENCE {name}: {detail} is not an evidence file in {folder}")
        elif not evidence.is_file() or not evidence.stat().st_size:
            problems.append(f"NO EVIDENCE {name}: {evidence} is missing or empty")
        elif evidence.stat().st_mtime < since:
            problems.append(f"OLD EVIDENCE {name}: {evidence} is older than the commit")
        else:
            digest = hashlib.sha256(evidence.read_bytes()).digest()
            if digest in seen:
                problems.append(f"SAME EVIDENCE {name}: identical to the evidence for {seen[digest]}")
            seen.setdefault(digest, name)
    for name in sorted(results.keys() - journeys.keys()):
        problems.append(f"NOT IN MAP {name}: add it to the map, or correct the name")
    return problems


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("results", type=Path)
    parser.add_argument("--map", type=Path, default=Path("testkit/features"))
    args = parser.parse_args()

    try:
        journeys = read_map(args.map)
        commit, results = read_results(args.results)
        head = git("rev-parse", "HEAD")
        if git("rev-parse", "--verify", f"{commit}^{{commit}}") != head:
            raise Unusable(f"the results are for {commit}, but this is {head[:7]}. Test again.")
        if changed := git("status", "--porcelain", "--", ":/", ":(top,exclude).mstack"):
            raise Unusable(f"these files changed or are untracked, so the commit is not what you tested:\n{changed}")
        since = int(git("show", "-s", "--format=%ct", "HEAD"))
        problems = check(journeys, results, args.results.parent, since)
    except Exception as error:  # a crash must never exit 1, because 1 is an answer
        print(f"CANNOT TELL: {error or type(error).__name__}")
        return 2

    for problem in problems:
        print(problem)
    if problems:
        print(f"NOT READY: {len(problems)} problem(s), {len(journeys)} journeys in the map.")
        return 1
    print(f"READY: all {len(journeys)} journeys passed on {head[:7]}, each with its own evidence.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
