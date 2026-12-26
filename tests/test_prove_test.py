import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "skills/mstack/scripts/prove_test.py"
GOOD = "from add import add\nassert add(2, 2) == 4, 'wrong sum'\n"
USELESS = "from add import add\nassert add(0, 0) == 0\n"


class ProveTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.repo = Path(d.name)
        self.git("init", "-qb", "main")
        self.write("add.py", "def add(a, b):\n    return a - b\n")
        self.write(".gitignore", "node_modules/\nsecret.txt\n")
        self.commit()

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                              cwd=self.repo, check=True, capture_output=True, text=True).stdout

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "x")

    def write(self, name, text):
        p = self.repo / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def fix(self):
        self.write("add.py", "def add(a, b):\n    return a + b\n")

    def prove(self, *opts, cmd=None, cwd=None):
        before = self.git("status", "--porcelain")
        r = subprocess.run([sys.executable, SCRIPT, *opts, "--", *(cmd or [sys.executable, "test_add.py"])],
                           cwd=cwd or self.repo, capture_output=True, text=True)
        self.assertEqual(self.git("status", "--porcelain"), before, "working folder changed")
        self.assertEqual(self.git("worktree", "list").count("\n"), 1, "left a worktree behind")
        return r.returncode, r.stdout + r.stderr

    def test_proven_when_uncommitted(self):
        self.fix()
        self.write("test_add.py", GOOD)
        code, out = self.prove()
        self.assertEqual(code, 0, out)
        self.assertIn("wrong sum", out)

    def test_proven_when_committed_on_a_branch(self):
        self.git("checkout", "-qb", "fix")
        self.fix()
        self.write("test_add.py", GOOD)
        self.commit()
        self.assertEqual(self.prove()[0], 0)

    def test_useless_test_is_caught(self):
        self.fix()
        self.write("test_add.py", USELESS)
        self.assertEqual(self.prove()[0], 1)

    def test_broken_fix_is_not_proof(self):
        self.write("add.py", "def add(a, b):\n    return a * b + 1\n")
        self.write("test_add.py", GOOD)
        self.assertEqual(self.prove()[0], 2)

    def test_missing_command_is_not_proof(self):
        self.fix()
        self.write("test_add.py", GOOD)
        self.assertEqual(self.prove(cmd=["no-such-runner"])[0], 2)

    def test_fix_on_main_needs_base(self):
        self.fix()
        self.write("test_add.py", GOOD)
        self.commit()
        self.assertEqual(self.prove()[0], 2)
        self.assertEqual(self.prove("--base", "HEAD~1")[0], 0)

    def test_hang_without_the_fix_counts_as_failure(self):
        self.write("add.py", "while True: pass\n")
        self.commit()
        self.fix()
        self.write("test_add.py", GOOD)
        code, out = self.prove("--timeout", "2")
        self.assertEqual(code, 0, out)
        self.assertIn("hung", out)

    def test_new_and_deleted_source_files(self):
        self.write("old.py", "")
        self.commit()
        (self.repo / "old.py").unlink()
        self.write("sub/new.py", "")
        self.write("test_add.py", "import os\nassert os.path.exists('sub/new.py') and not os.path.exists('old.py')\n")
        self.assertEqual(self.prove()[0], 0)

    def test_source_file_named_like_a_test(self):
        self.write("ab_test.py", "def ab(a, b):\n    return a - b\n")
        self.commit()
        self.write("ab_test.py", "def ab(a, b):\n    return a + b\n")
        self.write("test_add.py", "from ab_test import ab\nassert ab(2, 2) == 4\n")
        self.assertEqual(self.prove()[0], 2)
        self.assertEqual(self.prove("--fix-file", "ab_test.py")[0], 0)

    def test_file_becomes_folder(self):
        self.write("x", "file")
        self.commit()
        (self.repo / "x").unlink()
        self.write("x/y", "")
        self.write("test_add.py", "import os\nassert os.path.isfile('x/y')\n")
        code, out = self.prove()
        self.assertEqual(code, 0, out)

    def test_folder_becomes_file(self):
        self.write("x/y", "")
        self.commit()
        (self.repo / "x/y").unlink()
        (self.repo / "x").rmdir()
        self.write("x", "file")
        self.write("test_add.py", "import os\nassert os.path.isfile('x')\n")
        code, out = self.prove()
        self.assertEqual(code, 0, out)

    def test_dependencies_are_linked_and_survive(self):
        self.write("web/node_modules/dep/x.txt", "keep")
        self.fix()
        self.write("test_add.py", GOOD + "assert open('web/node_modules/dep/x.txt').read() == 'keep'\n")
        self.assertEqual(self.prove()[0], 0)
        self.assertEqual((self.repo / "web/node_modules/dep/x.txt").read_text(), "keep")

    def test_ignored_file_needs_link(self):
        self.write("secret.txt", "s")
        self.fix()
        self.write("test_add.py", "open('secret.txt')\n" + GOOD)
        self.assertEqual(self.prove()[0], 2)
        self.assertEqual(self.prove("--link", "secret.txt")[0], 0)

    def test_runs_from_a_subfolder(self):
        self.write("pkg/keep.txt", "")
        self.commit()
        self.fix()
        self.write("test_add.py", GOOD)
        code, out = self.prove(cmd=[sys.executable, "../test_add.py"], cwd=self.repo / "pkg")
        self.assertEqual(code, 0, out)

    def test_file_with_a_strange_name(self):
        self.fix()
        self.write("test_add.py", GOOD)
        self.write("naïve file\n.txt", "x")
        self.assertEqual(self.prove()[0], 0)


if __name__ == "__main__":
    unittest.main()
