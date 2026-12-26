#!/usr/bin/env python3
"""Prove that a new test catches the bug it was written for.

Runs the test command twice, in two throwaway copies of the repo:
  1. with the fix    -> the test must pass
  2. without the fix -> the test must fail
The script never edits your working folder. Installed packages (node_modules, virtual
environments) are linked, not copied, so a test that writes there changes the originals. Needs Python 3.9+ and git on macOS or Linux.

  prove_test.py [--base REF] [--test-file PATH]... [--fix-file PATH]... [--copy PATH]... -- <test command>
  prove_test.py -- npx vitest run src/auth.test.ts

Exit 0: proven.
Exit 1: the test still passes without the fix, so the test or the fix is wrong.
Exit 2: cannot tell (bad setup, or the test fails even with the fix).
"""
import argparse
import functools
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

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


def forget_git_env():
    """Git hooks set variables such as GIT_DIR, which would point the copies at the user's own repo."""
    for name in git("rev-parse", "--local-env-vars", cwd=None).split():
        os.environ.pop(name, None)


def paths(*args, cwd):
    return [p for p in git(*args, "-z", cwd=cwd).split("\0") if p]


def find_base(root, wanted):
    if wanted:
        return git("rev-parse", "--verify", f"{wanted}^{{commit}}", cwd=root).strip()
    found = []
    for ref in ("main", "master", "origin/HEAD", "origin/main", "origin/master"):
        try:
            base = git("merge-base", ref, "HEAD", cwd=root).strip()
            found.append((int(git("rev-list", "--count", f"{base}..HEAD", cwd=root)), base))
        except SetupError:
            continue
    if not found:
        raise SetupError("no main branch found. Pass --base <commit before the fix>.")
    return min(found)[1]  # the closest one, so unpushed commits on main do not count as the fix


def dep_root(root, path):
    """'web/node_modules/x/y.js' -> 'web/node_modules', or None."""
    parts = path.rstrip("/").split("/")
    for i, part in enumerate(parts):
        rel = "/".join(parts[: i + 1])
        if part == "node_modules" or (root / rel / "pyvenv.cfg").is_file():
            return rel
    return None


def user_path(root, text, changed=()):
    """Turn a path option into the form git prints, relative to the repo root."""
    full = Path(os.path.normpath(root / text))
    rel = os.path.relpath(full.parent.resolve() / full.name, root)
    if rel == "." or rel.startswith("..") or not (exists(root, rel) or any(under(p, [rel]) for p in changed)):
        raise SetupError(f"{text} is not a file or folder in this repo (paths start at the repo root, and case matters)")
    return rel


def under(path, options):
    return any(path == o or path.startswith(o + "/") for o in options)


@functools.lru_cache(maxsize=None)
def names(folder):
    return frozenset(os.listdir(folder)) if folder.is_dir() else frozenset()


def exists(root, rel):
    """Exact-case check, because macOS says Foo.py exists when only foo.py does."""
    path = root
    for part in rel.split("/"):
        if part not in names(path):
            return False
        path = path / part
    return True


def check_inside(dst, dest):
    """Refuse to follow a symlink out of the copy and into real files."""
    if not dst.parent.resolve().is_relative_to(dest):
        raise SetupError(f"{dst.relative_to(dest)} goes through a symlink that leaves the repo")


def make_copy(root, base, dest, changed, links, copies):
    # A clone, not a worktree: it needs no write access to the user's .git folder.
    git("clone", "-q", "--shared", "--no-checkout", str(root), str(dest), cwd=root)
    git("checkout", "-q", "--detach", base, cwd=dest)
    git("remote", "remove", "origin", cwd=dest)  # it is the user's repo, and a test can push
    # Delete everything first: a file can turn into a folder, and the reverse.
    # Sorted, so that a symlink goes before the paths under it.
    for rel in sorted(changed):
        dst = dest / rel
        check_inside(dst, dest)
        if dst.is_symlink() or dst.is_file():
            dst.unlink()
            for parent in dst.parents:
                if parent == dest or any(parent.iterdir()):
                    break
                parent.rmdir()
    for rel in sorted(changed):
        src = root / rel
        if exists(root, rel) and (src.is_symlink() or src.is_file()):  # not a submodule or a nested repo
            place(src, dest / rel, dest)
    for rel in sorted(copies):
        place(root / rel, dest / rel, dest)
    for rel in sorted(links):
        dst = dest / rel
        check_inside(dst, dest)
        if not os.path.lexists(dst):
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.symlink_to(root / rel)


def place(src, dst, dest):
    check_inside(dst, dest)
    dst.parent.mkdir(parents=True, exist_ok=True)
    # Clear the way first, because copying onto a symlink writes to the file it points to.
    if dst.is_dir() and not dst.is_symlink():
        shutil.rmtree(dst)
    else:
        dst.unlink(missing_ok=True)
    if src.is_dir() and not src.is_symlink():
        shutil.copytree(src, dst, symlinks=True)
    else:
        shutil.copy2(src, dst, follow_symlinks=False)


def run(command, cwd, timeout, show=True):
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
        for line in log.read().decode(errors="replace").splitlines()[-20:] if show else []:
            print("   |", line)
    return code


def survey(root, base, copies):
    """The files that differ from the base commit, and the installed packages to link."""
    untracked = paths("ls-files", "--others", "--exclude-standard", cwd=root)
    ignored = paths("ls-files", "--others", "--ignored", "--exclude-standard", "--directory", cwd=root)
    changed = set(paths("diff", "--name-only", "--no-renames", base, cwd=root))
    changed |= {p for p in untracked if not dep_root(root, p)}
    links = {d for p in untracked + ignored if (d := dep_root(root, p)) and not under(d, copies)}
    return changed, links


def remove(tmp):
    for folder, subfolders, _ in os.walk(tmp):  # a test can make its folders read-only
        for name in subfolders:
            path = os.path.join(folder, name)
            if not os.path.islink(path):  # a link leads to the user's own files
                os.chmod(path, 0o700)
    shutil.rmtree(tmp, ignore_errors=True)


def prove(args, command):
    forget_git_env()
    here = Path.cwd().resolve()
    root = Path(git("rev-parse", "--show-toplevel", cwd=here).strip()).resolve()
    base = find_base(root, args.base)

    copies = [user_path(root, p) for p in args.copy]
    changed, links = survey(root, base, copies)
    test_files = [user_path(root, p, changed) for p in args.test_file]
    fix_files = [user_path(root, p, changed) for p in args.fix_file]

    tests = {p for p in changed if (under(p, test_files) or TEST_PATH.search(p)) and not under(p, fix_files)}
    fix = changed - tests
    print(f"base:  {base[:10]}")
    print("tests:", ", ".join(sorted(tests)) or "none")
    print("fix:  ", ", ".join(sorted(fix)) or "none")
    if not tests:
        raise SetupError("no changed test files. Name them with --test-file.")
    if not fix:
        raise SetupError("no fix to remove. If it is already committed on main, pass --base <commit before it>. "
                         "If a fixed file is listed as a test above, pass --fix-file.")

    if any(under(p, copies) for p in fix):
        raise SetupError("--copy covers a file that is part of the fix, so the fix would come back.")

    tmp = Path(tempfile.mkdtemp(prefix="mstack-")).resolve()
    trees = [(tmp / "with-fix", changed), (tmp / "without-fix", tests)]
    codes = []
    try:
        for dest, files in trees:
            make_copy(root, base, dest, files, links, copies)
            print(f"\n{dest.name}: {' '.join(command)}")
            codes.append(run(command, dest / here.relative_to(root), args.timeout))
            if dest.name == "with-fix" and codes[0] != 0:
                raise SetupError("the test does not pass WITH the fix in a clean copy. Either the fix is "
                                 "wrong, or the test needs an ignored file or a submodule (add it with --copy).")
    finally:
        remove(tmp)

    if codes[1] == 0:
        print("\nNOT PROVEN: the test still passes without the fix. The test is wrong, and maybe the fix too.\n"
              "Rule out two other causes: a fixed file is listed as a test above (pass --fix-file), or the\n"
              "test loads code from the original folder (an absolute path, or an editable install).")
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
    ap.add_argument("--copy", action="append", default=[], help="ignored file or folder that the test needs")
    ap.add_argument("--timeout", type=float, default=600, help="seconds per run (default 600)")
    args = ap.parse_args(argv[:split])
    command = argv[split + 1:]
    if not command:
        ap.error("put the test command after --")
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # clean up as for Ctrl-C
    try:
        return prove(args, command)
    except KeyboardInterrupt:
        print("\nCANNOT TELL: stopped", file=sys.stderr)
        return 2
    except Exception as e:  # a crash must never exit 1, because 1 is an answer
        print(f"\nCANNOT TELL: {e or type(e).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
