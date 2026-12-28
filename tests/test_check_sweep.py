import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "skills/mstack/scripts/check_sweep.py"
MAP = "# Cart\n\n- `cart-add`: Add an item. Proof: it is listed.\n- `cart-remove`: Remove it.\n"


class CheckSweep(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.git("init", "-q")
        self.write(".gitignore", ".mstack/\n")
        self.write("testkit/features/README.md", "- `not-a-journey`: the index is skipped\n")
        self.write("testkit/features/cart.md", MAP)
        self.commit()
        self.write(".mstack/sweep/add.txt", "added")
        self.write(".mstack/sweep/remove.txt", "removed")

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            cwd=self.repo, env=env, check=True, capture_output=True, text=True,
        ).stdout.strip()

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "x")

    def run_check(self, *lines, commit=None):
        head = commit or self.git("rev-parse", "--short", "HEAD")
        return self.run_raw("\n".join([f"commit {head}", *lines]) + "\n")

    def run_raw(self, text):
        self.write(".mstack/sweep/results.md", text)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        done = subprocess.run(
            [sys.executable, str(SCRIPT), ".mstack/sweep/results.md"],
            cwd=self.repo, env=env, capture_output=True, text=True,
        )
        return done.returncode, done.stdout + done.stderr

    def test_ready(self):
        code, out = self.run_check("PASS cart-add | add.txt", "PASS cart-remove | remove.txt")
        self.assertEqual(code, 0, out)
        self.assertIn("all 2 journeys", out)

    def test_names_with_spaces_and_no_gitignore(self):
        self.git("rm", "-q", ".gitignore")
        self.write("testkit/features/cart.md", "- `add an item`: Add it.\n")
        self.git("add", "testkit")
        self.git("commit", "-qm", "x")
        self.write(".mstack/sweep/add.txt", "added again")
        code, out = self.run_check("PASS add an item | add.txt")
        self.assertEqual(code, 0, out)

    def test_a_crash_is_not_an_answer(self):
        self.write(".mstack/sweep/add.txt", "added").chmod(0)
        if os.access(self.repo / ".mstack/sweep/add.txt", os.R_OK):
            self.skipTest("this user can read everything")
        code, out = self.run_check("PASS cart-add | add.txt", "PASS cart-remove | remove.txt")
        self.assertEqual(code, 2, out)

    def test_each_reason_that_it_is_not_ready(self):
        self.write(".mstack/sweep/empty.txt", "")
        self.write(".mstack/sweep/copy.txt", "added")
        self.write(".mstack/outside.txt", "outside")
        os.utime(self.write(".mstack/sweep/old.txt", "old"), (1, 1))
        for line, reason in {
            "# nothing": "MISSING cart-remove",
            "FAIL cart-remove | remove.txt": "FAIL cart-remove",
            "SKIP cart-remove | needs a phone": "SKIP cart-remove: needs a phone",
            "PASS cart-remove | gone.txt": "NO EVIDENCE cart-remove",
            "PASS cart-remove | ../../testkit/features/cart.md": "NO EVIDENCE cart-remove",
            "PASS cart-remove | ../outside.txt": "NO EVIDENCE cart-remove",
            "PASS cart-remove | results.md": "NO EVIDENCE cart-remove",
            "PASS cart-remove | empty.txt": "NO EVIDENCE cart-remove",
            "PASS cart-remove | copy.txt": "SAME EVIDENCE cart-remove",
            "PASS cart-remove | old.txt": "OLD EVIDENCE cart-remove",
            "PASS cart-remove | remove.txt\nPASS cart-new | add.txt": "NOT IN MAP cart-new",
        }.items():
            with self.subTest(line):
                code, out = self.run_check("PASS cart-add | add.txt", line)
                self.assertEqual(code, 1, out)
                self.assertIn(reason, out)

    def test_results_that_cannot_be_trusted(self):
        both = ["PASS cart-add | add.txt", "PASS cart-remove | remove.txt"]
        self.assertIn("not a result line", self.run_check(*both, "it all works")[1])
        self.assertIn("second result", self.run_check(*both, both[0])[1])
        self.assertIn("second commit", self.run_check(*both, "commit abc")[1])
        self.assertIn("does not name the commit", self.run_raw(both[0])[1])
        self.assertEqual(self.run_check(*both, commit="0000000")[0], 2)
        extra = self.write("override.py", "x = 1\n")
        self.assertIn("override.py", self.run_check(*both)[1])
        extra.unlink()
        self.write("testkit/features/cart.md", MAP + "\n")
        self.assertIn("not what you tested", self.run_check(*both)[1])
        old = self.git("rev-parse", "HEAD")
        self.commit()
        self.assertIn("Test again", self.run_check(*both, commit=old)[1])

    def test_map_that_cannot_be_used(self):
        for text, reason in {"# Cart\n": "lists no journeys", MAP + MAP: "in the map twice"}.items():
            with self.subTest(reason):
                self.write("testkit/features/cart.md", text)
                self.commit()
                code, out = self.run_check()
                self.assertEqual(code, 2, out)
                self.assertIn(reason, out)
        self.git("rm", "-q", "testkit/features/cart.md")
        self.git("commit", "-qm", "x")
        self.assertIn("no feature files", self.run_check()[1])
        self.git("rm", "-q", "testkit/features/README.md")
        self.assertIn("no feature map", self.run_check()[1])


if __name__ == "__main__":
    unittest.main()
