import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from qwerty.cli import main
from tests.helpers import make_small_repo


def run_cli(*argv):
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = main(list(argv))
    return code, stdout.getvalue(), stderr.getvalue()


@unittest.skipUnless(shutil.which("git"), "需要本机安装 git")
class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.repo = make_small_repo(self.base / "repo")
        self.db = self.base / "qwerty.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_metrics_and_json_output(self):
        output = self.base / "metrics.json"
        code, stdout, _ = run_cli("metrics", str(self.repo / "pkg"), "--json", str(output), "--top", "2")
        self.assertEqual(code, 0)
        self.assertIn("Python 文件 3 个", stdout)
        payload = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(payload["summary"]["python_files"], 3)
        self.assertEqual(len(payload["files"]), 3)
        self.assertEqual(payload["dependency"]["node_count"], 3)
        self.assertTrue(payload["smells"])

    def test_smells_filter_and_json(self):
        bad = self.base / "bad.py"
        bad.write_text("def f():\n    try:\n        return 1\n    except:\n        return 0\n", encoding="utf-8")
        output = self.base / "smells.json"
        code, stdout, _ = run_cli("smells", str(bad), "--rule", "bare_except", "--json", str(output))
        self.assertEqual(code, 0)
        self.assertIn("bare_except", stdout)
        payload = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["smells"][0]["rule_id"], "bare_except")

    def test_analyze_report_repos_and_history(self):
        out = self.base / "report"
        code, stdout, stderr = run_cli(
            "analyze", str(self.repo), "--db", str(self.db), "--name", "cli_demo",
            "--snapshots", "2", "--out", str(out), "--no-charts", "--quiet",
        )
        self.assertEqual(code, 0, stderr)
        self.assertIn("已分析仓库：cli_demo", stdout)
        self.assertTrue((out / "report.md").is_file())
        self.assertTrue((out / "report.html").is_file())
        self.assertTrue((out / "summary.json").is_file())

        code, stdout, _ = run_cli("repos", "--db", str(self.db))
        self.assertEqual(code, 0)
        self.assertIn("cli_demo", stdout)

        # 只有一个仓库时可以省略 --name
        code, stdout, _ = run_cli("report", "--db", str(self.db), "--out", str(self.base / "again"), "--no-charts")
        self.assertEqual(code, 0)
        self.assertIn("report.md", stdout)

        code, stdout, _ = run_cli("history", str(self.repo), "--top", "2")
        self.assertEqual(code, 0)
        self.assertIn("提交 3 条", stdout)
        self.assertIn("fix", stdout)

    def test_diff(self):
        output = self.base / "diff.json"
        code, stdout, _ = run_cli("diff", str(self.repo), "HEAD~2", "HEAD", "--json", str(output))
        self.assertEqual(code, 0)
        self.assertIn("pkg/calc.py", stdout)
        self.assertIn("pkg/io.py", stdout)
        payload = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(payload["summary"]["added"], 1)

    def test_init_db_and_errors(self):
        db = self.base / "empty.db"
        code, stdout, _ = run_cli("init-db", "--db", str(db))
        self.assertEqual(code, 0)
        self.assertTrue(db.is_file())

        code, stdout, _ = run_cli("repos", "--db", str(db))
        self.assertEqual(code, 0)
        self.assertIn("还没有分析记录", stdout)

        code, stdout, stderr = run_cli("analyze", str(self.base / "missing"), "--db", str(db))
        self.assertEqual(code, 2)
        self.assertIn("错误：", stderr)

        code, stdout, stderr = run_cli("report", "--db", str(db))
        self.assertEqual(code, 2)
        self.assertIn("没有任何仓库", stderr)

    def test_multiple_repos_require_name(self):
        for index in (1, 2):
            out = self.base / f"report{index}"
            code, _, stderr = run_cli(
                "analyze", str(self.repo), "--db", str(self.db), "--name", f"demo{index}",
                "--snapshots", "1", "--out", str(out), "--no-charts", "--quiet",
            )
            self.assertEqual(code, 0, stderr)
        code, _, stderr = run_cli("report", "--db", str(self.db))
        self.assertEqual(code, 2)
        self.assertIn("多个仓库", stderr)
        code, _, _ = run_cli("report", "--db", str(self.db), "--name", "demo2", "--out", str(self.base / "r2"), "--no-charts")
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
