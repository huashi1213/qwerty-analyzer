import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from qwerty.models import (
    CommitInfo,
    DependencyReport,
    FileChange,
    FileMetrics,
    FunctionMetrics,
    Smell,
    SnapshotMetrics,
)
from qwerty.storage import qwerty


def sample_commit(commit_hash="a" * 40, message="feat: add parser", date="2025-01-01T10:00:00+00:00"):
    return CommitInfo(
        hash=commit_hash,
        short_hash=commit_hash[:7],
        author="Alice",
        email="alice@example.com",
        date=datetime.fromisoformat(date),
        subject=message,
        body="body text",
        parents=["0" * 40],
        files=[FileChange("pkg/mod.py", added=3, deleted=1)],
        category="feat",
        is_fix=False,
    )


def sample_snapshot(commit_hash="a" * 40):
    return SnapshotMetrics(
        commit_hash=commit_hash,
        short_hash=commit_hash[:7],
        authored_at=datetime.fromisoformat("2025-01-01T10:00:00+00:00"),
        analyzed_at=datetime.now(timezone.utc),
        python_files=1,
        total_lines=3,
        sloc=2,
        functions=1,
        classes=0,
        avg_complexity=2.0,
        max_complexity=2,
        mean_mi=80.0,
        docstring_coverage=100.0,
        annotation_coverage=50.0,
        smell_count=1,
        parse_error_count=0,
        total_halstead_volume=12.5,
        file_metrics=[
            FileMetrics(
                path="pkg/mod.py",
                lines=3,
                sloc=2,
                blank_lines=1,
                comment_lines=0,
                functions=1,
                classes=0,
                complexity_total=2,
                complexity_avg=2.0,
                complexity_max=2,
                halstead_volume=12.5,
                halstead_difficulty=1.0,
                halstead_effort=12.5,
                maintainability_index=80.0,
                docstring_coverage=100.0,
                annotation_coverage=50.0,
                smell_count=1,
            )
        ],
        function_metrics=[
            FunctionMetrics(
                name="f",
                qualname="f",
                lineno=1,
                end_lineno=3,
                sloc=2,
                complexity=2,
                nesting=1,
                args_count=1,
                has_docstring=True,
                has_return_annotation=False,
                path="pkg/mod.py",
            )
        ],
        smells=[
            Smell(
                rule_id="high_complexity",
                severity="warning",
                path="pkg/mod.py",
                line=1,
                message="too complex",
                symbol="f",
            )
        ],
    )


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "qwerty.db"
        self.db = qwerty(self.db_path)
        self.dependency = DependencyReport(
            nodes=["a", "b", "c"],
            edges=[("a", "b")],
            fan_in={"a": 0, "b": 1, "c": 0},
            fan_out={"a": 1, "b": 0, "c": 0},
            cycles=[],
            pagerank={"a": 0.5, "b": 0.4, "c": 0.1},
            snapshot_hash="a" * 40,
        )

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_schema_created(self):
        names = {
            row["name"]
            for row in self.db.conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        self.assertTrue(
            {
                "qwerty_repositories",
                "qwerty_commits",
                "qwerty_commit_files",
                "qwerty_snapshots",
                "qwerty_file_metrics",
                "qwerty_function_metrics",
                "qwerty_smells",
                "qwerty_dependencies",
                "qwerty_dependency_metrics",
            }
            <= names
        )

    def test_save_and_query_roundtrip(self):
        repo_id = self.db.save_analysis(
            name="demo",
            path="/tmp/demo",
            url="https://example.com/demo.git",
            head_hash="a" * 40,
            commits=[sample_commit()],
            snapshots=[sample_snapshot()],
            dependency=self.dependency,
        )
        self.assertGreater(repo_id, 0)

        repo = self.db.get_repository("demo")
        self.assertEqual(repo["id"], repo_id)
        self.assertEqual(repo["commit_count"], 1)
        self.assertEqual(repo["first_commit_at"], "2025-01-01T10:00:00+00:00")
        self.assertEqual(self.db.get_repository(repo_id)["name"], "demo")
        self.assertEqual(len(self.db.list_repositories()), 1)

        commits = self.db.get_commits(repo_id)
        self.assertEqual(len(commits), 1)
        self.assertEqual(commits[0].subject, "feat: add parser")
        self.assertEqual(commits[0].body, "body text")
        self.assertEqual(commits[0].files[0].path, "pkg/mod.py")
        self.assertEqual(commits[0].insertions, 3)
        self.assertEqual(commits[0].date, datetime.fromisoformat("2025-01-01T10:00:00+00:00"))

        snapshots = self.db.get_snapshots(repo_id)
        self.assertEqual(len(snapshots), 1)
        snapshot = snapshots[0]
        self.assertIsNotNone(snapshot.id)
        self.assertEqual(snapshot.sloc, 2)
        self.assertAlmostEqual(snapshot.mean_mi, 80.0)
        self.assertEqual(self.db.latest_snapshot_id(repo_id), snapshot.id)

        files = self.db.get_file_metrics(snapshot.id)
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].path, "pkg/mod.py")
        self.assertEqual(files[0].blank_lines, 1)
        self.assertEqual(files[0].complexity_max, 2)

        functions = self.db.get_function_metrics(snapshot.id)
        self.assertEqual(len(functions), 1)
        self.assertEqual(functions[0].qualname, "f")
        self.assertEqual(functions[0].path, "pkg/mod.py")
        self.assertTrue(functions[0].has_docstring)

        smells = self.db.get_smells(snapshot.id)
        self.assertEqual(len(smells), 1)
        self.assertEqual(smells[0].rule_id, "high_complexity")
        self.assertEqual(smells[0].symbol, "f")

        dependency = self.db.get_dependencies(repo_id)
        self.assertEqual(dependency.edges, [("a", "b")])
        self.assertEqual(dependency.fan_in["b"], 1)
        self.assertIn("c", dependency.nodes)  # 孤立模块也能还原
        self.assertEqual(dependency.pagerank["a"], 0.5)

    def test_reanalysis_replaces_same_name(self):
        self.db.save_analysis("demo", "/tmp/demo", "", "a" * 40, [sample_commit()], [sample_snapshot()])
        self.db.save_analysis(
            "demo",
            "/tmp/demo",
            "",
            "b" * 40,
            [sample_commit("b" * 40, "fix: bug")],
            [sample_snapshot("b" * 40)],
        )
        repos = self.db.list_repositories()
        self.assertEqual(len(repos), 1)
        self.assertEqual(repos[0]["head_hash"], "b" * 40)
        repo_id = repos[0]["id"]
        self.assertEqual(len(self.db.get_commits(repo_id)), 1)
        self.assertEqual(self.db.get_commits(repo_id)[0].subject, "fix: bug")
        self.assertEqual(len(self.db.get_snapshots(repo_id)), 1)

    def test_delete_cascades(self):
        repo_id = self.db.save_analysis(
            "demo", "/tmp/demo", "", "a" * 40, [sample_commit()], [sample_snapshot()]
        )
        self.assertTrue(self.db.delete_repository("demo"))
        self.assertFalse(self.db.delete_repository("demo"))
        self.assertIsNone(self.db.get_repository(repo_id))
        for table in ("qwerty_commits", "qwerty_snapshots", "qwerty_file_metrics", "qwerty_smells"):
            count = self.db.conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"]
            self.assertEqual(count, 0, table)

    def test_missing_repository(self):
        self.assertIsNone(self.db.get_repository("nope"))
        self.assertIsNone(self.db.latest_snapshot_id(999))
        self.assertFalse(self.db.delete_repository("nope"))

    def test_memory_database(self):
        with qwerty(":memory:") as memory_db:
            self.assertEqual(memory_db.list_repositories(), [])


if __name__ == "__main__":
    unittest.main()
