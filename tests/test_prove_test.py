import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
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

    def test_ignored_file_needs_copy(self):
        self.write("secret.txt", "s")
        self.fix()
        self.write("test_add.py", "open('secret.txt')\n" + GOOD)
        self.assertEqual(self.prove()[0], 2)
        self.assertEqual(self.prove("--copy", "secret.txt")[0], 0)

    def test_runs_from_a_subfolder(self):
        self.write("pkg/keep.txt", "")
        self.commit()
        self.fix()
        self.write("test_add.py", GOOD)
        code, out = self.prove(cmd=[sys.executable, "../test_add.py"], cwd=self.repo / "pkg")
        self.assertEqual(code, 0, out)

    def test_fix_file_inside_a_test_folder(self):
        self.write("checks/helper.py", "x = 1\n")
        self.commit()
        self.write("checks/helper.py", "x = 2\n")
        self.fix()
        self.write("checks/verify.py", "from helper import x\nassert x == 2\n")
        code, out = self.prove("--test-file", "checks", "--fix-file", "checks/helper.py",
                               cmd=[sys.executable, "checks/verify.py"])
        self.assertEqual(code, 0, out)

    def test_case_only_folder_rename(self):
        self.write("Sub/a.py", "")
        self.commit()
        self.git("mv", "Sub", "tmp")  # two steps, or macOS keeps the old name on disk
        self.git("mv", "tmp", "sub")
        self.write("test_add.py", "import os\nassert 'sub' in os.listdir('.')\n")
        code, out = self.prove()
        self.assertEqual(code, 0, out)

    def test_option_with_wrong_case_is_refused(self):
        self.write("tests/helper.py", "x = 1\n")
        self.commit()
        self.write("tests/helper.py", "x = 2\n")
        self.fix()
        self.write("tests/test_x.py", "from helper import x\nassert x == 2\n")
        cmd = [sys.executable, "tests/test_x.py"]
        self.assertEqual(self.prove("--fix-file", "Tests/helper.py", cmd=cmd)[0], 2)
        self.assertEqual(self.prove("--fix-file", "tests/helper.py", cmd=cmd)[0], 0)

    def test_fix_file_can_be_a_deleted_file(self):
        self.write("ab_test.py", "")
        self.commit()
        (self.repo / "ab_test.py").unlink()
        self.write("test_add.py", "import os\nassert not os.path.exists('ab_test.py')\n")
        code, out = self.prove("--fix-file", "ab_test.py")
        self.assertEqual(code, 0, out)

    def test_read_only_folder_is_cleaned_up(self):
        self.write("node_modules/keep/x", "")
        (self.repo / "node_modules/keep").chmod(0o555)
        self.addCleanup((self.repo / "node_modules/keep").chmod, 0o755)
        self.fix()
        self.write("test_add.py", "import os\nos.makedirs('out/deep')\nos.chmod('out', 0o555)\nos.chmod('.', 0o555)\n" + GOOD)
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.dict(os.environ, TMPDIR=tmp):
            code, out = self.prove()
            self.assertEqual(code, 0, out)
            self.assertEqual(os.listdir(tmp), [])
        self.assertEqual((self.repo / "node_modules/keep").stat().st_mode & 0o777, 0o555, "changed the original")

    def test_file_with_a_strange_name(self):
        self.fix()
        self.write("test_add.py", GOOD)
        self.write("naïve file\n.txt", "x")
        self.assertEqual(self.prove()[0], 0)

    def test_unpushed_commits_on_main_are_not_part_of_the_fix(self):
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.write("feature.py", "x = 1\n")
        self.commit()
        self.git("checkout", "-qb", "fix")
        self.write("feature.py", "x = 2\n")
        self.write("test_add.py", "import feature\n")
        self.commit()
        code, out = self.prove()
        self.assertEqual(code, 1, out)

    def test_test_file_spelling_and_folders(self):
        self.fix()
        self.write("tests/test_other.py", "")
        self.write("checks/verify.py", "")
        for spelling in ("./checks/verify.py", "checks", "checks/", str(self.repo / "checks")):
            code, out = self.prove("--test-file", spelling, cmd=[sys.executable, "checks/verify.py"])
            self.assertEqual(code, 1, spelling + out)
        self.assertEqual(self.prove("--test-file", "../x")[0], 2)

    def test_source_folder_named_venv(self):
        self.write("pkg/a.py", "")
        self.commit()
        self.write("pkg/a.py", "# changed")
        self.write("pkg/venv/helper.py", "x = 1\n")
        self.write("test_add.py", "from pkg.venv.helper import x\n")
        code, out = self.prove()
        self.assertEqual(code, 0, out)

    def test_never_writes_through_a_symlink(self):
        with tempfile.TemporaryDirectory() as outside:
            (Path(outside) / "test_a.py").write_text("mine")
            (self.repo / "sub").symlink_to(outside)
            self.commit()
            (self.repo / "sub").unlink()
            self.write("sub/test_a.py", "import sys; sys.path.insert(0, '.')\nfrom add import add\nassert add(2, 2) == 4\n")
            self.fix()
            code, out = self.prove(cmd=[sys.executable, "sub/test_a.py"])
            self.assertEqual(code, 2, out)
            self.assertIn("goes through a symlink", out)
            self.assertEqual((Path(outside) / "test_a.py").read_text(), "mine")
            self.assertEqual(len(os.listdir(outside)), 1)

    def test_copied_files_do_not_leak_between_runs(self):
        self.write("secret.txt", "0")
        self.fix()
        self.write("test_add.py", "from add import add\nif add(2, 2) == 4: open('secret.txt', 'w').write('4')\n"
                                  "assert open('secret.txt').read() == '4'\n")
        code, out = self.prove("--copy", "secret.txt")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.repo / "secret.txt").read_text(), "0")

    def test_copy_never_writes_through_a_symlink(self):
        with tempfile.TemporaryDirectory() as outside:
            (Path(outside) / "f").write_text("mine")
            (self.repo / "one").symlink_to(Path(outside) / "f")
            self.write("dir/keep", "")
            (self.repo / "dir/two").symlink_to(Path(outside) / "f")
            self.commit()
            (self.repo / "one").unlink()
            (self.repo / "dir/two").unlink()
            self.write("one", "new")
            self.write("dir/two", "new")
            self.git("update-index", "--assume-unchanged", "one", "dir/two")
            self.fix()
            self.write("test_add.py", GOOD)
            code, out = self.prove("--copy", "one", "--copy", "dir")
            self.assertEqual(code, 0, out)
            self.assertEqual((Path(outside) / "f").read_text(), "mine")

    def test_copy_must_not_bring_the_fix_back(self):
        self.write("src/a.py", "")
        self.commit()
        self.write("src/a.py", "x = 1\n")
        self.write("test_add.py", "from src.a import x\n")
        self.assertEqual(self.prove("--copy", "src")[0], 2)

    def test_real_virtual_environment_is_linked(self):
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", self.repo / ".venv"], check=True)
        self.fix()
        self.write("test_add.py", GOOD)
        code, out = self.prove(cmd=[".venv/bin/python", "test_add.py"])
        self.assertEqual(code, 0, out)
        self.assertNotIn(".venv", out.split("with-fix")[0])

    def test_works_when_the_git_folder_is_read_only(self):
        self.fix()
        self.write("test_add.py", GOOD)
        git_dir = self.repo / ".git"
        dirs = [git_dir, *(p for p in git_dir.rglob("*") if p.is_dir())]
        try:
            for d in dirs:
                d.chmod(0o555)
            code, out = self.prove()
        finally:
            for d in dirs:
                d.chmod(0o755)
        self.assertEqual(code, 0, out)

    def test_shallow_clone_and_linked_worktree(self):
        self.write("b", "")
        self.commit()
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{self.repo}", f"{d}/shallow"], check=True)
            subprocess.run(["git", "worktree", "add", "-q", "--detach", f"{d}/linked"], cwd=self.repo, check=True)
            for name in ("shallow", "linked"):
                here = Path(d) / name
                (here / "add.py").write_text("def add(a, b):\n    return a + b\n")
                (here / "test_add.py").write_text(GOOD)
                r = subprocess.run([sys.executable, SCRIPT, "--", sys.executable, "test_add.py"],
                                   cwd=here, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, name + r.stdout + r.stderr)

    def test_terminate_cleans_up(self):
        self.stop_with(signal.SIGTERM)

    def test_ctrl_c_cleans_up(self):
        self.stop_with(signal.SIGINT)

    def stop_with(self, sig):
        self.fix()
        self.write("test_add.py", "import time\nopen('started', 'w')\ntime.sleep(60)\n")
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.Popen([sys.executable, SCRIPT, "--", sys.executable, "test_add.py"], cwd=self.repo,
                                 env={**os.environ, "TMPDIR": tmp}, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                 # A shell's "&" makes its jobs ignore Ctrl-C, and children inherit that.
                                 preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
            for _ in range(200):
                if list(Path(tmp).rglob("started")):
                    break
                time.sleep(0.05)
            p.send_signal(sig)
            err = p.communicate(timeout=10)[1]
            self.assertEqual(p.returncode, 2)
            self.assertNotIn(b"Traceback", err)
            self.assertEqual(os.listdir(tmp), [])

    def test_git_settings_of_a_hook_do_not_reach_the_copies(self):
        self.git("checkout", "-qb", "fix")
        self.fix()
        self.write("test_add.py", GOOD)
        self.commit()
        head = (self.repo / ".git/HEAD").read_text()
        with unittest.mock.patch.dict(os.environ, GIT_DIR=str(self.repo / ".git"), GIT_WORK_TREE=str(self.repo),
                                      GIT_INDEX_FILE=str(self.repo / ".git/index")):
            code, out = self.prove()
        self.assertEqual((self.repo / ".git/HEAD").read_text(), head)
        self.assertEqual(code, 0, out)
        self.assertIn("wrong sum", out)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_case_only_rename(self):
        self.write("Foo.py", "")
        self.commit()
        self.git("mv", "Foo.py", "foo.py")
        self.write("test_add.py", "import os\nassert 'foo.py' in os.listdir('.')\n")
        code, out = self.prove()
        self.assertEqual(code, 0, out)

    def test_copy_replaces_an_empty_submodule_folder(self):
        with tempfile.TemporaryDirectory() as lib:
            for args in (["init", "-qb", "main"], ["commit", "-qm", "x", "--allow-empty"]):
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=lib, check=True)
            self.git("-c", "protocol.file.allow=always", "submodule", "--quiet", "add", lib, "vendor")
            self.commit()
            self.fix()
            self.write("test_add.py", "open('vendor/.git')\n" + GOOD)
            code, out = self.prove("--copy", "vendor")
            self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
