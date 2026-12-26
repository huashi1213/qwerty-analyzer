"""分析报告生成：Markdown、自包含 HTML、summary.json 与图表。"""
from __future__ import annotations

import base64
import html
import json
import mimetypes
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from . import charts
from .history import (
    author_statistics,
    commit_statistics,
    compute_hotspots,
    file_churn_statistics,
)
from .models import (
    CommitInfo,
    DependencyReport,
    FileMetrics,
    FunctionMetrics,
    Hotspot,
    Smell,
    SnapshotMetrics,
    CATEGORY_LABELS,
    SEVERITY_LABELS,
)
from .rules import RULES
from .storage import qwerty


class ReportError(RuntimeError):
    """报告生成失败（例如数据库中不存在指定仓库）。"""


@dataclass
class ReportData:
    repo: dict
    commits: list[CommitInfo]
    snapshots: list[SnapshotMetrics]
    file_metrics: dict[int, list[FileMetrics]]
    functions: dict[int, list[FunctionMetrics]]
    smells: dict[int, list[Smell]]
    dependency: DependencyReport
    hotspots: list[Hotspot]
    stats: dict
    authors: list[dict]
    churn_stats: dict

    @property
    def latest_snapshot(self) -> Optional[SnapshotMetrics]:
        return self.snapshots[-1] if self.snapshots else None


def load_report_data(db_path: str | Path, repo_name: str) -> ReportData:
    """从 ``qwerty`` 数据库加载生成报告所需的全部数据。"""
    with qwerty(db_path) as db:
        repo = db.get_repository(repo_name)
        if repo is None:
            raise ReportError(f"数据库中未找到仓库：{repo_name}")
        repo_id = repo["id"]
        commits = db.get_commits(repo_id)
        snapshots = db.get_snapshots(repo_id)
        file_metrics: dict[int, list[FileMetrics]] = {}
        functions: dict[int, list[FunctionMetrics]] = {}
        smells: dict[int, list[Smell]] = {}
        for snapshot in snapshots:
            assert snapshot.id is not None
            file_metrics[snapshot.id] = db.get_file_metrics(snapshot.id)
            functions[snapshot.id] = db.get_function_metrics(snapshot.id)
            smells[snapshot.id] = db.get_smells(snapshot.id)
        dependency = db.get_dependencies(repo_id)

    stats = commit_statistics(commits)
    authors = author_statistics(commits)
    churn_stats = file_churn_statistics(commits)
    latest_files = file_metrics[snapshots[-1].id] if snapshots else []
    hotspots = compute_hotspots(commits, latest_files, top_n=30)
    return ReportData(
        repo=repo,
        commits=commits,
        snapshots=snapshots,
        file_metrics=file_metrics,
        functions=functions,
        smells=smells,
        dependency=dependency,
        hotspots=hotspots,
        stats=stats,
        authors=authors,
        churn_stats=churn_stats,
    )


# ---------------------------------------------------------------------------
# Markdown 辅助
# ---------------------------------------------------------------------------
def _cell(value) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def md_table(headers: list[str], rows: list[list]) -> str:
    lines = [
        "| " + " | ".join(_cell(h) for h in headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(_cell(v) for v in row) + " |")
    return "\n".join(lines)


def _pct(value: float, digits: int = 1) -> str:
    return f"{value:.{digits}f}%"


def _num(value: float, digits: int = 2) -> str:
    return f"{value:.{digits}f}"


def _date_text(value: Optional[datetime]) -> str:
    if value is None:
        return "-"
    return value.strftime("%Y-%m-%d")


def _datetime_text(value: Optional[datetime]) -> str:
    if value is None:
        return "-"
    return value.strftime("%Y-%m-%d %H:%M")


def _baseline_snapshot(snapshots: list[SnapshotMetrics]) -> Optional[SnapshotMetrics]:
    """返回第一个包含可分析代码的快照（跳过仅含空 __init__.py 的初始化提交）。"""
    for snapshot in snapshots:
        if snapshot.functions > 0 or snapshot.sloc >= 20:
            return snapshot
    return snapshots[0] if snapshots else None


def _conclusions(data: ReportData) -> tuple[list[str], list[str]]:
    """根据指标自动生成结论与建议条目。"""
    latest = data.latest_snapshot
    findings: list[str] = []
    advice: list[str] = []
    stats = data.stats
    if latest is None:
        return ["未生成任何快照，无法给出结论。"], ["请检查仓库是否包含 Python 文件。"]

    fix_ratio = stats["fix_ratio"]
    findings.append(
        f"项目共 {stats['total_commits']} 次提交（非合并 {stats['non_merge_commits']} 次），"
        f"其中缺陷修复提交 {stats['fix_commits']} 次，修复占比 {fix_ratio:.1f}%；"
        f"累计新增 {stats['insertions']} 行、删除 {stats['deletions']} 行。"
    )
    if fix_ratio >= 40:
        findings.append("缺陷修复提交占比偏高，说明历史缺陷密度较大或维护负担较重。")
        advice.append("优先治理热点文件并补充回归测试，降低修复提交的占比。")
    elif fix_ratio >= 20:
        findings.append("缺陷修复占比处于常见区间，项目处于功能演进与缺陷修复并行的阶段。")
    else:
        findings.append("缺陷修复占比偏低，提交以功能开发或文档维护为主。")

    baseline = _baseline_snapshot(data.snapshots)
    if len(data.snapshots) >= 2 and baseline is not None:
        first, last = baseline, data.snapshots[-1]
        growth = (last.sloc - first.sloc) / first.sloc * 100 if first.sloc else 0.0
        findings.append(
            f"从首个包含可分析代码的快照（{_date_text(first.authored_at)}）到最新快照，有效代码行由 "
            f"{first.sloc} 增长到 {last.sloc}（{growth:+.1f}%），函数数由 {first.functions} "
            f"变为 {last.functions}，平均圈复杂度由 {first.avg_complexity:.2f} 变为 "
            f"{last.avg_complexity:.2f}。"
        )
        if last.avg_complexity > first.avg_complexity + 0.5:
            advice.append("平均圈复杂度呈上升趋势，建议在新增功能时同步拆分复杂函数。")

    if latest.mean_mi >= 20:
        mi_text = "处于高可维护性区间"
    elif latest.mean_mi >= 10:
        mi_text = "处于中等可维护性区间"
    else:
        mi_text = "处于低可维护性区间"
    findings.append(
        f"最新快照的平均可维护性指数为 {latest.mean_mi:.1f}（{mi_text}），"
        f"文档字符串覆盖率 {latest.docstring_coverage:.1f}%，类型注解覆盖率 "
        f"{latest.annotation_coverage:.1f}%。"
    )
    if latest.mean_mi < 20:
        advice.append("平均可维护性指数低于 20，建议针对低 MI 文件开展重构并补充文档。")
    if latest.annotation_coverage < 50:
        advice.append("类型注解覆盖率不足 50%，建议为公共 API 补充类型标注以提升可读性。")
    if latest.docstring_coverage < 50:
        advice.append("文档字符串覆盖率不足 50%，建议为公开类与函数补充 docstring。")

    if latest.max_complexity > 15:
        findings.append(f"最大圈复杂度达到 {latest.max_complexity}，存在高复杂度函数。")
        advice.append(f"优先拆分圈复杂度超过 10 的函数（当前最大 {latest.max_complexity}）。")

    latest_smells = data.smells.get(latest.id, []) if latest.id is not None else []
    if latest_smells:
        counter = Counter(s.rule_id for s in latest_smells)
        top_rules = "、".join(
            f"{RULES[r].name_zh}（{c}）" for r, c in counter.most_common(3) if r in RULES
        )
        findings.append(f"最新快照共检出 {len(latest_smells)} 条代码异味，主要类型为：{top_rules}。")
        if counter.get("bare_except", 0) or counter.get("broad_except", 0):
            advice.append("消除裸 except 与过宽异常捕获，明确需要处理的异常类型。")
        if counter.get("mutable_default", 0):
            advice.append("修复可变默认参数，改用 None 哨兵并在函数体内初始化。")
        if counter.get("unused_import", 0) or counter.get("star_import", 0):
            advice.append("清理未使用的导入与通配符导入，借助静态检查工具保持依赖整洁。")
    else:
        findings.append("最新快照未检出代码异味。")

    if data.hotspots:
        top = data.hotspots[0]
        findings.append(
            f"热点风险评分最高的是 {top.path}（风险 {top.risk_score:.1f}，churn {top.churn}，"
            f"修复触及 {top.fix_touches} 次，最大复杂度 {top.complexity_max}）。"
        )
        advice.append(
            "对风险指数排名前 5 的文件增加代码评审与测试覆盖，优先降低其复杂度与改动频率。"
        )

    if data.dependency.cycle_count:
        findings.append(
            f"模块依赖图包含 {data.dependency.node_count} 个模块、{data.dependency.edge_count} 条依赖边，"
            f"发现 {data.dependency.cycle_count} 个长度不超过 6 的循环依赖。"
        )
        advice.append("拆分循环依赖：抽取公共接口或下移共享类型，保持模块依赖单向。")
    elif data.dependency.node_count:
        findings.append(
            f"模块依赖图包含 {data.dependency.node_count} 个模块、{data.dependency.edge_count} 条依赖边，"
            "未发现长度不超过 6 的循环依赖。"
        )

    if not advice:
        advice.append("整体指标处于健康区间，建议保持当前开发与评审流程。")
    return findings, advice


def build_markdown(data: ReportData, chart_paths: dict[str, Optional[str]]) -> str:
    repo = data.repo
    stats = data.stats
    snapshots = data.snapshots
    latest = data.latest_snapshot
    out: list[str] = []

    out.append(f"# 开源项目演化分析报告：{repo['name']}")
    out.append("")
    out.append(f"> 报告生成时间：{_datetime_text(data.snapshots[-1].analyzed_at if snapshots else None)}  ")
    out.append(f"> 分析工具：qwerty-analyzer（基于 AST 与 Git 历史的 Python 项目演化分析工具）")
    out.append("")

    # 1 概览
    out.append("## 1. 项目概览")
    out.append("")
    period = "-"
    if stats["first_commit_at"] and stats["last_commit_at"]:
        days = (stats["last_commit_at"] - stats["first_commit_at"]).days
        period = f"{_date_text(stats['first_commit_at'])} ~ {_date_text(stats['last_commit_at'])}（{days} 天）"
    overview_rows = [
        ["仓库名称", repo["name"]],
        ["本地路径", repo["path"]],
        ["远程地址", repo.get("url") or "-"],
        ["HEAD 提交", (repo.get("head_hash") or "-")[:12]],
        ["分析时间", repo.get("analyzed_at", "-")[:19].replace("T", " ")],
        ["提交总数", stats["total_commits"]],
        ["非合并提交数", stats["non_merge_commits"]],
        ["贡献者数量", stats["author_count"]],
        ["活跃时间跨度", period],
        ["分析快照数", len(snapshots)],
    ]
    out.append(md_table(["项目", "值"], overview_rows))
    out.append("")

    if latest is not None:
        out.append("最新快照的总体度量如下：")
        out.append("")
        latest_rows = [
            ["Python 文件数", latest.python_files],
            ["物理总行数", latest.total_lines],
            ["有效代码行（SLOC）", latest.sloc],
            ["函数/方法数", latest.functions],
            ["类数量", latest.classes],
            ["平均圈复杂度", _num(latest.avg_complexity)],
            ["最大圈复杂度", latest.max_complexity],
            ["平均可维护性指数（MI）", _num(latest.mean_mi, 1)],
            ["文档字符串覆盖率", _pct(latest.docstring_coverage)],
            ["类型注解覆盖率", _pct(latest.annotation_coverage)],
            ["代码异味数量", latest.smell_count],
            ["解析失败文件数", latest.parse_error_count],
        ]
        out.append(md_table(["指标", "数值"], latest_rows))
        out.append("")

    # 2 历史
    out.append("## 2. 提交历史分析")
    out.append("")
    out.append(
        f"- 提交总数：**{stats['total_commits']}**（其中合并提交 {stats['merge_commits']} 次，"
        f"参与统计的非合并提交 {stats['non_merge_commits']} 次）"
    )
    out.append(
        f"- 缺陷修复提交：**{stats['fix_commits']}** 次，修复占比 **{stats['fix_ratio']:.1f}%**"
    )
    out.append(
        f"- 代码变动：新增 {stats['insertions']} 行，删除 {stats['deletions']} 行，"
        f"总 churn 为 {stats['churn']} 行"
    )
    out.append(f"- 贡献者：{stats['author_count']} 人；活跃时间跨度：{period}")
    out.append("")

    out.append("### 2.1 提交类型分布")
    out.append("")
    category_rows = []
    non_merge = stats["non_merge_commits"] or 1
    category_order = [
        "feat", "fix", "docs", "refactor", "perf", "test", "chore", "style",
        "build", "ci", "revert", "other",
    ]
    for key in category_order:
        count = stats["categories"].get(key, 0)
        if count:
            category_rows.append(
                [CATEGORY_LABELS.get(key, key), key, count, _pct(count * 100.0 / non_merge)]
            )
    if category_rows:
        out.append(md_table(["类别", "标识", "提交数", "占比"], category_rows))
    else:
        out.append("暂无提交分类数据。")
    out.append("")

    out.append("### 2.2 月度提交活跃度")
    out.append("")
    monthly = stats["monthly"]
    if monthly:
        shown = monthly[-24:]
        if len(monthly) > len(shown):
            out.append(f"仅展示最近 {len(shown)} 个月（共 {len(monthly)} 个月）。")
            out.append("")
        month_rows = []
        for m in shown:
            ratio = (m["fixes"] / m["commits"] * 100.0) if m["commits"] else 0.0
            month_rows.append(
                [m["month"], m["commits"], m["fixes"], _pct(ratio),
                 m["additions"], m["deletions"], m["churn"]]
            )
        out.append(md_table(["月份", "提交数", "修复数", "修复占比", "新增行", "删除行", "churn"], month_rows))
    else:
        out.append("暂无月度数据。")
    out.append("")
    if chart_paths.get("activity"):
        out.append(f"![图 2-1 月度提交活跃度与代码新增趋势]({chart_paths['activity']})")
        out.append("")

    out.append("### 2.3 贡献者统计（按提交数）")
    out.append("")
    if data.authors:
        author_rows = []
        for a in data.authors[:10]:
            author_rows.append(
                [a["author"], a["commits"], a["fixes"], a["insertions"], a["deletions"],
                 _date_text(a["first"]), _date_text(a["last"])]
            )
        out.append(md_table(["作者", "提交数", "修复提交", "新增行", "删除行", "首次提交", "最近提交"], author_rows))
    else:
        out.append("暂无作者数据。")
    out.append("")

    # 3 演化
    out.append("## 3. 代码演化趋势")
    out.append("")
    if snapshots:
        snap_rows = []
        for index, s in enumerate(snapshots, start=1):
            snap_rows.append(
                [index, _date_text(s.authored_at), s.short_hash, s.python_files, s.sloc,
                 s.functions, _num(s.avg_complexity), s.max_complexity, _num(s.mean_mi, 1),
                 _pct(s.docstring_coverage), _pct(s.annotation_coverage), s.smell_count]
            )
        out.append(md_table(
            ["#", "日期", "提交", "文件", "SLOC", "函数", "平均CC", "最大CC", "MI", "文档覆盖", "注解覆盖", "异味"],
            snap_rows,
        ))
        out.append("")
        if len(snapshots) >= 2:
            first, last = _baseline_snapshot(snapshots), snapshots[-1]
            assert first is not None
            delta_sloc = last.sloc - first.sloc
            growth = (delta_sloc / first.sloc * 100.0) if first.sloc else 0.0
            out.append(f"**趋势摘要（以 {_date_text(first.authored_at)} 首个含代码快照为基准）：**")
            out.append("")
            out.append(f"- 有效代码行：{first.sloc} → {last.sloc}（{delta_sloc:+d}，{growth:+.1f}%）")
            out.append(f"- 函数数量：{first.functions} → {last.functions}（{last.functions - first.functions:+d}）")
            out.append(f"- 平均圈复杂度：{first.avg_complexity:.2f} → {last.avg_complexity:.2f}（{last.avg_complexity - first.avg_complexity:+.2f}）")
            out.append(f"- 最大圈复杂度：{first.max_complexity} → {last.max_complexity}（{last.max_complexity - first.max_complexity:+d}）")
            out.append(f"- 平均 MI：{first.mean_mi:.1f} → {last.mean_mi:.1f}（{last.mean_mi - first.mean_mi:+.1f}）")
            out.append(f"- 文档字符串覆盖率：{first.docstring_coverage:.1f}% → {last.docstring_coverage:.1f}%")
            out.append(f"- 类型注解覆盖率：{first.annotation_coverage:.1f}% → {last.annotation_coverage:.1f}%")
            out.append(f"- 代码异味数量：{first.smell_count} → {last.smell_count}（{last.smell_count - first.smell_count:+d}）")
            out.append("")
    else:
        out.append("暂无快照数据。")
        out.append("")
    if chart_paths.get("evolution"):
        out.append(f"![图 3-1 代码规模、复杂度、可维护性与文档覆盖率演化]({chart_paths['evolution']})")
        out.append("")

    # 4 异味
    out.append("## 4. 代码异味分析")
    out.append("")
    if latest is not None and latest.id is not None:
        latest_smells = data.smells.get(latest.id, [])
        latest_files = data.file_metrics.get(latest.id, [])
        if latest_smells:
            counter = Counter(s.rule_id for s in latest_smells)
            smell_rows = []
            for rule_id, count in counter.most_common():
                definition = RULES.get(rule_id)
                smell_rows.append(
                    [
                        rule_id,
                        definition.name_zh if definition else "-",
                        SEVERITY_LABELS.get(definition.severity, definition.severity) if definition else "-",
                        count,
                        _pct(count * 100.0 / len(latest_smells)),
                    ]
                )
            out.append(md_table(["规则", "名称", "级别", "数量", "占比"], smell_rows))
            out.append("")
            if chart_paths.get("smells"):
                out.append(f"![图 4-1 代码异味规则分布]({chart_paths['smells']})")
                out.append("")

            ranked_files = sorted(
                [f for f in latest_files if f.smell_count > 0],
                key=lambda f: (-f.smell_count, -f.sloc, f.path),
            )[:10]
            if ranked_files:
                out.append("### 4.1 异味最多的文件（Top 10）")
                out.append("")
                out.append(md_table(
                    ["文件", "异味数", "SLOC", "函数数", "最大CC", "MI"],
                    [
                        [f.path, f.smell_count, f.sloc, f.functions, f.complexity_max, _num(f.maintainability_index, 1)]
                        for f in ranked_files
                    ],
                ))
                out.append("")

            out.append("### 4.2 异味明细（Top 30）")
            out.append("")
            severity_rank = {"error": 0, "warning": 1, "info": 2}
            detailed = sorted(
                latest_smells,
                key=lambda s: (severity_rank.get(s.severity, 9), s.path, s.line, s.rule_id),
            )[:30]
            out.append(md_table(
                ["位置", "规则", "级别", "说明"],
                [
                    [f"{s.path}:{s.line}", s.rule_id, SEVERITY_LABELS.get(s.severity, s.severity), s.message]
                    for s in detailed
                ],
            ))
            if len(latest_smells) > len(detailed):
                out.append("")
                out.append(f"注：仅展示前 {len(detailed)} 条，完整列表共 {len(latest_smells)} 条，见数据库 `qwerty_smells` 表。")
            out.append("")
        else:
            out.append("最新快照未检出代码异味。")
            out.append("")

        failed = [f for f in latest_files if f.parse_error]
        if failed:
            out.append("### 4.3 解析失败文件")
            out.append("")
            out.append(md_table(["文件", "错误信息"], [[f.path, f.parse_error] for f in failed]))
            out.append("")
    else:
        out.append("暂无快照数据。")
        out.append("")

    # 5 热点
    out.append("## 5. 热点文件与风险")
    out.append("")
    out.append(
        "热点风险指数综合三个维度：文件历史改动量（churn，权重 0.5）、最新快照中的最大圈复杂度"
        "（权重 0.3）以及缺陷修复提交触及次数（权重 0.2）。各维度先按候选文件的最大值归一化到 "
        "0~1，再线性加权并乘以 100，得到 0~100 的风险评分。"
    )
    out.append("")
    if data.hotspots:
        hotspot_rows = [
            [h.path, h.churn, h.commits, h.fix_touches, h.complexity_max, h.sloc, _num(h.risk_score, 1)]
            for h in data.hotspots[:15]
        ]
        out.append(md_table(
            ["文件", "churn", "提交次数", "修复触及", "最大CC", "SLOC", "风险指数"],
            hotspot_rows,
        ))
        out.append("")
        if chart_paths.get("hotspots"):
            out.append(f"![图 5-1 热点文件风险指数]({chart_paths['hotspots']})")
            out.append("")
    else:
        out.append("暂无热点文件数据（仓库可能没有 Python 文件改动记录）。")
        out.append("")

    # 6 依赖
    out.append("## 6. 模块依赖分析")
    out.append("")
    dep = data.dependency
    if dep.node_count:
        out.append(
            f"最新快照中识别出 **{dep.node_count}** 个 Python 模块、**{dep.edge_count}** 条内部依赖边，"
            f"长度为 2~6 的循环依赖 **{dep.cycle_count}** 个。"
        )
        out.append("")
        top_in = sorted(dep.fan_in.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        top_out = sorted(dep.fan_out.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        out.append(md_table(
            ["被依赖最多（fan-in）", "入度", "依赖最多（fan-out）", "出度"],
            [
                [top_in[i][0] if i < len(top_in) else "", top_in[i][1] if i < len(top_in) else "",
                 top_out[i][0] if i < len(top_out) else "", top_out[i][1] if i < len(top_out) else ""]
                for i in range(max(len(top_in), len(top_out)))
            ],
        ))
        out.append("")
        if dep.pagerank:
            top_pr = sorted(dep.pagerank.items(), key=lambda kv: -kv[1])[:10]
            out.append(md_table(
                ["模块（PageRank Top 10）", "PageRank"],
                [[name, f"{value:.4f}"] for name, value in top_pr],
            ))
            out.append("")
        if dep.cycles:
            out.append("### 6.1 循环依赖")
            out.append("")
            cycle_rows = [[" → ".join(cycle + [cycle[0]])] for cycle in dep.cycles[:12]]
            out.append(md_table(["循环路径"], cycle_rows))
            if dep.cycle_count > 12:
                out.append("")
                out.append(f"注：仅展示前 12 个，共发现 {dep.cycle_count} 个。")
            out.append("")
        if chart_paths.get("dependency"):
            out.append(f"![图 6-1 模块依赖图]({chart_paths['dependency']})")
            out.append("")
    else:
        out.append("未解析到项目内部模块依赖（可能所有 import 均指向标准库或第三方库）。")
        out.append("")

    # 7 结论
    findings, advice = _conclusions(data)
    out.append("## 7. 结论与建议")
    out.append("")
    out.append("### 7.1 主要发现")
    out.append("")
    for item in findings:
        out.append(f"- {item}")
    out.append("")
    out.append("### 7.2 改进建议")
    out.append("")
    for item in advice:
        out.append(f"- {item}")
    out.append("")

    # 附录
    out.append("## 附录：分析口径说明")
    out.append("")
    out.append("- **SLOC**：物理行数减去空行和以 `#` 开头的整行注释；多行字符串（含文档字符串）计为代码行。")
    out.append("- **圈复杂度（CC）**：函数基线为 1，每个 if/for/while/except/条件表达式（IfExp）、布尔运算的额外操作数、推导式 if、match case 各加 1；嵌套函数单独计算。")
    out.append("- **嵌套深度**：函数体内 if/for/while/with/try/match 的最大嵌套层数，elif 链不重复计深。")
    out.append("- **Halstead 体积**：基于 tokenize 统计运算符与操作数，`V = N × log2(n)`。")
    out.append("- **可维护性指数**：`MI = max(0, (171 − 5.2·ln(V) − 0.23·CC_avg − 16.2·ln(SLOC)) × 100 / 171)`；参考 Radon 分级：≥20 为高、10~20 为中、<10 为低。")
    out.append("- **修复提交**：优先识别 `fix:` 等 Conventional Commits 前缀；否则根据修复类中英文关键词判定；合并提交不计入修复占比。")
    out.append("- **快照抽样**：在非合并提交中按时间均匀抽样，且始终包含最早提交与 HEAD。")
    out.append("- **热点风险**：`100 × (0.5·norm(churn) + 0.3·norm(CC_max) + 0.2·norm(fix_touches))`。")
    out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Markdown → HTML（自包含，图片内嵌为 data URI）
# ---------------------------------------------------------------------------
def _inline(text: str) -> str:
    escaped = html.escape(text)
    codes: list[str] = []

    def stash(match: re.Match) -> str:
        codes.append(match.group(1))
        return f"\x00{len(codes) - 1}\x00"

    escaped = re.sub(r"`([^`]+)`", stash, escaped)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    for index, code in enumerate(codes):
        escaped = escaped.replace(f"\x00{index}\x00", f"<code>{code}</code>")
    return escaped


def _split_table_row(line: str) -> list[str]:
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    cells = re.split(r"(?<!\\)\|", text)
    return [c.strip().replace("\\|", "|") for c in cells]


def _embed_image(src: str, base_dir: Optional[Path]) -> str:
    if src.startswith(("http://", "https://", "data:")) or base_dir is None:
        return src
    path = (base_dir / src).resolve()
    if not path.is_file():
        return src
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def markdown_to_html(md: str, base_dir: Optional[str | Path] = None) -> str:
    """把本工具生成的 Markdown 子集转换为自包含 HTML。"""
    base = Path(base_dir) if base_dir is not None else None
    lines = md.splitlines()
    body: list[str] = []
    i = 0
    paragraph: list[str] = []
    list_items: list[str] = []
    list_kind = ""

    def flush_paragraph() -> None:
        nonlocal paragraph
        if paragraph:
            body.append("<p>" + "<br>\n".join(_inline(line) for line in paragraph) + "</p>")
            paragraph = []

    def flush_list() -> None:
        nonlocal list_items, list_kind
        if list_items:
            tag = "ol" if list_kind == "ol" else "ul"
            body.append(f"<{tag}>" + "".join(f"<li>{_inline(item)}</li>" for item in list_items) + f"</{tag}>")
            list_items = []
            list_kind = ""

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if stripped.startswith("```"):
            flush_paragraph()
            flush_list()
            code_lines = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            body.append("<pre><code>" + html.escape("\n".join(code_lines)) + "</code></pre>")
            i += 1
            continue

        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            flush_paragraph()
            flush_list()
            level = len(heading.group(1))
            body.append(f"<h{level}>{_inline(heading.group(2))}</h{level}>")
            i += 1
            continue

        if stripped.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:\-|]+\|?$", lines[i + 1].strip()):
            flush_paragraph()
            flush_list()
            header = _split_table_row(lines[i])
            i += 2  # 跳过表头行与分隔行
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_split_table_row(lines[i]))
                i += 1
            table_html = ["<table><thead><tr>"]
            table_html.extend(f"<th>{_inline(cell)}</th>" for cell in header)
            table_html.append("</tr></thead><tbody>")
            for row in rows:
                table_html.append("<tr>" + "".join(f"<td>{_inline(cell)}</td>" for cell in row) + "</tr>")
            table_html.append("</tbody></table>")
            body.append("".join(table_html))
            continue

        image = re.match(r"^!\[(.*?)\]\((.*?)\)\s*$", stripped)
        if image:
            flush_paragraph()
            flush_list()
            alt, src = image.group(1), image.group(2)
            embedded = _embed_image(src, base)
            body.append(
                f'<figure><img src="{html.escape(embedded, quote=True)}" alt="{html.escape(alt, quote=True)}">'
                f"<figcaption>{html.escape(alt)}</figcaption></figure>"
            )
            i += 1
            continue

        if not stripped:
            flush_paragraph()
            flush_list()
            i += 1
            continue

        if re.match(r"^---+$", stripped):
            flush_paragraph()
            flush_list()
            body.append("<hr>")
            i += 1
            continue

        quote = re.match(r"^>\s?(.*)$", stripped)
        if quote:
            flush_paragraph()
            flush_list()
            body.append(f"<blockquote>{_inline(quote.group(1))}</blockquote>")
            i += 1
            continue

        bullet = re.match(r"^[-*]\s+(.*)$", stripped)
        ordered = re.match(r"^\d+\.\s+(.*)$", stripped)
        if bullet or ordered:
            flush_paragraph()
            kind = "ol" if ordered else "ul"
            if list_kind and list_kind != kind:
                flush_list()
            list_kind = kind
            list_items.append((ordered or bullet).group(1))
            i += 1
            continue

        paragraph.append(stripped)
        i += 1

    flush_paragraph()
    flush_list()

    title = "qwerty 分析报告"
    if lines and lines[0].startswith("# "):
        title = lines[0][2:].strip()
    css = """
body{font-family:"Microsoft YaHei","Segoe UI",Arial,sans-serif;max-width:1080px;margin:0 auto;
padding:32px 40px;line-height:1.7;color:#24292f;background:#fff;}
h1{font-size:28px;border-bottom:3px solid #3B6EA5;padding-bottom:10px;color:#1f3b5b;}
h2{font-size:21px;border-left:5px solid #3B6EA5;padding-left:10px;margin-top:34px;color:#1f3b5b;}
h3{font-size:17px;margin-top:24px;color:#2c4f73;}
table{border-collapse:collapse;width:100%;margin:12px 0 20px;font-size:14px;}
th,td{border:1px solid #d0d7de;padding:6px 9px;text-align:left;vertical-align:top;}
th{background:#eef3f8;font-weight:600;}
tr:nth-child(even) td{background:#fafbfc;}
code{background:#f2f4f7;padding:1px 5px;border-radius:3px;font-family:Consolas,monospace;font-size:90%;}
pre{background:#f6f8fa;padding:12px 14px;border-radius:6px;overflow:auto;}
blockquote{margin:8px 0;padding:6px 14px;color:#57606a;border-left:4px solid #d0d7de;background:#f9fafb;}
figure{margin:18px 0;text-align:center;}
figure img{max-width:100%;border:1px solid #e1e4e8;border-radius:4px;}
figcaption{color:#57606a;font-size:13px;margin-top:6px;}
"""
    return (
        "<!DOCTYPE html>\n<html lang=\"zh-CN\">\n<head>\n<meta charset=\"utf-8\">\n"
        f"<title>{html.escape(title)}</title>\n<style>{css}</style>\n</head>\n<body>\n"
        + "\n".join(body)
        + "\n</body>\n</html>\n"
    )


# ---------------------------------------------------------------------------
# summary.json
# ---------------------------------------------------------------------------
def _json_safe(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    return value


def build_summary(data: ReportData) -> dict:
    latest = data.latest_snapshot
    latest_smells = data.smells.get(latest.id, []) if latest is not None and latest.id is not None else []
    return _json_safe(
        {
            "repository": data.repo,
            "stats": data.stats,
            "latest_snapshot": {
                "commit": latest.commit_hash if latest else "",
                "short_hash": latest.short_hash if latest else "",
                "sloc": latest.sloc if latest else 0,
                "functions": latest.functions if latest else 0,
                "classes": latest.classes if latest else 0,
                "avg_complexity": latest.avg_complexity if latest else 0.0,
                "max_complexity": latest.max_complexity if latest else 0,
                "mean_mi": latest.mean_mi if latest else 0.0,
                "docstring_coverage": latest.docstring_coverage if latest else 0.0,
                "annotation_coverage": latest.annotation_coverage if latest else 0.0,
                "smell_count": latest.smell_count if latest else 0,
            },
            "snapshots": [
                {
                    "id": s.id,
                    "commit": s.commit_hash,
                    "short_hash": s.short_hash,
                    "authored_at": s.authored_at,
                    "python_files": s.python_files,
                    "total_lines": s.total_lines,
                    "sloc": s.sloc,
                    "functions": s.functions,
                    "classes": s.classes,
                    "avg_complexity": s.avg_complexity,
                    "max_complexity": s.max_complexity,
                    "mean_mi": s.mean_mi,
                    "docstring_coverage": s.docstring_coverage,
                    "annotation_coverage": s.annotation_coverage,
                    "smell_count": s.smell_count,
                }
                for s in data.snapshots
            ],
            "smell_distribution": dict(Counter(s.rule_id for s in latest_smells)),
            "hotspots": [h.to_dict() for h in data.hotspots[:20]],
            "dependency": {
                "node_count": data.dependency.node_count,
                "edge_count": data.dependency.edge_count,
                "cycle_count": data.dependency.cycle_count,
                "cycles": data.dependency.cycles[:20],
            },
        }
    )


def generate_report(
    data: ReportData,
    out_dir: str | Path,
    make_charts: bool = True,
) -> dict:
    """生成 Markdown、HTML、summary.json 及图表，返回各产物路径。"""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    assets = out / "assets"
    chart_paths: dict[str, Optional[str]] = {}

    if make_charts:
        assets.mkdir(parents=True, exist_ok=True)
        generated = {
            "activity": charts.plot_commit_activity(
                data.stats["monthly"], assets / "commit_activity.png"
            ),
            "evolution": charts.plot_evolution(data.snapshots, assets / "evolution.png"),
        }
        latest = data.latest_snapshot
        latest_smells = (
            data.smells.get(latest.id, [])
            if latest is not None and latest.id is not None
            else []
        )
        generated["smells"] = charts.plot_smell_distribution(
            latest_smells, assets / "smell_distribution.png"
        )
        generated["hotspots"] = charts.plot_hotspots(
            data.hotspots, assets / "hotspots.png"
        )
        generated["dependency"] = charts.plot_dependency_graph(
            data.dependency, assets / "dependency.png"
        )
        for key, path in generated.items():
            if path:
                chart_paths[key] = f"assets/{Path(path).name}"
            else:
                chart_paths[key] = None
    else:
        for key in ("activity", "evolution", "smells", "hotspots", "dependency"):
            chart_paths[key] = None

    markdown = build_markdown(data, chart_paths)
    md_path = out / "report.md"
    md_path.write_text(markdown, encoding="utf-8")

    html_path = out / "report.html"
    html_path.write_text(markdown_to_html(markdown, base_dir=out), encoding="utf-8")

    summary_path = out / "summary.json"
    summary_path.write_text(
        json.dumps(build_summary(data), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {
        "markdown": str(md_path),
        "html": str(html_path),
        "summary": str(summary_path),
        "assets": str(assets),
        "charts": chart_paths,
    }
