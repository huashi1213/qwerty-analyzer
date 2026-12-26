import shutil
import tempfile
import unittest
from pathlib import Path

from qwerty.git_reader import GitError, GitRepository, is_git_repository
from tests.helpers import commit, init_repo, run_git


@unittest.skipUnless(shutil.which("git"), "需要本机安装 git")
class GitReaderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        repo = init_repo(Path(cls.tmp.name) / "repo")
        cls.c1 = commit(repo, {
            "README.md": "# demo\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "def a():\n    return 1\n",
        }, "chore: initial import", "2025-01-01T10:00:00+00:00", ("Alice", "alice@example.com"))
        cls.c2 = commit(repo, {
            "pkg/a.py": "def a():\n    x = 1\n    return x + 1\n",
            "pkg/b.py": "def b():\n    return 2\n",
            "pkg/nested/c.py": "def c():\n    return 3\n",
        }, "feat: add b\n\nBody line.", "2025-02-01T10:00:00+00:00", ("Bob", "bob@example.com"))
        run_git(repo, ["tag", "v1.0"])
        run_git(repo, ["checkout", "-q", "-b", "feature"])
        cls.c3 = commit(repo, {
            "pkg/b.py": "def b():\n    return 20\n",
        }, "fix: correct b value", "2025-02-15T10:00:00+00:00", ("Alice", "alice@example.com"))
        run_git(repo, ["checkout", "-q", "main"])
        run_git(
            repo,
            ["merge", "--no-ff", "feature", "-m", "Merge branch feature"],
            env_extra={
                "GIT_AUTHOR_NAME": "Bob",
                "GIT_AUTHOR_EMAIL": "bob@example.com",
                "GIT_AUTHOR_DATE": "2025-02-20T10:00:00+00:00",
                "GIT_COMMITTER_NAME": "Bob",
                "GIT_COMMITTER_EMAIL": "bob@example.com",
                "GIT_COMMITTER_DATE": "2025-02-20T10:00:00+00:00",
            },
        )
        cls.repo_path = repo
        cls.repo = GitRepository(repo)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_basic_properties(self):
        self.assertEqual(len(self.repo.head_hash), 40)
        self.assertEqual(len(self.repo.head_short), 7)
        self.assertEqual(self.repo.current_branch, "main")
        self.assertEqual(self.repo.commit_count(), 4)
        self.assertEqual(self.repo.resolve("v1.0"), self.c2)
        self.assertEqual(self.repo.remote_url, "")

    def test_commits_are_parsed_newest_first(self):
        commits = self.repo.commits()
        self.assertEqual(len(commits), 4)
        self.assertTrue(commits[0].is_merge)
        self.assertEqual(commits[0].subject, "Merge branch feature")
        self.assertEqual(len(commits[0].parents), 2)
        self.assertEqual(commits[0].hash, self.repo.head_hash)

        feat = next(c for c in commits if c.subject == "feat: add b")
        self.assertEqual(feat.body, "Body line.")
        self.assertEqual(feat.author, "Bob")
        self.assertEqual(feat.email, "bob@example.com")
        self.assertEqual(feat.hash, self.c2)
        self.assertEqual({f.path for f in feat.files}, {"pkg/a.py", "pkg/b.py", "pkg/nested/c.py"})
        a_change = next(f for f in feat.files if f.path == "pkg/a.py")
        self.assertEqual((a_change.added, a_change.deleted), (2, 1))
        self.assertEqual(feat.insertions, 6)
        self.assertEqual(feat.deletions, 1)

        fix = next(c for c in commits if c.subject.startswith("fix:"))
        self.assertEqual(fix.hash, self.c3)
        self.assertEqual(fix.files[0].path, "pkg/b.py")

    def test_filters_and_limits(self):
        self.assertEqual(len(self.repo.commits(max_count=2)), 2)
        since = self.repo.commits(since="2025-02-10")
        self.assertEqual({c.subject for c in since}, {"fix: correct b value", "Merge branch feature"})
        until = self.repo.commits(until="2025-02-05T00:00:00+00:00")
        self.assertEqual({c.subject for c in until}, {"chore: initial import", "feat: add b"})

    def test_list_files_and_show_file(self):
        files = self.repo.list_python_files()
        self.assertEqual(set(files), {"pkg/__init__.py", "pkg/a.py", "pkg/b.py", "pkg/nested/c.py"})
        self.assertIn("return x + 1", self.repo.show_file("HEAD", "pkg/a.py"))
        self.assertIn("return 20", self.repo.show_file(self.c3, "pkg/b.py"))

    def test_export_tree(self):
        with tempfile.TemporaryDirectory() as dest:
            self.repo.export_tree("HEAD", dest)
            root = Path(dest)
            self.assertTrue((root / "pkg" / "a.py").is_file())
            self.assertTrue((root / "pkg" / "nested" / "c.py").is_file())
            self.assertFalse((root / "README.md").exists())
            content = (root / "pkg" / "b.py").read_text(encoding="utf-8")
            self.assertIn("return 20", content)

    def test_tags(self):
        tags = self.repo.tags()
        self.assertEqual([t["name"] for t in tags], ["v1.0"])
        self.assertTrue(tags[0]["date"].startswith("2025-02-01"))
        self.assertEqual(len(tags[0]["hash"]), 40)

    def test_non_repository_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(is_git_repository(tmp))
            with self.assertRaises(GitError):
                GitRepository(tmp)
            with self.assertRaises(GitError):
                GitRepository(Path(tmp) / "missing")


if __name__ == "__main__":
    unittest.main()
