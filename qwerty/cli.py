"""命令行入口：``python -m qwerty <子命令>``。"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Optional

from . import __version__
from .engine import (
    AnalysisConfig,
    AnalysisError,
    analyze_directory,
    analyze_repository,
    compare_revisions,
    persist_analysis,
)
from .git_reader import GitError, GitRepository
from .history import (
    author_statistics,
    classify_commits,
    commit_statistics,
    file_churn_statistics,
)
from .models import SEVERITY_LABELS
from .report import ReportError, generate_report, load_report_data
from .rules import RULES
from .storage import qwerty

PROG = "qwerty"


def _print_table(headers: list[str], rows: list[list], max_width: int = 48) -> None:
    def cell(value) -> str:
        text = str(value)
        if len(text) > max_width:
            text = text[: max_width - 1] + "…"
        return text

    str_rows = [[cell(v) for v in row] for row in rows]
    widths = [len(h) for h in headers]
    for row in str_rows:
        for index, value in enumerate(row):
            widths[index] = max(widths[index], len(value))
    print(" | ".join(h.ljust(widths[i]) for i, h in enumerate(headers)))
    print("-+-".join("-" * widths[i] for i in range(len(headers))))
    for row in str_rows:
        print(" | ".join(row[i].ljust(widths[i]) for i in range(len(headers))))


def _write_json(path: str | Path, payload) -> None:
    target = Path(path)
    if target.parent and not target.parent.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )


def _add_analysis_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--exclude", action="append", default=[], help="排除的路径/目录通配符，可重复")
    parser.add_argument("--max-complexity", type=int, default=10, help="圈复杂度阈值（默认 10）")
    parser.add_argument("--max-function-sloc", type=int, default=50, help="函数行数阈值（默认 50）")
    parser.add_argument("--max-nesting", type=int, default=4, help="嵌套深度阈值（默认 4）")
    parser.add_argument("--max-args", type=int, default=5, help="函数参数数量阈值（默认 5）")
    parser.add_argument("--no-todo", action="store_true", help="不检查 TODO/FIXME 注释")


def _config_from_args(args: argparse.Namespace, **extra) -> AnalysisConfig:
    return AnalysisConfig(
        exclude=list(getattr(args, "exclude", []) or []),
        max_complexity=getattr(args, "max_complexity", 10),
        max_function_sloc=getattr(args, "max_function_sloc", 50),
        max_nesting=getattr(args, "max_nesting", 4),
        max_args=getattr(args, "max_args", 5),
        enable_todo=not getattr(args, "no_todo", False),
        **extra,
    )


# ---------------------------------------------------------------------------
# 子命令实现
# ---------------------------------------------------------------------------
def cmd_analyze(args: argparse.Namespace) -> int:
    config = _config_from_args(
        args,
        max_commits=args.max_commits,
        snapshot_count=args.snapshots,
        since=args.since,
        until=args.until,
    )
    progress = None if args.quiet else (lambda message: print(f"[qwerty] {message}", file=sys.stderr))
    analysis = analyze_repository(args.repo, name=args.name, config=config, progress=progress)
    repo_id = persist_analysis(analysis, args.db)
    print(f"已分析仓库：{analysis.repo_name}（repo_id={repo_id}，数据库={args.db}）")
    print(f"提交 {len(analysis.commits)} 条，快照 {len(analysis.snapshots)} 个，热点 {len(analysis.hotspots)} 个")
    if analysis.latest_snapshot is not None:
        latest = analysis.latest_snapshot
        print(
            f"最新快照：{latest.python_files} 个 Python 文件，SLOC={latest.sloc}，"
            f"函数={latest.functions}，平均CC={latest.avg_complexity:.2f}，"
            f"MI={latest.mean_mi:.1f}，异味={latest.smell_count}"
        )
    if not args.no_report:
        out_dir = args.out or str(Path("reports") / analysis.repo_name)
        data = load_report_data(args.db, analysis.repo_name)
        paths = generate_report(data, out_dir, make_charts=not args.no_charts)
        print(f"报告已生成：{paths['markdown']}")
        print(f"HTML 报告：{paths['html']}")
        print(f"JSON 摘要：{paths['summary']}")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    with qwerty(args.db) as db:
        repos = db.list_repositories()
    if not repos:
        raise ReportError(f"数据库 {args.db} 中没有任何仓库，请先执行 analyze")
    name = args.name
    if not name:
        if len(repos) == 1:
            name = repos[0]["name"]
        else:
            names = "、".join(r["name"] for r in repos)
            raise ReportError(f"数据库中有多个仓库，请用 --name 指定（{names}）")
    data = load_report_data(args.db, name)
    out_dir = args.out or str(Path("reports") / name)
    paths = generate_report(data, out_dir, make_charts=not args.no_charts)
    print(f"报告已生成：{paths['markdown']}")
    print(f"HTML 报告：{paths['html']}")
    print(f"JSON 摘要：{paths['summary']}")
    return 0


def cmd_metrics(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    tree, dependency = analyze_directory(args.path, config)
    snapshot = tree.to_snapshot()
    print(f"路径：{args.path}")
    print(
        f"Python 文件 {snapshot.python_files} 个，总行 {snapshot.total_lines}，SLOC {snapshot.sloc}，"
        f"函数 {snapshot.functions}，类 {snapshot.classes}"
    )
    print(
        f"平均圈复杂度 {snapshot.avg_complexity:.2f}，最大 {snapshot.max_complexity}，"
        f"平均 MI {snapshot.mean_mi:.1f}，文档覆盖 {snapshot.docstring_coverage:.1f}%，"
        f"注解覆盖 {snapshot.annotation_coverage:.1f}%，异味 {snapshot.smell_count}，"
        f"解析失败 {snapshot.parse_error_count}"
    )
    top_files = sorted(tree.files, key=lambda f: (-f.sloc, f.path))[: args.top]
    if top_files:
        print()
        print(f"代码量最大的 {len(top_files)} 个文件：")
        _print_table(
            ["文件", "SLOC", "函数", "平均CC", "最大CC", "MI", "异味", "文档%", "注解%"],
            [
                [
                    f.path, f.sloc, f.functions, f"{f.complexity_avg:.2f}", f.complexity_max,
                    f"{f.maintainability_index:.1f}", f.smell_count,
                    f"{f.docstring_coverage:.0f}", f"{f.annotation_coverage:.0f}",
                ]
                for f in top_files
            ],
        )
    counter = Counter(s.rule_id for s in tree.smells)
    if tree.smells:
        print()
        print("异味分布：" + "，".join(f"{r}={c}" for r, c in counter.most_common()))
    if args.json:
        payload = {
            "path": str(Path(args.path).resolve()),
            "analyzed_at": snapshot.analyzed_at.isoformat(),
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
            "smell_distribution": dict(counter),
            "files": [fm.to_dict() for fm in tree.files],
            "complex_functions": [
                {
                    "path": fn.path,
                    "qualname": fn.qualname,
                    "lineno": fn.lineno,
                    "complexity": fn.complexity,
                    "nesting": fn.nesting,
                    "sloc": fn.sloc,
                    "args_count": fn.args_count,
                }
                for fn in sorted(tree.functions, key=lambda f: (-f.complexity, f.path, f.lineno))[:20]
            ],
            "dependency": {
                "node_count": dependency.node_count,
                "edge_count": dependency.edge_count,
                "cycle_count": dependency.cycle_count,
                "cycles": dependency.cycles,
                "fan_in": dependency.fan_in,
                "fan_out": dependency.fan_out,
                "pagerank": dependency.pagerank,
            },
            "smells": [s.to_dict() for s in tree.smells],
        }
        _write_json(args.json, payload)
        print(f"\nJSON 已写入：{args.json}")
    return 0


def cmd_smells(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    tree, _dependency = analyze_directory(args.path, config)
    smells = tree.smells
    if args.rule:
        wanted = set(args.rule)
        smells = [s for s in smells if s.rule_id in wanted]
    if args.severity:
        smells = [s for s in smells if s.severity == args.severity]
    counter = Counter(s.rule_id for s in smells)
    print(f"路径：{args.path}；检出 {len(smells)} 条问题")
    if counter:
        print("分布：" + "，".join(f"{r}={c}" for r, c in counter.most_common()))
        print()
        _print_table(
            ["位置", "规则", "级别", "说明"],
            [
                [
                    f"{s.path}:{s.line}",
                    s.rule_id,
                    SEVERITY_LABELS.get(s.severity, s.severity),
                    s.message,
                ]
                for s in smells
            ],
        )
    if args.json:
        _write_json(
            args.json,
            {
                "path": str(Path(args.path).resolve()),
                "count": len(smells),
                "by_rule": dict(counter),
                "smells": [s.to_dict() for s in smells],
            },
        )
        print(f"\nJSON 已写入：{args.json}")
    return 0


def cmd_diff(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    result = compare_revisions(args.repo, args.rev_a, args.rev_b, config)
    summary = result["summary"]
    print(f"比较 {result['rev_a'][:10]} -> {result['rev_b'][:10]}")
    print(
        f"新增文件 {summary['added']}，删除 {summary['removed']}，修改 {summary['modified']}，"
        f"未变化 {summary['unchanged']}"
    )
    print(
        f"SLOC {summary['sloc_a']} -> {summary['sloc_b']}（{summary['delta_sloc']:+d}），"
        f"函数 {summary['delta_functions']:+d}，异味 {summary['smells_a']} -> {summary['smells_b']}"
        f"（{summary['delta_smells']:+d}），平均 MI {summary['mi_a']} -> {summary['mi_b']}"
    )
    rows = [
        r
        for r in result["files"]
        if args.all or r["status"] != "unchanged"
    ]
    if rows:
        print()
        _print_table(
            ["状态", "文件", "ΔSLOC", "Δ平均CC", "Δ异味", "ΔMI"],
            [
                [
                    r["status"],
                    r["path"],
                    f"{r['delta_sloc']:+d}",
                    f"{r['delta_complexity_avg']:+.2f}",
                    f"{r['delta_smells']:+d}",
                    f"{r['delta_mi']:+.1f}",
                ]
                for r in rows
            ],
        )
    else:
        print("两个版本之间没有文件变化。")
    if args.json:
        _write_json(args.json, result)
        print(f"\nJSON 已写入：{args.json}")
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    git = GitRepository(args.repo)
    commits = git.commits(
        max_count=args.max_commits if args.max_commits > 0 else None,
        since=args.since,
        until=args.until,
    )
    classify_commits(commits)
    stats = commit_statistics(commits)
    authors = author_statistics(commits)
    churn = file_churn_statistics(commits)
    first = stats["first_commit_at"].strftime("%Y-%m-%d") if stats["first_commit_at"] else "-"
    last = stats["last_commit_at"].strftime("%Y-%m-%d") if stats["last_commit_at"] else "-"
    print(f"仓库：{args.repo}")
    print(
        f"提交 {stats['total_commits']} 条（非合并 {stats['non_merge_commits']}），"
        f"修复 {stats['fix_commits']} 条（{stats['fix_ratio']:.1f}%），"
        f"贡献者 {stats['author_count']} 人，时间 {first} ~ {last}"
    )
    print(f"新增 {stats['insertions']} 行，删除 {stats['deletions']} 行，churn {stats['churn']}")
    print()
    print("提交类型分布：")
    for category, count in sorted(stats["categories"].items(), key=lambda kv: -kv[1]):
        print(f"  {category:<8} {count:>5}")
    print()
    print(f"提交最多的 {min(args.top, len(authors))} 位作者：")
    _print_table(
        ["作者", "提交数", "修复数", "新增行", "删除行"],
        [[a["author"], a["commits"], a["fixes"], a["insertions"], a["deletions"]] for a in authors[: args.top]],
    )
    if churn:
        print()
        top_churn = sorted(churn.values(), key=lambda x: (-x["churn"], x["path"]))[: args.top]
        print(f"改动量最大的 {len(top_churn)} 个文件：")
        _print_table(
            ["文件", "churn", "修改次数", "修复触及", "新增", "删除"],
            [[c["path"], c["churn"], c["commits"], c["fix_touches"], c["added"], c["deleted"]] for c in top_churn],
        )
    if args.json:
        payload = dict(stats)
        payload["authors"] = authors
        payload["top_churn"] = sorted(churn.values(), key=lambda x: (-x["churn"], x["path"]))[: args.top]
        _write_json(args.json, payload)
        print(f"\nJSON 已写入：{args.json}")
    return 0


def cmd_repos(args: argparse.Namespace) -> int:
    with qwerty(args.db) as db:
        repos = db.list_repositories()
    if not repos:
        print(f"数据库 {args.db} 中还没有分析记录。")
        return 0
    _print_table(
        ["id", "名称", "提交数", "HEAD", "分析时间", "路径"],
        [
            [
                r["id"],
                r["name"],
                r["commit_count"],
                (r["head_hash"] or "")[:8],
                (r["analyzed_at"] or "")[:19].replace("T", " "),
                r["path"],
            ]
            for r in repos
        ],
    )
    return 0


def cmd_init_db(args: argparse.Namespace) -> int:
    with qwerty(args.db) as db:  # 构造时自动建表
        db.list_repositories()
    print(f"已初始化数据库：{args.db}")
    return 0


# ---------------------------------------------------------------------------
# 解析器
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="qwerty-analyzer：基于 AST 与 Git 历史的 Python 开源项目演化分析工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"qwerty-analyzer {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("analyze", help="分析 Git 仓库的历史与代码演化并生成报告")
    p.add_argument("repo", help="本地 Git 仓库路径")
    p.add_argument("--db", default="qwerty.db", help="SQLite 数据库路径（默认 qwerty.db）")
    p.add_argument("--name", help="仓库名称（默认取目录名）")
    p.add_argument("--out", help="报告输出目录（默认 reports/<name>）")
    p.add_argument("--no-report", action="store_true", help="只写入数据库，不生成报告")
    p.add_argument("--no-charts", action="store_true", help="不生成图表")
    p.add_argument("--max-commits", type=int, default=5000, help="最多读取的提交数（默认 5000）")
    p.add_argument("--snapshots", type=int, default=8, help="抽样的历史快照数量（默认 8）")
    p.add_argument("--since", help="只分析该日期之后的提交（git 日期格式）")
    p.add_argument("--until", help="只分析该日期之前的提交")
    p.add_argument("--quiet", action="store_true", help="不输出进度信息")
    _add_analysis_options(p)
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("report", help="根据数据库中的分析结果重新生成报告")
    p.add_argument("--db", default="qwerty.db")
    p.add_argument("--name", help="仓库名称（数据库中只有一个仓库时可省略）")
    p.add_argument("--out", help="报告输出目录（默认 reports/<name>）")
    p.add_argument("--no-charts", action="store_true")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("metrics", help="分析目录或单个文件的静态度量")
    p.add_argument("path", help="目录或 Python 文件路径")
    p.add_argument("--json", help="把结果写入 JSON 文件")
    p.add_argument("--top", type=int, default=10, help="展示文件数量（默认 10）")
    _add_analysis_options(p)
    p.set_defaults(func=cmd_metrics)

    p = sub.add_parser("smells", help="检测目录或文件中的代码异味")
    p.add_argument("path")
    p.add_argument("--rule", action="append", help="只显示指定规则，可重复")
    p.add_argument("--severity", choices=["info", "warning", "error"], help="只显示指定级别")
    p.add_argument("--json", help="把结果写入 JSON 文件")
    _add_analysis_options(p)
    p.set_defaults(func=cmd_smells)

    p = sub.add_parser("diff", help="比较 Git 仓库中两个提交的代码度量")
    p.add_argument("repo")
    p.add_argument("rev_a", help="基准版本（提交、标签或分支）")
    p.add_argument("rev_b", help="对比版本")
    p.add_argument("--json", help="把结果写入 JSON 文件")
    p.add_argument("--all", action="store_true", help="同时显示未变化的文件")
    _add_analysis_options(p)
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser("history", help="读取并统计 Git 提交历史（不进行 AST 分析）")
    p.add_argument("repo")
    p.add_argument("--max-commits", type=int, default=5000)
    p.add_argument("--since")
    p.add_argument("--until")
    p.add_argument("--top", type=int, default=10)
    p.add_argument("--json", help="把结果写入 JSON 文件")
    p.set_defaults(func=cmd_history)

    p = sub.add_parser("repos", help="列出数据库中的仓库")
    p.add_argument("--db", default="qwerty.db")
    p.set_defaults(func=cmd_repos)

    p = sub.add_parser("init-db", help="初始化 qwerty 数据库")
    p.add_argument("--db", default="qwerty.db")
    p.set_defaults(func=cmd_init_db)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except (AnalysisError, GitError, ReportError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("已取消", file=sys.stderr)
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
