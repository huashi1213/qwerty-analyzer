import importlib.util
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from qwerty.engine import (
    AnalysisConfig,
    AnalysisError,
    analyze_directory,
    analyze_repository,
    compare_revisions,
    persist_analysis,
    select_snapshot_commits,
)
from qwerty.models import CommitInfo
from qwerty.report import generate_report, load_report_data
from tests.helpers import init_repo, make_small_repo


def commit_at(index, is_merge=False):
    date = datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(days=index)
    return CommitInfo(
        hash=f"{index:040d}",
        short_hash=f"{index:07d}",
        author="A",
        email="a@example.com",
        date=date,
        subject=f"commit {index}",
        is_merge=is_merge,
    )


class SnapshotSelectionTest(unittest.TestCase):
    def test_even_sampling_includes_oldest_and_newest_non_merge(self):
        commits = [commit_at(i, is_merge=(i == 3)) for i in range(6)]
        commits.reverse()  # 新到旧，与 GitRepository.commits 一致
        selected = select_snapshot_commits(commits, 3)
        self.assertEqual(len(selected), 3)
        self.assertEqual([c.subject for c in selected], ["commit 0", "commit 2", "commit 5"])
        self.assertTrue(all(not c.is_merge for c in selected))

    def test_all_or_single(self):
        commits = [commit_at(i) for i in range(3)]
        commits.reverse()
        self.assertEqual(len(select_snapshot_commits(commits, 10)), 3)
        self.assertEqual(select_snapshot_commits(commits, 1)[0].subject, "commit 2")
        self.assertEqual(select_snapshot_commits(commits, 0)[0].subject, "commit 2")
        self.assertEqual(select_snapshot_commits([], 3), [])


@unittest.skipUnless(shutil.which("git"), "需要本机安装 git")
class RepositoryPipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.repo = make_small_repo(self.base / "repo")
        self.config = AnalysisConfig(snapshot_count=2)

    def tearDown(self):
        self.tmp.cleanup()

    def test_analyze_repository(self):
        progress_messages = []
        analysis = analyze_repository(
            self.repo, name="small", config=self.config, progress=progress_messages.append
        )
        self.assertEqual(analysis.repo_name, "small")
        self.assertEqual(len(analysis.commits), 3)
        self.assertEqual(len(analysis.snapshots), 2)
        self.assertEqual(analysis.snapshots[0].commit_hash, analysis.commits[-1].hash)
        self.assertEqual(analysis.snapshots[-1].commit_hash, analysis.commits[0].hash)
        self.assertGreater(analysis.latest_snapshot.sloc, analysis.snapshots[0].sloc)
        self.assertEqual(analysis.stats["total_commits"], 3)
        self.assertEqual(analysis.stats["fix_commits"], 1)
        self.assertAlmostEqual(analysis.stats["fix_ratio"], 100.0 / 3.0)
        self.assertEqual(analysis.stats["categories"], {"chore": 1, "feat": 1, "fix": 1})
        self.assertEqual(analysis.dependency.snapshot_hash, analysis.head_hash)
        self.assertEqual(analysis.dependency.node_count, 3)
        self.assertTrue(analysis.hotspots)
        self.assertEqual(analysis.hotspots[0].path, "pkg/calc.py")
        self.assertTrue(any("读取到 3 条提交" in message for message in progress_messages))
        latest_smells = analysis.latest_snapshot.smells
        self.assertIn("unused_import", {s.rule_id for s in latest_smells})

    def test_persist_and_generate_report(self):
        analysis = analyze_repository(self.repo, name="small", config=self.config)
        db_path = self.base / "qwerty.db"
        repo_id = persist_analysis(analysis, db_path)
        self.assertEqual(repo_id, 1)
        data = load_report_data(db_path, "small")
        self.assertEqual(data.repo["name"], "small")
        self.assertEqual(len(data.snapshots), 2)
        self.assertEqual(data.repo["name"], "small")
        self.assertTrue(Path(data.repo["path"]).is_dir())
        self.assertTrue(data.hotspots)

        out = self.base / "report"
        paths = generate_report(data, out, make_charts=False)
        self.assertTrue(Path(paths["markdown"]).is_file())
        self.assertTrue(Path(paths["html"]).is_file())
        self.assertTrue(Path(paths["summary"]).is_file())
        markdown = Path(paths["markdown"]).read_text(encoding="utf-8")
        self.assertIn("# 开源项目演化分析报告：small", markdown)
        self.assertIn("## 5. 热点文件与风险", markdown)
        self.assertIn("pkg/calc.py", markdown)
        self.assertIn("缺陷修复提交", markdown)
        html = Path(paths["html"]).read_text(encoding="utf-8")
        self.assertIn("<table>", html)
        self.assertIn("<!DOCTYPE html>", html)
        self.assertIn("热点文件与风险", html)

    @unittest.skipUnless(importlib.util.find_spec("matplotlib"), "需要 matplotlib 生成图表")
    def test_report_with_charts(self):
        analysis = analyze_repository(self.repo, name="small", config=self.config)
        db_path = self.base / "qwerty.db"
        persist_analysis(analysis, db_path)
        data = load_report_data(db_path, "small")
        paths = generate_report(data, self.base / "report_charts", make_charts=True)
        self.assertTrue((self.base / "report_charts" / "assets" / "evolution.png").is_file())
        self.assertTrue((self.base / "report_charts" / "assets" / "commit_activity.png").is_file())
        html = Path(paths["html"]).read_text(encoding="utf-8")
        self.assertIn("data:image/png;base64,", html)

    def test_compare_revisions(self):
        result = compare_revisions(self.repo, "HEAD~2", "HEAD")
        self.assertEqual(result["summary"]["added"], 1)
        self.assertEqual(result["summary"]["removed"], 0)
        self.assertEqual(result["summary"]["modified"], 1)
        self.assertGreater(result["summary"]["delta_sloc"], 0)
        by_path = {row["path"]: row for row in result["files"]}
        self.assertEqual(by_path["pkg/io.py"]["status"], "added")
        self.assertEqual(by_path["pkg/calc.py"]["status"], "modified")
        self.assertGreater(by_path["pkg/calc.py"]["delta_sloc"], 0)
        self.assertEqual(by_path["pkg/__init__.py"]["status"], "unchanged")

    def test_analyze_directory_package_and_file(self):
        tree, dependency = analyze_directory(self.repo / "pkg", self.config)
        self.assertEqual({f.path for f in tree.files}, {"pkg/__init__.py", "pkg/calc.py", "pkg/io.py"})
        self.assertIn("pkg.calc", dependency.nodes)
        single_tree, _ = analyze_directory(self.repo / "pkg" / "calc.py", self.config)
        self.assertEqual(len(single_tree.files), 1)
        self.assertEqual(single_tree.files[0].path, "calc.py")

    def test_errors(self):
        with self.assertRaises(AnalysisError):
            analyze_repository(self.base / "not-a-repo", config=self.config)
        empty = init_repo(self.base / "empty")
        with self.assertRaises(AnalysisError):
            analyze_repository(empty, config=self.config)
        with self.assertRaises(AnalysisError):
            analyze_directory(self.base / "missing")


if __name__ == "__main__":
    unittest.main()
