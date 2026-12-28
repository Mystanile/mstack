#!/usr/bin/env python3
"""Check that the quotes in a report are really in the code, and print the code around each one.

A quote is one line:   > src/auth.ts:42 | const TTL = 60_000;
A file with no hits:   clean: src/auth.ts

  check_quotes.py [--repo PATH] [--files LIST] REPORT...

--files is a text file with one path per line. Each of those files needs a quote or a "clean:" line.

Exit 0: every quote is real, and every listed file is covered.
Exit 1: a quote is wrong, a file is not covered, or there is nothing to check.
Exit 2: cannot read the input.
"""
import argparse
import re
import sys
from pathlib import Path

QUOTE = re.compile(r"\s*(?:[-*]\s+)?>\s*`?([^|`]+?):(\d{1,9})(?:-\d+)?`?\s*\|(.*)")
CLEAN = re.compile(r"\s*(?:[-*]\s+)?clean:\s*(.+)", re.I)
NEARBY = 3  # how far off a line number can be
AROUND = 4  # lines of code to show on each side


def squash(text):
    return " ".join(text.split())


def tidy(path):
    path = path.strip().strip("`")
    return path[2:] if path.startswith("./") else path


def load(root, path):
    try:
        full = (root / path).resolve()
        if not full.is_relative_to(root) or not full.is_file():
            return None
    except (OSError, ValueError, RuntimeError):  # not a possible path
        return None
    return full.read_text(errors="replace").splitlines()


def locate(lines, number, quote):
    """The line that the quote is on, and what is wrong with the quote."""
    if lines is None:
        return None, "no such file in the repo"
    if len(quote) < 4:  # ");" is on many lines, so it must be exactly the line it names
        same = 0 < number <= len(lines) and quote and squash(lines[number - 1]) == quote
        return (number, None) if same else (None, "too short to check")
    found = [i for i, line in enumerate(lines, 1) if quote in squash(line)]
    if not found:
        return None, "that text is not in the file"
    best = min(found, key=lambda i: abs(i - number))
    return (best, None) if abs(best - number) <= NEARBY else (None, f"wrong line, it is at {best}")


def check(root, reports, wanted):
    good = bad = 0
    covered, shown = set(), set()
    for text in "\n".join(reports).splitlines():
        if m := CLEAN.match(text):
            covered.add(tidy(m[1]))
        elif m := QUOTE.match(text):
            path, quote = tidy(m[1]), squash(m[3])
            if len(quote) > 2 and quote[0] == quote[-1] == "`":
                quote = quote[1:-1]
            lines = load(root, path)
            at, problem = locate(lines, int(m[2]), quote)
            if problem:
                bad += 1
                print(f"  BAD QUOTE {path}:{m[2]} | {quote}\n    {problem}")
                continue
            good += 1
            covered.add(path)
            print(f"  {path}:{at}")
            for i in range(max(1, at - AROUND), min(len(lines), at + AROUND) + 1):
                if (path, i) not in shown:
                    shown.add((path, i))
                    print(f"  {'>' if i == at else ' '}{i}  {lines[i - 1][:200]}")
        elif re.match(r"\s*(?:[-*]\s+)?>.*\|", text):
            bad += 1
            print(f"  BAD QUOTE {text.strip()}\n    not in the form > path:line | code")
        else:
            print(text)
    missing = [p for p in wanted if p not in covered or load(root, p) is None]
    print(f"\n{good} of {good + bad} quotes are real")
    if wanted:
        print(f"{len(wanted) - len(missing)} of {len(wanted)} files covered")
    for path in missing:
        print(f"  NOT COVERED {path}")
    return 0 if not bad and not missing and (good or wanted) else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("reports", nargs="+", metavar="REPORT")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--files", help="list of files that the reports must cover")
    args = ap.parse_args()
    try:
        root = Path(args.repo).resolve(strict=True)
        wanted = [tidy(p) for p in Path(args.files).read_text().splitlines() if p.strip()] if args.files else []
        return check(root, [Path(p).read_text(errors="replace") for p in args.reports], wanted)
    except Exception as e:  # a crash must never exit 1, because 1 is an answer
        print(f"CANNOT READ: {e or type(e).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
