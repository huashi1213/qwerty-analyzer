import tempfile
import textwrap
import unittest
from pathlib import Path

from qwerty.ast_analyzer import (
    AstAnalyzer,
    compute_complexity,
    compute_halstead,
    compute_nesting,
    maintainability_index,
    summarize_snapshot,
)
from qwerty.rules import SmellConfig


def dedent(text: str) -> str:
    return textwrap.dedent(text).lstrip("\n")


def rule_ids(smells):
    return {smell.rule_id for smell in smells}


class ComplexityAndNestingTest(unittest.TestCase):
    def test_decision_points_are_counted(self):
        source = dedent(
            '''
            def f(x):
                if x > 0 and x < 10:
                    for i in range(x):
                        if i % 2 == 0:
                            pass
                try:
                    y = 1 if x else 2
                except ValueError:
                    pass
                nums = [i for i in range(5) if i > 2 if i < 4]
                return y
            '''
        )
        analyzer = AstAnalyzer()
        _, functions, _ = analyzer.analyze_source(source)
        self.assertEqual(len(functions), 1)
        # 1(基线) + if + and + for + if + ifexp + except + 2*推导式if = 9
        self.assertEqual(functions[0].complexity, 9)

    def test_nested_function_is_computed_separately(self):
        source = dedent(
            '''
            def outer(x):
                if x:
                    def inner(y):
                        if y:
                            return 1
                        return 0
                    return inner(x)
                return 0
            '''
        )
        _, functions, _ = AstAnalyzer().analyze_source(source)
        by_name = {fn.qualname: fn for fn in functions}
        self.assertEqual(set(by_name), {"outer", "outer.inner"})
        self.assertEqual(by_name["outer"].complexity, 2)
        self.assertEqual(by_name["outer.inner"].complexity, 2)

    def test_nesting_depth_and_elif_chain(self):
        deep = dedent(
            '''
            def deep(x):
                if x:
                    for i in x:
                        while i:
                            if i > 1:
                                return i
                return 0
            '''
        )
        chain = dedent(
            '''
            def chain(x):
                if x == 1:
                    return 1
                elif x == 2:
                    return 2
                elif x == 3:
                    return 3
                else:
                    return 4
            '''
        )
        _, deep_functions, _ = AstAnalyzer().analyze_source(deep)
        _, chain_functions, _ = AstAnalyzer().analyze_source(chain)
        self.assertEqual(deep_functions[0].nesting, 4)
        self.assertEqual(chain_functions[0].nesting, 1)


class BasicMetricsTest(unittest.TestCase):
    def test_file_metrics_docstring_annotation_and_complexity(self):
        source = dedent(
            '''
            def add(a: int, b: int) -> int:
                """Add two numbers."""
                return a + b


            class Calc:
                """A calculator."""

                def mul(self, a: int, b: int) -> int:
                    return a * b
            '''
        )
        metrics, functions, smells = AstAnalyzer().analyze_source(source, path="calc.py")
        self.assertEqual(metrics.functions, 2)
        self.assertEqual(metrics.classes, 1)
        self.assertEqual(metrics.complexity_total, 2)
        self.assertAlmostEqual(metrics.complexity_avg, 1.0)
        self.assertEqual(metrics.complexity_max, 1)
        self.assertAlmostEqual(metrics.docstring_coverage, 200.0 / 3.0, places=2)
        self.assertAlmostEqual(metrics.annotation_coverage, 100.0)
        self.assertGreater(metrics.halstead_volume, 0)
        self.assertGreaterEqual(metrics.maintainability_index, 0.0)
        self.assertLessEqual(metrics.maintainability_index, 100.0)
        self.assertEqual([fn.qualname for fn in functions], ["add", "Calc.mul"])
        self.assertIsNone(metrics.parse_error)
        self.assertEqual(smells, [])

    def test_annotation_coverage_partial(self):
        source = dedent(
            '''
            def f(a, b: int):
                return a + b
            '''
        )
        metrics, _, _ = AstAnalyzer().analyze_source(source)
        # 槽位：a、b、返回值；仅 b 有注解
        self.assertAlmostEqual(metrics.annotation_coverage, 100.0 / 3.0, places=2)

    def test_sloc_excludes_blank_and_comment_lines(self):
        source = "# comment\nx = 1\n\ny = 2  # inline\n"
        metrics, _, _ = AstAnalyzer().analyze_source(source, path="sample.py")
        self.assertEqual(metrics.lines, 4)
        self.assertEqual(metrics.blank_lines, 1)
        self.assertEqual(metrics.comment_lines, 1)
        self.assertEqual(metrics.sloc, 2)

    def test_halstead_and_maintainability_bounds(self):
        volume, difficulty, effort = compute_halstead("x = 1 + 2\n")
        self.assertGreater(volume, 0)
        self.assertGreater(difficulty, 0)
        self.assertGreater(effort, 0)
        self.assertEqual(compute_halstead(""), (0.0, 0.0, 0.0))
        self.assertEqual(maintainability_index(0, 0, 0), 100.0)
        high_volume = maintainability_index(100000, 5, 100)
        low_volume = maintainability_index(100, 5, 100)
        self.assertLess(high_volume, low_volume)
        self.assertTrue(0.0 <= high_volume <= 100.0)


class SmellRuleTest(unittest.TestCase):
    def test_common_smells_are_detected(self):
        source = dedent(
            '''
            import os
            from sys import *
            from typing import List


            def bad(items: List[int] = [], flag=True):
                try:
                    if flag:
                        if items:
                            if len(items) > 1:
                                if items[0]:
                                    return items[0]
                    raise ValueError()
                except:
                    return None
            '''
        )
        metrics, _, smells = AstAnalyzer().analyze_source(source, path="bad.py")
        found = rule_ids(smells)
        self.assertIn("unused_import", found)
        self.assertIn("star_import", found)
        self.assertIn("mutable_default", found)
        self.assertIn("bare_except", found)
        self.assertIn("deep_nesting", found)
        self.assertEqual(metrics.smell_count, len(smells))

    def test_broad_except_variants(self):
        source = dedent(
            '''
            def f():
                try:
                    return 1
                except Exception:
                    return 0
                try:
                    return 2
                except (ValueError, BaseException):
                    return 0
            '''
        )
        _, _, smells = AstAnalyzer().analyze_source(source)
        broad = [s for s in smells if s.rule_id == "broad_except"]
        self.assertEqual(len(broad), 2)

    def test_unused_import_ignores_all_noqa_try_and_init(self):
        source = dedent(
            '''
            from os import path
            from sys import argv
            from json import *
            import re  # noqa

            __all__ = ["path"]

            try:
                import yaml
            except ImportError:
                yaml = None
            '''
        )
        _, _, smells = AstAnalyzer().analyze_source(source, path="mod.py")
        unused = [s for s in smells if s.rule_id == "unused_import"]
        self.assertEqual([s.symbol for s in unused], ["argv"])
        self.assertEqual(len([s for s in smells if s.rule_id == "star_import"]), 1)

        # 包初始化文件中的导入视为对外 re-export
        _, _, init_smells = AstAnalyzer().analyze_source(
            "from .core import Thing\n", path="pkg/__init__.py"
        )
        self.assertNotIn("unused_import", rule_ids(init_smells))

    def test_configurable_thresholds(self):
        source = dedent(
            '''
            def f(a, b, c):
                if a:
                    for x in b:
                        if x:
                            return x
                y = 1
                z = 2
                return a
            '''
        )
        config = SmellConfig(max_complexity=1, max_function_sloc=3, max_nesting=1, max_args=2)
        _, _, smells = AstAnalyzer(config).analyze_source(source)
        found = rule_ids(smells)
        self.assertTrue({"high_complexity", "long_function", "deep_nesting", "too_many_arguments"} <= found)

    def test_todo_comment_can_be_disabled(self):
        source = "# TODO: handle retries\ndef f():\n    return 1\n"
        _, _, smells = AstAnalyzer().analyze_source(source)
        self.assertIn("todo_comment", rule_ids(smells))
        _, _, disabled = AstAnalyzer(SmellConfig(enable_todo=False)).analyze_source(source)
        self.assertNotIn("todo_comment", rule_ids(disabled))

    def test_syntax_error_is_reported_without_crashing(self):
        metrics, functions, smells = AstAnalyzer().analyze_source(
            "def broken(:\n    pass\n", path="broken.py"
        )
        self.assertIsNotNone(metrics.parse_error)
        self.assertEqual(functions, [])
        self.assertEqual(len(smells), 1)
        self.assertEqual(smells[0].rule_id, "syntax_error")
        self.assertEqual(smells[0].severity, "error")


class TreeAndSummaryTest(unittest.TestCase):
    def test_analyze_tree_respects_exclusions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pkg").mkdir()
            (root / "pkg" / "__pycache__").mkdir()
            (root / "pkg" / ".venv").mkdir()
            (root / "pkg" / "a.py").write_text("def a():\n    return 1\n", encoding="utf-8")
            (root / "pkg" / "b.py").write_text("def b():\n    return 2\n", encoding="utf-8")
            (root / "pkg" / "__pycache__" / "x.py").write_text("x = 1\n", encoding="utf-8")
            (root / "pkg" / ".venv" / "y.py").write_text("y = 1\n", encoding="utf-8")
            (root / "ignored.py").write_text("z = 1\n", encoding="utf-8")
            analysis = AstAnalyzer().analyze_tree(root, exclude=["ignored.py"])
            self.assertEqual([f.path for f in analysis.files], ["pkg/a.py", "pkg/b.py"])
            self.assertEqual(len(analysis.functions), 2)

    def test_summarize_snapshot_aggregates(self):
        source = dedent(
            '''
            def f(x):
                if x:
                    return 1
                return 0


            class C:
                """Doc."""
            '''
        )
        metrics, functions, smells = AstAnalyzer().analyze_source(source, path="m.py")
        snapshot = summarize_snapshot([metrics], functions, smells, commit_hash="abc", short_hash="abc")
        self.assertEqual(snapshot.python_files, 1)
        self.assertEqual(snapshot.sloc, metrics.sloc)
        self.assertEqual(snapshot.functions, 1)
        self.assertEqual(snapshot.classes, 1)
        self.assertAlmostEqual(snapshot.avg_complexity, 2.0)
        self.assertEqual(snapshot.max_complexity, 2)
        self.assertEqual(snapshot.smell_count, len(smells))


if __name__ == "__main__":
    unittest.main()
