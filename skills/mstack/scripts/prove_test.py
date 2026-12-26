#!/usr/bin/env python3
"""Prove that a new test catches the bug it was written for.

Runs the test command twice, in two throwaway copies of the repo:
  1. with the fix    -> the test must pass
  2. without the fix -> the test must fail
Your working folder is never edited. Needs Python 3.9+ and git on macOS or Linux.

  prove_test.py [--base REF] [--test-file PATH]... [--fix-file PATH]... [--link PATH]... -- <test command>
  prove_test.py -- npx vitest run src/auth.test.ts

Exit 0: proven.
Exit 1: the test still passes without the fix, so the test or the fix is wrong.
Exit 2: cannot tell (bad setup, or the test fails even with the fix).
"""
import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

DEPS = {"node_modules", ".venv", "venv"}
TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|specs?|e2e|fixtures|testdata|__snapshots__)/"
    r"|(^|/)(test_[^/]+|conftest)\.py$"
    r"|[._-](test|spec)\.[A-Za-z0-9]+$"
    r"|Tests?\.(swift|java|kt|cs)$"
)


class SetupError(Exception):
    pass


def git(*args, cwd):
    r = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=cwd,
                       capture_output=True, text=True, errors="surrogateescape")
    if r.returncode:
        raise SetupError(f"git {args[0]} failed: {r.stderr.strip()}")
    return r.stdout


def paths(*args, cwd):
    return [p for p in git(*args, "-z", cwd=cwd).split("\0") if p]


def find_base(root, wanted):
    if wanted:
        return git("rev-parse", "--verify", f"{wanted}^{{commit}}", cwd=root).strip()
    for ref in ("origin/HEAD", "origin/main", "origin/master", "main", "master"):
        try:
            return git("merge-base", ref, "HEAD", cwd=root).strip()
        except SetupError:
            continue
    raise SetupError("no main branch found. Pass --base <commit before the fix>.")


def dep_root(path):
    """'web/node_modules/x/y.js' -> 'web/node_modules', or None."""
    parts = path.rstrip("/").split("/")
    for i, part in enumerate(parts):
        if part in DEPS:
            return "/".join(parts[: i + 1])
    return None


def make_copy(root, base, dest, changed, links):
    git("worktree", "add", "--detach", "-q", str(dest), base, cwd=root)
    # Delete everything first: a file can turn into a folder, and the reverse.
    for rel in changed:
        dst = dest / rel
        if dst.is_symlink() or dst.is_file():
            dst.unlink()
            for parent in dst.parents:
                if parent == dest or any(parent.iterdir()):
                    break
                parent.rmdir()
    for rel in changed:
        src, dst = root / rel, dest / rel
        if src.is_symlink() or src.is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst, follow_symlinks=False)
    for rel in links:
        dst = dest / rel
        if not dst.exists() and not dst.is_symlink():
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.symlink_to(root / rel)


def run(command, cwd, timeout):
    """Return the exit code, or None on timeout. Prints the end of the output."""
    if not cwd.is_dir():
        raise SetupError(f"{cwd.name}/ does not exist in the copy. Run from the repo root.")
    with tempfile.TemporaryFile() as log:
        try:
            p = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=log,
                                 stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as e:
            raise SetupError(f"cannot run the test command: {e}")
        try:
            code = p.wait(timeout)
        except subprocess.TimeoutExpired:
            code = None
        finally:
            try:  # also stops servers and watchers that the test left behind
                os.killpg(p.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            p.wait()
        log.seek(0)
        for line in log.read().decode(errors="replace").splitlines()[-20:]:
            print("   |", line)
    return code


def prove(args, command):
    here = Path.cwd().resolve()
    root = Path(git("rev-parse", "--show-toplevel", cwd=here).strip()).resolve()
    base = find_base(root, args.base)

    untracked = paths("ls-files", "--others", "--exclude-standard", cwd=root)
    ignored = paths("ls-files", "--others", "--ignored", "--exclude-standard", "--directory", cwd=root)
    changed = set(paths("diff", "--name-only", "--no-renames", base, cwd=root))
    changed |= {p for p in untracked if not dep_root(p)}
    links = {d for d in map(dep_root, untracked + ignored) if d} | set(args.link)
    for rel in [*args.link, *args.test_file, *args.fix_file]:
        if not (root / rel).exists():
            raise SetupError(f"{rel} does not exist (paths start at the repo root)")

    tests = {p for p in changed if TEST_PATH.search(p)} - set(args.fix_file) | (changed & set(args.test_file))
    fix = changed - tests
    print(f"base:  {base[:10]}")
    print("tests:", ", ".join(sorted(tests)) or "none")
    print("fix:  ", ", ".join(sorted(fix)) or "none")
    if not tests:
        raise SetupError("no changed test files. Name them with --test-file.")
    if not fix:
        raise SetupError("no fix to remove. If it is already committed on main, pass --base <commit before it>. "
                         "If a fixed file is listed as a test above, pass --fix-file.")

    tmp = Path(tempfile.mkdtemp(prefix="mstack-")).resolve()
    copies = [(tmp / "with-fix", changed), (tmp / "without-fix", tests)]
    codes = []
    try:
        for dest, files in copies:
            make_copy(root, base, dest, files, links)
            print(f"\n{dest.name}: {' '.join(command)}")
            codes.append(run(command, dest / here.relative_to(root), args.timeout))
            if dest.name == "with-fix" and codes[0] != 0:
                raise SetupError("the test does not pass WITH the fix in a clean copy. Either the fix is "
                                 "wrong, or the test needs an ignored file (add it with --link).")
    finally:
        for dest, _ in copies:
            if dest.exists():
                try:
                    git("worktree", "remove", "--force", str(dest), cwd=root)
                except SetupError as e:
                    print(f"cleanup: {e}", file=sys.stderr)
        shutil.rmtree(tmp, ignore_errors=True)

    if codes[1] == 0:
        print("\nNOT PROVEN: the test still passes without the fix. The test is wrong, and maybe the fix too.\n"
              "Also rule out that the test loads code from the original folder (an absolute path, or an\n"
              "editable install).")
        return 1
    how = f"hung for {args.timeout:g} s" if codes[1] is None else f"exit {codes[1]}"
    print(f"\nPROVEN: passes with the fix, fails without it ({how}).\n"
          "Read the failure above. It must show the bug, not a missing import or a setup error.")
    return 0


def main():
    argv = sys.argv[1:]
    split = argv.index("--") if "--" in argv else len(argv)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", help="commit before the fix (default: where this branch left main)")
    ap.add_argument("--test-file", action="append", default=[], help="extra path to treat as a test")
    ap.add_argument("--fix-file", action="append", default=[], help="path that looks like a test but is not")
    ap.add_argument("--link", action="append", default=[], help="ignored file or folder the test needs")
    ap.add_argument("--timeout", type=float, default=600, help="seconds per run (default 600)")
    args = ap.parse_args(argv[:split])
    command = argv[split + 1:]
    if not command:
        ap.error("put the test command after --")
    try:
        return prove(args, command)
    except (SetupError, OSError) as e:  # a crash must never exit 1, because 1 is an answer
        print(f"\nCANNOT TELL: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
