#!/usr/bin/env python3
"""运行全部实验并写出可复现的结果摘要。

实验包含三部分：
1. 演示仓库 mini_ledger 的完整历史演化分析（生成报告与图表）；
2. 三个真实开源库（click / jinja2 / flask，取自当前 Python 环境）的静态分析；
3. 本工具自身源码的自举分析。

结果写入 ``examples/experiment_summary.json``。
"""
from __future__ import annotations

import importlib.util
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwerty.engine import AnalysisConfig, analyze_directory, analyze_repository, persist_analysis  # noqa: E402
from qwerty.report import build_summary, generate_report, load_report_data  # noqa: E402
from make_demo_repo import build as build_demo_repo  # noqa: E402


def analyze_package(name: str, path: Path) -> dict:
    start = time.perf_counter()
    tree, dependency = analyze_directory(path)
    elapsed = time.perf_counter() - start
    snapshot = tree.to_snapshot()
    top_functions = sorted(
        tree.functions, key=lambda fn: (-fn.complexity, fn.path, fn.lineno)
    )[:5]
    return {
        "package": name,
        "path": "qwerty" if name == "qwerty" else f"site-packages/{name}",
        "elapsed_seconds": round(elapsed, 3),
        "summary": {
            "python_files": snapshot.python_files,
            "total_lines": snapshot.total_lines,
            "sloc": snapshot.sloc,
            "functions": snapshot.functions,
            "classes": snapshot.classes,
            "avg_complexity": round(snapshot.avg_complexity, 4),
            "max_complexity": snapshot.max_complexity,
            "mean_mi": round(snapshot.mean_mi, 4),
            "docstring_coverage": round(snapshot.docstring_coverage, 4),
            "annotation_coverage": round(snapshot.annotation_coverage, 4),
            "smell_count": snapshot.smell_count,
            "parse_error_count": snapshot.parse_error_count,
        },
        "smell_distribution": dict(Counter(s.rule_id for s in tree.smells)),
        "top_complex_functions": [
            {
                "path": fn.path,
                "qualname": fn.qualname,
                "lineno": fn.lineno,
                "complexity": fn.complexity,
                "nesting": fn.nesting,
                "sloc": fn.sloc,
            }
            for fn in top_functions
        ],
        "dependency": {
            "node_count": dependency.node_count,
            "edge_count": dependency.edge_count,
            "cycle_count": dependency.cycle_count,
        },
    }


def main() -> None:
    demo_repo = ROOT / "examples" / "demo_repo"
    if not (demo_repo / ".git").exists():
        build_demo_repo(demo_repo, force=True)

    timings: dict[str, float] = {}

    # 1. 演示仓库
    start = time.perf_counter()
    analysis = analyze_repository(
        demo_repo, name="mini_ledger", config=AnalysisConfig(snapshot_count=8)
    )
    timings["demo_analyze_seconds"] = round(time.perf_counter() - start, 3)
    start = time.perf_counter()
    persist_analysis(analysis, ROOT / "examples" / "qwerty_demo.db")
    data = load_report_data(ROOT / "examples" / "qwerty_demo.db", "mini_ledger")
    paths = generate_report(
        data, ROOT / "examples" / "reports" / "mini_ledger", make_charts=True
    )
    timings["demo_report_seconds"] = round(time.perf_counter() - start, 3)

    summary = build_summary(data)
    demo_result = {
        "repo_name": "mini_ledger",
        "commits": summary["stats"]["total_commits"],
        "fix_commits": summary["stats"]["fix_commits"],
        "fix_ratio": round(summary["stats"]["fix_ratio"], 2),
        "contributors": summary["stats"]["author_count"],
        "categories": summary["stats"]["categories"],
        "latest_snapshot": summary["latest_snapshot"],
        "snapshots": summary["snapshots"],
        "smell_distribution": summary["smell_distribution"],
        "hotspots": summary["hotspots"][:10],
        "dependency": summary["dependency"],
        "report_paths": {
            "markdown": "examples/reports/mini_ledger/report.md",
            "html": "examples/reports/mini_ledger/report.html",
            "summary": "examples/reports/mini_ledger/summary.json",
            "assets": "examples/reports/mini_ledger/assets",
            "charts": paths["charts"],
        },
    }

    # 2. 真实开源项目
    packages = {}
    for name in ("click", "jinja2", "flask"):
        spec = importlib.util.find_spec(name)
        if spec is None or not spec.origin:
            continue
        packages[name] = analyze_package(name, Path(spec.origin).parent)

    # 3. 自举分析
    self_result = analyze_package("qwerty", ROOT / "qwerty")

    payload = {
        "demo_repository": demo_result,
        "real_projects": packages,
        "self_analysis": self_result,
        "timings": timings,
    }
    output = ROOT / "examples" / "experiment_summary.json"
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    print(f"demo: {demo_result['commits']} commits, {len(demo_result['snapshots'])} snapshots")
    for name, item in packages.items():
        s = item["summary"]
        print(
            f"{name:<8} files={s['python_files']:<3} sloc={s['sloc']:<6} "
            f"avgCC={s['avg_complexity']:<6} MI={s['mean_mi']:<6} smells={s['smell_count']:<4} "
            f"time={item['elapsed_seconds']}s"
        )
    s = self_result["summary"]
    print(
        f"qwerty   files={s['python_files']:<3} sloc={s['sloc']:<6} "
        f"avgCC={s['avg_complexity']:<6} MI={s['mean_mi']:<6} smells={s['smell_count']:<4} "
        f"time={self_result['elapsed_seconds']}s"
    )
    print(f"summary written to {output}")


if __name__ == "__main__":
    main()
