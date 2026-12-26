import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills/mstack/scripts"
sys.path.insert(0, str(SCRIPTS))
import find_gaps  # noqa: E402
CODE = '''"""Prices and more."""


def price(qty):
    """Ten or more is cheaper, 5 or not."""
    if qty >= 10:
        return qty * 2
    elif qty < 0:
        raise ValueError("less than 0 and wrong")
    return qty * 3
'''
STRONG = '''from price import price
assert [price(0), price(9), price(10), price(11)] == [0, 27, 20, 22]
try:
    price(-1)
except ValueError:
    pass
else:
    raise SystemExit(1)
'''


class FindGaps(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.repo = Path(d.name)
        self.git("init", "-qb", "main")

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                              cwd=self.repo, check=True, capture_output=True, text=True).stdout

    def write(self, **files):
        for name, text in files.items():
            (self.repo / name.replace("__", ".")).write_text(text)

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "x")

    def gaps(self, *opts, cmd=(sys.executable, "test_price.py"), cwd=None):
        before = {p: p.read_bytes() for p in self.repo.iterdir() if p.is_file()}
        r = subprocess.run([sys.executable, SCRIPTS / "find_gaps.py", *opts, "--", *cmd],
                           cwd=cwd or self.repo, capture_output=True, text=True)
        self.assertEqual({p: p.read_bytes() for p in self.repo.iterdir() if p.is_file()}, before, "files changed")
        return r.returncode, r.stdout + r.stderr

    def test_strong_tests_have_no_gaps(self):
        self.write(price__py=CODE, test_price__py=STRONG)
        self.commit()
        code, out = self.gaps("price.py")
        self.assertEqual(code, 0, out)

    def test_missing_edge_is_a_gap(self):
        self.write(price__py=CODE, test_price__py="from price import price\nassert (price(1), price(20)) == (3, 40)\n")
        self.commit()
        code, out = self.gaps("price.py")
        self.assertEqual(code, 1, out)
        self.assertIn("GAP price.py:6  can become: if qty > 10:", out)
        self.assertIn("can be taken out: elif qty < 0:", out)
        self.assertNotIn("raise ValueError", out)  # inside a gap that is already listed
        self.assertNotIn("Prices", out)
        self.assertNotIn("cheaper", out)

    def test_only_changed_lines_by_default(self):
        self.write(price__py=CODE, test_price__py="from price import price\nassert price(1) == 3\n")
        self.commit()
        self.git("checkout", "-qb", "b")
        self.write(price__py=CODE + "\n\ndef tax(x):\n    return x + 1\n")
        code, out = self.gaps()
        self.assertEqual(code, 1, out)
        self.assertIn("price.py:13-14  can be taken out: def tax(x):", out)
        self.assertNotIn("price.py:6", out)

    def test_other_languages(self):
        self.write(a__ino="int f(int x)\n{\n  // more than 5\n  if (x > 5)\n  {\n    x = x + 1;\n  }\n  return x;\n}\n")
        self.commit()
        code, out = self.gaps("a.ino", cmd=("grep", "-q", "return x;", "a.ino"))
        self.assertEqual(code, 1, out)
        self.assertIn("GAP a.ino:4-7  can be taken out: if (x > 5)", out)
        self.assertNotIn("more than", out)

    def test_text_is_not_code(self):
        self.write(a__py='x = 5  #note 7 items\ny = f"""\n 1 < 2 {x} true\n"""\n',
                   b__js="const x = `\nhi 7\n`;\n/* a\n1 < 2\n*/\nlet y = 'it is 5'; //7 of\n",
                   c__cpp='#include <a.h>\nconst char* s = "a // 5"; int z = 3;\r\n')
        self.commit()
        for name, code_gaps in (("a.py", ["1  can become: x = 6  #note 7 items"]), ("b.js", []),
                                ("c.cpp", ['2  can become: const char* s = "a // 5"; int z = 4;'])):
            code, out = self.gaps(name, cmd=("true",))
            found = [line.split(":", 1)[1] for line in out.splitlines() if "can become" in line]
            self.assertEqual(found, [], out)  # the whole statement is a gap already
            keep = ("grep", "-q", {"a.py": "^x = ", "b.js": "^const x", "c.cpp": "^const char"}[name], name)
            out = self.gaps(name, cmd=keep)[1]
            self.assertEqual([line.split(":", 1)[1] for line in out.splitlines() if "can become" in line], code_gaps, out)
            self.assertNotIn("out: hi", out)

    def test_quotes_in_other_languages(self):
        for name, line, wanted in (
            ("a.js", "f(`v < 1 ${x > y} ${y ? `n < 3` : {a: 5}} $9`);", ["x >= y", "a: 6"]),
            ("a.rb", 'f("v < 1 #{x > y}") # is 5', ["x >= y"]),
            ("a.cpp", 'f(R"t(" if (x > 1) {} // )t", 7);', [", 8)"]),
            ("a.rs", 'f(r#"" if x > 1 // "#, 7);', [", 8)"]),
            ("a.kt", 'f("""a "b < 1" 3""", 7)', [", 8)"]),
        ):
            hidden = find_gaps.hide_text(name, line)[0]
            self.assertEqual(len(hidden), len(line), name)
            found = list(find_gaps.flips(line, hidden))
            self.assertEqual(len(found), len(wanted), (name, found))
            for part, flipped in zip(wanted, found):
                self.assertIn(part, flipped)

    def test_only_statement_in_the_file(self):
        self.write(a__rs="const A: i32 = B;\n")
        self.commit()
        self.assertEqual(self.gaps("a.rs", cmd=("grep", "-q", "A", "a.rs"))[0], 0)
        self.assertEqual(self.gaps("a.rs", cmd=("true",))[0], 1)

    def test_git_settings_of_a_hook_do_not_reach_the_copy(self):
        self.write(price__py=CODE, test_price__py=STRONG)
        self.commit()
        head = (self.repo / ".git/HEAD").read_text()
        with unittest.mock.patch.dict(os.environ, GIT_DIR=str(self.repo / ".git"), GIT_WORK_TREE=str(self.repo)):
            code, out = self.gaps("price.py")
        self.assertEqual((self.repo / ".git/HEAD").read_text(), head)
        self.assertEqual(code, 0, out)

    def test_failing_or_missing_setup_is_not_an_answer(self):
        self.write(price__py=CODE, test_price__py="raise SystemExit(1)\n")
        self.commit()
        self.assertEqual(self.gaps("price.py")[0], 2)
        self.assertEqual(self.gaps("nope.py")[0], 2)
        self.assertEqual(self.gaps("--timeout", "nan", "price.py")[0], 2)
        self.assertEqual(self.gaps()[0], 2)
        self.write(price__py="def (\n", test_price__py="")
        self.assertEqual(self.gaps("price.py")[0], 2)

    def test_file_is_named_from_the_current_folder(self):
        sub = self.repo / "sub"
        sub.mkdir()
        (sub / "price.py").write_text(CODE)
        (sub / "test_price.py").write_text(STRONG)
        self.commit()
        self.assertEqual(self.gaps("price.py", cwd=sub)[0], 0)

    def test_hang_counts_as_noticed(self):
        self.write(price__py="def f():\n    n = 0\n    while n < 1:\n        n = n + 1\n    return n\n",
                   test_price__py="from price import f\nassert f() == 1\n")
        self.commit()
        code, out = self.gaps("price.py")
        self.assertEqual(code, 1, out)
        self.assertEqual(out.count("GAP"), 1, out)  # n = 1 gives the same answer. The endless loops are noticed.


if __name__ == "__main__":
    unittest.main()
