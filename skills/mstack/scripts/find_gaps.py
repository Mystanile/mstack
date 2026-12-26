#!/usr/bin/env python3
"""Find code that the tests do not check.

Breaks the code one small piece at a time (takes out a statement, flips a comparison, changes a
number) and runs the tests. If they still pass, nothing checks that piece. All of this happens in a
throwaway copy of the repo, so your files are not edited. Needs Python 3.9+ and git on macOS or Linux.

WARNING: the broken code really runs. Do not use this on code that deletes files, spends money, or
reaches a live service, unless the tests replace those parts with fakes. Installed packages
(node_modules, virtual environments) are linked, not copied. A test that writes there, or through a link
that leaves the repo, changes the originals, as in a normal test run.

  find_gaps.py [--base REF] [--copy PATH]... [FILE]... -- <test command>
  find_gaps.py src/price.py -- python3 -m unittest tests.test_price
  find_gaps.py -- npm test          checks only the lines that this branch changed

Each break is one run of the test command, so use the fastest command that covers the files.
Except in Python, a break that does not compile counts as noticed, and text with unusual quotes
(such as %q in Ruby, or an apostrophe in JSX) can be taken for code.

Exit 0: the tests noticed every break.
Exit 1: gaps found. Some are harmless, because the break cannot change any result.
Exit 2: cannot tell (bad setup, or the tests fail before anything is broken).
"""
import argparse
import ast
import io
import os
import re
import signal
import sys
import tempfile
import time
import tokenize
from pathlib import Path

from prove_test import (TEST_PATH, SetupError, find_base, forget_git_env, git, make_copy, paths, remove,
                        run, survey, user_path)

CODE = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".c", ".h", ".cc", ".cpp", ".hpp", ".ino", ".cs",
        ".java", ".kt", ".swift", ".go", ".rs", ".rb", ".php", ".dart", ".lua", ".vue", ".svelte"}
CONTINUES = re.compile(r"\s*([)}\]{]|</|(end|else|elif|except|finally|catch|rescue|ensure)\b)")
INSIDE = r"[$#]\{(?:[^{}]|\{[^{}]*\})*\}"  # code inside a text, as in `${price * 2}`
STRING = (r'''\bR"(?P<cpp>[^()\s\\]*)\(.*?\)(?P=cpp)"|\br(?P<rust>\#+)".*?"(?P=rust)|""".*?"""'''
          r"""|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|\$\{(?:[^{}]|\{[^{}]*\})*\}|\$(?!\{)|[^`\\$])*`""")
COMMENT = r"/\*.*?(?:\*/|\Z)|<!--.*?-->"
LINE_COMMENT = {".rb": r"#[^\n]*", ".lua": r"--[^\n]*", ".php": r"(?://|#)[^\n]*"}
FLIPS = {"===": "!==", "!==": "===", "==": "!=", "!=": "==", "<": "<=", "<=": "<", ">": ">=", ">=": ">",
         "&&": "||", "||": "&&", "and": "or", "or": "and", "+": "-", "-": "+",
         "true": "false", "false": "true", "True": "False", "False": "True"}
FLIP = re.compile(r"(?<=\s)(?:[!=]==?|[<>]=?|&&|\|\||and|or|[+-])(?=\s)"
                  r"|\b(?:true|false|True|False)\b|(?<![\w.$#])\d+(?![\w.])")


def indent(line):
    return len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip())


def hide_text(name, source):
    """The lines of the source, with every character in a string or a comment turned into \\0."""
    if not name.endswith(".py"):
        comment = COMMENT + "|" + LINE_COMMENT.get(Path(name).suffix, r"//[^\n]*")

        def hide(m):
            parts = re.split(f"({INSIDE})", m[0]) if m["string"] else [m[0]]
            parts[::2] = [re.sub(r"[^\n]", "\0", text) for text in parts[::2]]
            parts[1::2] = ["\0\0" + "\n".join(hide_text(name, code[2:-1])) + "\0" for code in parts[1::2]]
            return "".join(parts)
        return re.sub(f"(?P<string>{STRING})|{comment}", hide, source, flags=re.S).split("\n")
    lines = source.split("\n")
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT or "STRING" in tokenize.tok_name[token.type]:
            (first, left), (last, right) = token.start, token.end
            for i in range(first, last + 1):
                line = lines[i - 1]
                start, end = left if i == first else 0, right if i == last else len(line)
                lines[i - 1] = line[:start] + "\0" * (end - start) + line[end:]
    return lines


def python_statements(source):
    """Line ranges (first, end) of the statements, without docstrings."""
    return {(node.lineno - 1, node.end_lineno) for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.stmt) and not isinstance(node, ast.Pass)
            and not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))}


def other_statements(lines):
    """The same for other languages, from indentation: a line, and everything under it."""
    spans = set()
    for first, line in enumerate(lines):
        if not line.strip() or line.lstrip().startswith("\0") or CONTINUES.match(line):
            continue
        last = first + 1
        while last < len(lines) and (not lines[last].strip() or lines[last].lstrip().startswith("\0")
                                     or indent(lines[last]) > indent(line)
                                     or indent(lines[last]) == indent(line) and CONTINUES.match(lines[last])):
            last += 1
        while not lines[last - 1].strip(" \t\r\0"):
            last -= 1
        spans.add((first, last))
    return spans


def flips(line, code):
    """Every version of the line with one thing changed. `code` is the line without its text."""
    for m in FLIP.finditer(code):
        new = FLIPS.get(m[0]) or str(int(m[0]) + 1)
        yield line[:m.start()] + new + line[m.end():]


def breaks(name, source, wanted):
    """Yield (first line, last line, what changed, broken source, a flag to set if nobody notices)."""
    lines = source.split("\n")
    code = hide_text(name, source)
    python = name.endswith(".py")
    spans = python_statements(source) if python else other_statements(code)
    gone = set()  # lines in a piece that can go unnoticed: no point in breaking them further

    def build(first, last, new):
        broken = "\n".join(lines[:first] + new + lines[last:])
        if python:
            try:
                compile(broken, name, "exec", dont_inherit=True)
            except (SyntaxError, ValueError):
                return None
        return broken

    for first, last in sorted(spans, key=lambda s: (s[0], -s[1])):
        if not wanted.issuperset(range(first, last)) or first in gone:
            continue
        space = lines[first][:len(lines[first]) - len(lines[first].lstrip())]
        broken = build(first, last, [space + "pass"] if python else [])
        if broken is not None:  # it can be empty
            yield first, last, "can be taken out: " + lines[first].strip(), broken, gone
    for i in sorted(wanted):
        for new in flips(lines[i], code[i]):
            if i not in gone and (broken := build(i, i + 1, [new])):
                yield i, i + 1, "can become: " + new.strip(), broken, set()


def changed_lines(root, base, rel):
    if not git("ls-tree", base, "--", rel, cwd=root):
        return None  # a new file, so all of it
    out = git("diff", "-U0", "--no-renames", "--no-ext-diff", "--no-color", base, "--", rel, cwd=root)
    return {n for start, count in re.findall(r"^@@ .*? \+(\d+)(?:,(\d+))? @@", out, re.M)
            for n in range(int(start) - 1, int(start) - 1 + int(count or 1))}


def find(args, command):
    forget_git_env()
    here = Path.cwd().resolve()
    root = Path(git("rev-parse", "--show-toplevel", cwd=here).strip()).resolve()
    base = find_base(root, args.base) if args.base or not args.files else git("rev-parse", "HEAD", cwd=root).strip()
    copies = [user_path(root, p) for p in args.copy]
    changed, links = survey(root, base, copies)
    if args.files:
        targets = {user_path(root, os.path.relpath(here / f, root)): None for f in args.files}
    else:
        targets = {p: changed_lines(root, base, p) for p in sorted(changed)
                   if Path(p).suffix in CODE and not TEST_PATH.search(p) and (root / p).is_file()}
    if not targets:
        raise SetupError("no code changed since the base commit. Name the files to check.")
    ignored = set(targets) - changed - set(paths("ls-files", cwd=root))
    if ignored:
        raise SetupError(f"git does not track {', '.join(sorted(ignored))}")

    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"  # Python would reuse the compiled file of an earlier break
    tmp = Path(tempfile.mkdtemp(prefix="mstack-")).resolve()
    tried = gaps = 0
    try:
        copy = tmp / "copy"
        make_copy(root, base, copy, changed, links, copies)
        cwd = copy / here.relative_to(root)
        started = time.monotonic()
        if run(command, cwd, args.timeout) != 0:
            raise SetupError("the tests fail before anything is broken. Fix them first, or add a missing "
                             "ignored file or submodule with --copy.")
        limit = max(5, 4 * (time.monotonic() - started))
        print()
        for rel, wanted in targets.items():
            path = copy / rel
            if not path.resolve().is_relative_to(copy):
                raise SetupError(f"{rel} is a link to a file outside the repo")
            original = path.read_bytes()
            try:
                source = original.decode()  # not read_text, which would change CRLF line ends
                every = set(range(source.count("\n") + 1))
                for first, last, what, broken, gone in breaks(rel, source, every if wanted is None else wanted & every):
                    tried += 1
                    path.write_bytes(broken.encode())
                    if run(command, cwd, limit, show=False) == 0:
                        gaps += 1
                        gone.update(range(first, last))
                        print(f"GAP {rel}:{first + 1}{f'-{last}' if last > first + 1 else ''}  {what[:160]}", flush=True)
            except (ValueError, SyntaxError, tokenize.TokenError) as e:
                raise SetupError(f"cannot read {rel}: {e}")
            path.write_bytes(original)
        if tried and run(command, cwd, limit, show=False) != 0:
            raise SetupError("the tests now fail on the unbroken code, so they are unreliable, and so is the list above")
    finally:
        remove(tmp)
    if not tried:
        raise SetupError("found nothing to break in these files")
    print(f"{gaps} of {tried} breaks went unnoticed." if gaps else f"The tests noticed all {tried} breaks.")
    return 1 if gaps else 0


def main():
    argv = sys.argv[1:]
    split = argv.index("--") if "--" in argv else len(argv)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*", metavar="FILE", help="files to check (default: the lines this branch changed)")
    ap.add_argument("--base", help="commit to compare with (default: where this branch left main)")
    ap.add_argument("--copy", action="append", default=[], help="ignored file or folder that the tests need")
    ap.add_argument("--timeout", type=float, default=600, help="seconds for the first run (default 600)")
    args = ap.parse_args(argv[:split])
    command = argv[split + 1:]
    if not command:
        ap.error("put the test command after --")
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # clean up as for Ctrl-C
    try:
        return find(args, command)
    except KeyboardInterrupt:
        print("\nCANNOT TELL: stopped", file=sys.stderr)
    except Exception as e:  # a crash must never exit 1, because 1 is an answer
        print(f"\nCANNOT TELL: {e or type(e).__name__}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
