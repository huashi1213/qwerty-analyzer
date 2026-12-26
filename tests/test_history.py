import unittest
from datetime import datetime, timezone

from qwerty.history import (
    author_statistics,
    classify_commit,
    classify_commits,
    commit_statistics,
    compute_hotspots,
    file_churn_statistics,
    monthly_statistics,
)
from qwerty.models import CommitInfo, FileChange, FileMetrics


def make_commit(
    subject,
    date="2025-01-10T10:00:00+00:00",
    files=None,
    is_merge=False,
    author="Alice",
    email="alice@example.com",
    body="",
):
    return CommitInfo(
        hash=f"hash-{abs(hash((subject, date))) % 100000:05d}",
        short_hash="abc1234",
        author=author,
        email=email,
        date=datetime.fromisoformat(date),
        subject=subject,
        body=body,
        parents=["p1", "p2"] if is_merge else ["p1"],
        files=list(files or []),
        is_merge=is_merge,
    )


class CommitClassificationTest(unittest.TestCase):
    def test_conventional_commits(self):
        cases = {
            "feat(cli): add export": ("feat", False),
            "fix: crash on empty input": ("fix", True),
            "docs: update README": ("docs", False),
            "refactor: split report rendering": ("refactor", False),
            "perf: cache category lookups": ("perf", False),
            "test: add budget tests": ("test", False),
            "chore: bump version": ("chore", False),
            "revert: undo change": ("revert", False),
            "fix!: breaking typo fix": ("fix", True),
        }
        for subject, (category, is_fix) in cases.items():
            with self.subTest(subject=subject):
                commit = classify_commit(make_commit(subject))
                self.assertEqual(commit.category, category)
                self.assertEqual(commit.is_fix, is_fix)

    def test_keyword_heuristics(self):
        cases = {
            "Fix crash when input is empty": ("fix", True),
            "修复月度统计错误": ("fix", True),
            "resolve issue #42 in importer": ("fix", True),
            "Add support for category filters": ("feat", False),
            "update README examples": ("docs", False),
            "cleanup old helper": ("refactor", False),
            "optimize report rendering": ("perf", False),
            "bump dependencies": ("chore", False),
            "misc tweaks": ("other", False),
            "prefix calculation tweak": ("other", False),
        }
        for subject, (category, is_fix) in cases.items():
            with self.subTest(subject=subject):
                commit = classify_commit(make_commit(subject))
                self.assertEqual(commit.category, category)
                self.assertEqual(commit.is_fix, is_fix)

    def test_merge_commits_are_not_fixes(self):
        commit = classify_commit(
            make_commit("Merge pull request #12 from fix/empty-input", is_merge=True)
        )
        self.assertEqual(commit.category, "merge")
        self.assertFalse(commit.is_fix)

    def test_body_keywords_are_considered(self):
        commit = make_commit("update parser", body="this fixes a crash on empty input")
        classify_commit(commit)
        self.assertEqual(commit.category, "fix")
        self.assertTrue(commit.is_fix)


class HistoryStatisticsTest(unittest.TestCase):
    def setUp(self):
        self.commits = [
            make_commit(
                "feat: add alpha", "2025-01-05T10:00:00+00:00",
                [FileChange("a.py", added=10, deleted=2)], author="Alice",
            ),
            make_commit(
                "fix: handle empty a", "2025-01-20T10:00:00+00:00",
                [FileChange("a.py", added=3, deleted=1)], author="Bob", email="bob@example.com",
            ),
            make_commit(
                "docs: describe usage", "2025-02-02T10:00:00+00:00",
                [FileChange("README.md", added=20, deleted=0)], author="Alice",
            ),
            make_commit(
                "Merge branch feature", "2025-02-03T10:00:00+00:00",
                [FileChange("a.py", added=99, deleted=99)], is_merge=True,
            ),
        ]
        classify_commits(self.commits)

    def test_commit_statistics(self):
        stats = commit_statistics(self.commits)
        self.assertEqual(stats["total_commits"], 4)
        self.assertEqual(stats["merge_commits"], 1)
        self.assertEqual(stats["non_merge_commits"], 3)
        self.assertEqual(stats["fix_commits"], 1)
        self.assertAlmostEqual(stats["fix_ratio"], 100.0 / 3.0)
        self.assertEqual(stats["insertions"], 33)
        self.assertEqual(stats["deletions"], 3)
        self.assertEqual(stats["author_count"], 2)
        self.assertEqual(stats["categories"], {"feat": 1, "fix": 1, "docs": 1})
        self.assertEqual(stats["first_commit_at"].month, 1)

    def test_monthly_statistics_excludes_merges(self):
        monthly = monthly_statistics(self.commits)
        self.assertEqual([m["month"] for m in monthly], ["2025-01", "2025-02"])
        jan, feb = monthly
        self.assertEqual((jan["commits"], jan["fixes"], jan["churn"]), (2, 1, 16))
        self.assertEqual((feb["commits"], feb["fixes"], feb["churn"]), (1, 0, 20))

    def test_author_statistics(self):
        authors = author_statistics(self.commits)
        self.assertEqual(authors[0]["author"], "Alice")
        self.assertEqual(authors[0]["commits"], 2)
        self.assertEqual(authors[0]["fixes"], 0)
        self.assertEqual(authors[1]["author"], "Bob")
        self.assertEqual(authors[1]["fixes"], 1)

    def test_file_churn_statistics(self):
        churn = file_churn_statistics(self.commits)
        self.assertEqual(churn["a.py"]["commits"], 2)
        self.assertEqual(churn["a.py"]["churn"], 16)
        self.assertEqual(churn["a.py"]["fix_touches"], 1)
        self.assertEqual(churn["README.md"]["commits"], 1)

    def test_hotspot_risk_formula(self):
        commits = [
            make_commit("fix: patch a", files=[FileChange("a.py", added=90, deleted=10)]),
            make_commit("feat: extend b", files=[FileChange("b.py", added=10, deleted=0)]),
            make_commit("chore: notes", files=[FileChange("notes.txt", added=1000, deleted=0)]),
        ]
        classify_commits(commits)
        latest = [
            FileMetrics(path="a.py", complexity_max=10, complexity_avg=4.0, sloc=100),
            FileMetrics(path="b.py", complexity_max=1, complexity_avg=1.0, sloc=10),
        ]
        hotspots = compute_hotspots(commits, latest)
        self.assertEqual([h.path for h in hotspots], ["a.py", "b.py"])
        self.assertAlmostEqual(hotspots[0].risk_score, 100.0, places=2)
        self.assertAlmostEqual(hotspots[1].risk_score, 8.0, places=2)
        self.assertEqual(compute_hotspots(commits, latest, top_n=1)[0].path, "a.py")


if __name__ == "__main__":
    unittest.main()
