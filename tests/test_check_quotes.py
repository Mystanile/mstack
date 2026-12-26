import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "skills/mstack/scripts/check_quotes.py"


class CheckQuotes(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        (self.repo / "a.py").write_text("import os\n\nLIMIT = 5\n\n\n\n\n\n\n)\n")
        (self.repo / "b.py").write_text("x = 1\n")
        (self.tmp / "private.txt").write_text("private words\n")

    def check(self, report, files=None):
        (self.tmp / "r.md").write_text(report)
        opts = []
        if files is not None:
            (self.tmp / "list.txt").write_text("\n".join(files))
            opts = ["--files", self.tmp / "list.txt"]
        r = subprocess.run([sys.executable, SCRIPT, "--repo", self.repo, *opts, self.tmp / "r.md"],
                           capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def test_real_quote(self):
        code, out = self.check("The limit is 5.\n> a.py:4 | LIMIT  = 5\n")
        self.assertEqual(code, 0, out)
        self.assertIn("The limit is 5.", out)
        self.assertIn(">3  LIMIT = 5", out)

    def test_bad_quotes(self):
        for quote in ("a.py:3 | LIMIT = 6", "a.py:10 | LIMIT = 5", "none.py:1 | import os", "a.py:3 | )",
                      "a.py:3 | ", "a.py:0 | )", "a.py | LIMIT = 5",
                      "a\0.py:1 | import os", "a" * 5000 + ":1 | import os", "a.py:" + "9" * 5000 + " | import os"):
            code, out = self.check(f"> {quote}\n> a.py:1 | import os\n")
            self.assertEqual(code, 1, quote)
            self.assertIn("BAD QUOTE", out)
            self.assertIn("1 of 2 quotes are real", out)
            self.assertNotIn("Traceback", out)

    def test_exact_output(self):
        (self.repo / "n.py").write_text("".join(f"line{i:02}\n" for i in range(1, 13)) + "same\nx\nx\nx\nsame\n)\n")
        report = "> ` n.py:9` | `line06`\n> n.py:2 | line02\n> n.py:18 | )\n> n.py:16 | same\n> n.py:8 | line12\n> n.py:1 | abc\n"
        code, out = self.check(report, ["n.py"])
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), [
            "  n.py:6", "   2  line02", "   3  line03", "   4  line04", "   5  line05", "  >6  line06", "   7  line07",
            "   8  line08", "   9  line09", "   10  line10", "  n.py:2", "   1  line01", "  n.py:18", "   14  x", "   15  x",
            "   16  x", "   17  same", "  >18  )", "  n.py:17", "   13  same",
            "  BAD QUOTE n.py:8 | line12", "    wrong line, it is at 12", "  BAD QUOTE n.py:1 | abc", "    too short to check",
            "", "4 of 6 quotes are real", "1 of 1 files covered"])

    def test_files_outside_the_repo_stay_private(self):
        (self.repo / "link.txt").symlink_to(self.tmp / "private.txt")
        for path in ("../private.txt", "link.txt", self.tmp / "private.txt"):
            code, out = self.check(f"> {path}:1 | private\n")
            self.assertEqual(code, 1)
            self.assertNotIn("private words", out)

    def test_coverage(self):
        report = "> `a.py:3` | `LIMIT = 5`\n- clean: ./b.py\n"
        self.assertEqual(self.check(report, ["a.py", "b.py"])[0], 0)
        code, out = self.check(report, ["a.py", "b.py", "c.py"])
        self.assertEqual(code, 1)
        self.assertIn("NOT COVERED c.py", out)
        self.assertEqual(self.check(report + "clean: c.py\n", ["a.py", "b.py", "c.py"])[0], 1, "there is no c.py")

    def test_nothing_to_check(self):
        self.assertEqual(self.check("Looks fine to me.\n")[0], 1)
        self.assertEqual(subprocess.run([sys.executable, SCRIPT, self.tmp / "none"], capture_output=True).returncode, 2)


if __name__ == "__main__":
    unittest.main()
