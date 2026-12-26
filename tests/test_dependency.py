import unittest

from qwerty.ast_analyzer import AstAnalyzer
from qwerty.dependency import analyze_dependencies, module_name


class ModuleNameTest(unittest.TestCase):
    def test_module_names(self):
        self.assertEqual(module_name("pkg/__init__.py"), "pkg")
        self.assertEqual(module_name("pkg/sub/__init__.py"), "pkg.sub")
        self.assertEqual(module_name("pkg/a/b.py"), "pkg.a.b")
        self.assertEqual(module_name("single.py"), "single")


class DependencyGraphTest(unittest.TestCase):
    def setUp(self):
        analyzer = AstAnalyzer()
        sources = {
            "pkg/__init__.py": "from .core import Thing\n",
            "pkg/core.py": "from .utils import helper\nimport os\n\nclass Thing:\n    pass\n",
            "pkg/utils.py": "from .core import Thing\n\ndef helper():\n    return Thing()\n",
            "pkg/cli.py": "from .core import Thing\nfrom .missing import absent\n",
            "pkg/sub/mod.py": "from ..utils import helper\n",
        }
        self.files = [
            analyzer.analyze_source(source, path=path)[0] for path, source in sources.items()
        ]
        self.report = analyze_dependencies(self.files)

    def test_nodes_and_edges(self):
        self.assertIn("pkg.core", self.report.nodes)
        self.assertIn("pkg.utils", self.report.nodes)
        self.assertIn(("pkg", "pkg.core"), self.report.edges)
        self.assertIn(("pkg.core", "pkg.utils"), self.report.edges)
        self.assertIn(("pkg.utils", "pkg.core"), self.report.edges)
        self.assertIn(("pkg.cli", "pkg.core"), self.report.edges)
        self.assertIn(("pkg.sub.mod", "pkg.utils"), self.report.edges)
        # 外部模块 os 与不存在的相对模块不应产生边
        self.assertFalse(any("os" == node for node in self.report.nodes))
        self.assertFalse(any(target == "pkg.missing" for _, target in self.report.edges))

    def test_fan_in_fan_out(self):
        self.assertGreaterEqual(self.report.fan_in["pkg.core"], 3)
        self.assertGreaterEqual(self.report.fan_out["pkg.cli"], 1)
        self.assertEqual(self.report.node_count, len(self.report.nodes))
        self.assertEqual(self.report.edge_count, len(self.report.edges))

    def test_cycle_detection(self):
        self.assertEqual(self.report.cycle_count, 1)
        cycle = self.report.cycles[0]
        self.assertEqual(cycle[0], "pkg.core")
        self.assertEqual(set(cycle), {"pkg.core", "pkg.utils"})

    def test_pagerank_is_computed(self):
        self.assertEqual(set(self.report.pagerank), set(self.report.nodes))
        self.assertAlmostEqual(sum(self.report.pagerank.values()), 1.0, places=3)
        self.assertGreater(self.report.pagerank["pkg.core"], self.report.pagerank["pkg.cli"])

    def test_empty_input(self):
        report = analyze_dependencies([])
        self.assertEqual(report.node_count, 0)
        self.assertEqual(report.edge_count, 0)
        self.assertEqual(report.cycle_count, 0)


if __name__ == "__main__":
    unittest.main()
