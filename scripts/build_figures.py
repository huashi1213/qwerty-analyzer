#!/usr/bin/env python3
"""生成大作业文档所需的架构图、流程图、ER 图与实验对比图。"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FIG_DIR = ROOT / "docs" / "figures"
FIG_DIR.mkdir(parents=True, exist_ok=True)

# 优先使用 Windows 自带中文字体，保证图中中文正常显示
_FONT_PATH = None
for candidate in (
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
):
    if Path(candidate).exists():
        _FONT_PATH = candidate
        break
FONT = font_manager.FontProperties(fname=_FONT_PATH) if _FONT_PATH else font_manager.FontProperties()
if _FONT_PATH:
    plt.rcParams["font.family"] = FONT.get_name()
plt.rcParams["axes.unicode_minus"] = False

COLORS = {
    "blue": "#DCE9F5",
    "blue_edge": "#3B6EA5",
    "orange": "#FBE3D6",
    "orange_edge": "#C05A2A",
    "green": "#DDEFE0",
    "green_edge": "#3F7D4A",
    "purple": "#EDE4F3",
    "purple_edge": "#7B5A96",
    "gray": "#EEF0F3",
    "gray_edge": "#6B7280",
    "yellow": "#FBF3D5",
    "yellow_edge": "#A58A1F",
}
TEXT = "#1F2937"


def new_canvas(width=13, height=8):
    fig, ax = plt.subplots(figsize=(width, height))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    return fig, ax


def box(ax, x, y, w, h, text, fill, edge, fontsize=10, bold=False, align="center"):
    patch = FancyBboxPatch(
        (x - w / 2, y - h / 2), w, h,
        boxstyle="round,pad=0.25,rounding_size=1.2",
        linewidth=1.4, edgecolor=edge, facecolor=fill, zorder=2,
    )
    ax.add_patch(patch)
    ax.text(
        x, y, text, ha=align, va="center", fontsize=fontsize,
        fontproperties=FONT, color=TEXT, zorder=3,
        fontweight="bold" if bold else "normal", linespacing=1.45,
    )
    return patch


def arrow(ax, x1, y1, x2, y2, label=None, style="-|>", color="#4B5563", lw=1.6, dashed=False, label_dy=3.0):
    ax.annotate(
        "", xy=(x2, y2), xytext=(x1, y1),
        arrowprops=dict(
            arrowstyle=style, color=color, lw=lw,
            linestyle="--" if dashed else "-",
            shrinkA=0, shrinkB=0,
        ),
        zorder=1,
    )
    if label:
        ax.text(
            (x1 + x2) / 2, (y1 + y2) / 2 + label_dy, label,
            ha="center", va="bottom", fontsize=8.5, fontproperties=FONT, color=color,
        )


def make_architecture():
    fig, ax = new_canvas(13.5, 8.2)
    box(ax, 50, 91, 72, 9,
        "命令行层  cli.py\nanalyze  |  report  |  metrics  |  smells  |  diff  |  history  |  repos  |  init-db",
        COLORS["blue"], COLORS["blue_edge"], 10, True)
    box(ax, 50, 73, 72, 9,
        "分析引擎层  engine.py\nAnalysisConfig · select_snapshot_commits · analyze_repository · compare_revisions",
        COLORS["orange"], COLORS["orange_edge"], 10, True)

    analysis_boxes = [
        (13, "Git 读取\ngit_reader.py\nGitRepository\nlog/numstat/archive", COLORS["green"], COLORS["green_edge"]),
        (37.5, "AST 静态分析\nast_analyzer.py\nAstAnalyzer\n度量 · 复杂度 · 异味", COLORS["green"], COLORS["green_edge"]),
        (62, "历史统计\nhistory.py\n提交分类 · 月度统计\nchurn · 热点风险", COLORS["green"], COLORS["green_edge"]),
        (86, "依赖分析\ndependency.py\nimport 解析\nNetworkX 图分析", COLORS["green"], COLORS["green_edge"]),
    ]
    for x, text, fill, edge in analysis_boxes:
        box(ax, x, 51, 21.5, 14, text, fill, edge, 8.8)

    box(ax, 34, 28, 48, 10,
        "持久化层  storage.py\nclass qwerty  →  qwerty.db（SQLite，10 张 qwerty_* 表）",
        COLORS["purple"], COLORS["purple_edge"], 9.5, True)
    box(ax, 80, 28, 32, 11,
        "报告与可视化\nreport.py · charts.py\nMarkdown / HTML / summary.json\nMatplotlib 图表",
        COLORS["yellow"], COLORS["yellow_edge"], 9)
    box(ax, 80, 9, 32, 8,
        "输出产物\nreport.md · report.html\nsummary.json · assets/*.png",
        COLORS["gray"], COLORS["gray_edge"], 8.8)

    arrow(ax, 50, 86.5, 50, 77.6)
    for x, _, _, _ in analysis_boxes:
        arrow(ax, 50, 68.5, x, 58.2)
    for x, _, _, _ in analysis_boxes:
        arrow(ax, x, 44.0, 34, 33.2)
    arrow(ax, 58.0, 28, 64.0, 28, label="读取分析结果", label_dy=-8.5)
    arrow(ax, 80, 22.4, 80, 13.2)
    ax.text(
        50, 2.5,
        "注：metrics / smells / history / diff 等子命令可直接调用对应分析器，不强制经过 engine 与数据库。",
        ha="center", fontsize=8.5, fontproperties=FONT, color="#4B5563",
    )
    ax.set_title("qwerty-analyzer 系统总体架构", fontsize=15, fontproperties=FONT, pad=8, fontweight="bold")
    fig.savefig(FIG_DIR / "fig_architecture.png", dpi=170, bbox_inches="tight")
    plt.close(fig)


def make_flow():
    fig, ax = new_canvas(14, 8.6)
    steps = [
        # (x, y, text, fill key)
        (12, 82, "1. 输入本地 Git 仓库\n校验 rev-parse", "blue"),
        (37, 82, "2. git log --numstat\n解析提交与逐文件增删行", "blue"),
        (62, 82, "3. 提交分类与统计\nfix 占比 / 月度 / 作者", "blue"),
        (87, 82, "4. 均匀抽样历史快照\n首提交 + HEAD", "orange"),
        (87, 55, "5. git archive 导出\nPython 文件树", "green"),
        (62, 55, "6. AST 逐文件分析\n度量 + 异味 + 函数指标", "green"),
        (37, 55, "7. 聚合快照指标\nSLOC / CC / MI / 覆盖率", "green"),
        (12, 55, "8. 最新快照依赖图\nfan-in/out · 环 · PageRank", "green"),
        (12, 28, "9. 热点评分\nchurn + CC + fix_touches", "purple"),
        (37, 28, "10. 写入 qwerty.db\n事务 + 级联删除", "purple"),
        (62, 28, "11. 生成报告与图表\nMarkdown → HTML", "yellow"),
        (87, 28, "12. 查看产物\n报告 / summary.json", "gray"),
    ]
    fills = {
        "blue": (COLORS["blue"], COLORS["blue_edge"]),
        "orange": (COLORS["orange"], COLORS["orange_edge"]),
        "green": (COLORS["green"], COLORS["green_edge"]),
        "purple": (COLORS["purple"], COLORS["purple_edge"]),
        "yellow": (COLORS["yellow"], COLORS["yellow_edge"]),
        "gray": (COLORS["gray"], COLORS["gray_edge"]),
    }
    for x, y, text, key in steps:
        fill, edge = fills[key]
        box(ax, x, y, 22, 13, text, fill, edge, 8.8)

    # 第一行从左到右
    for i in range(3):
        arrow(ax, steps[i][0] + 11.3, 82, steps[i + 1][0] - 11.3, 82)
    # 第一行末尾到第二行末尾
    arrow(ax, 87, 75.2, 87, 61.8)
    # 第二行从右到左
    for i in range(4, 7):
        arrow(ax, steps[i][0] - 11.3, 55, steps[i + 1][0] + 11.3, 55)
    # 第二行开头到第三行开头
    arrow(ax, 12, 48.2, 12, 34.8)
    # 第三行从左到右
    for i in range(8, 11):
        arrow(ax, steps[i][0] + 11.3, 28, steps[i + 1][0] - 11.3, 28)

    ax.set_title("qwerty-analyzer 核心分析流程", fontsize=15, fontproperties=FONT, pad=10, fontweight="bold")
    fig.savefig(FIG_DIR / "fig_flow.png", dpi=170, bbox_inches="tight")
    plt.close(fig)


def make_er():
    fig, ax = new_canvas(15, 9.2)
    box(ax, 50, 91, 50, 12,
        "qwerty_repositories\nid PK · name UNIQUE · path · url · head_hash\nanalyzed_at · commit_count · first_commit_at · last_commit_at",
        COLORS["blue"], COLORS["blue_edge"], 8.4)
    box(ax, 16, 69, 28, 16,
        "qwerty_commits\nid PK · repo_id FK\nhash · short_hash · author · email\nauthored_at · subject · body\ncategory · is_fix · is_merge\nfiles_changed · insertions · deletions",
        COLORS["green"], COLORS["green_edge"], 7.6)
    box(ax, 16, 45, 28, 11,
        "qwerty_commit_files\nid PK · repo_id FK\ncommit_hash · path\nadded · deleted · binary",
        COLORS["green"], COLORS["green_edge"], 7.8)
    box(ax, 50, 68, 30, 19,
        "qwerty_snapshots\nid PK · repo_id FK · commit_hash\nshort_hash · authored_at · analyzed_at\npython_files · total_lines · sloc\nfunctions · classes\navg_complexity · max_complexity · mean_mi\ndocstring_coverage · annotation_coverage\nsmell_count · parse_error_count\nhalstead_volume",
        COLORS["orange"], COLORS["orange_edge"], 7.5)
    box(ax, 50, 42, 30, 13,
        "qwerty_file_metrics\nid PK · snapshot_id FK · path\nlines · sloc · functions · classes\ncomplexity_avg/max · MI\nhalstead_* · docstring/annotation\nsmell_count · parse_error",
        COLORS["yellow"], COLORS["yellow_edge"], 7.6)
    box(ax, 86, 68, 26, 15,
        "qwerty_function_metrics\nid PK · snapshot_id FK\npath · qualname · lineno\nsloc · complexity · nesting\nargs_count · has_docstring\nhas_return_annotation",
        COLORS["yellow"], COLORS["yellow_edge"], 7.6)
    box(ax, 86, 42, 26, 12,
        "qwerty_smells\nid PK · snapshot_id FK\nrule_id · severity · path\nline · column · symbol · message",
        COLORS["yellow"], COLORS["yellow_edge"], 7.8)
    box(ax, 16, 20, 28, 10,
        "qwerty_dependencies\nid PK · repo_id FK\nsource_module · target_module",
        COLORS["purple"], COLORS["purple_edge"], 7.8)
    box(ax, 85, 20, 25, 10,
        "qwerty_dependency_metrics\nrepo_id PK/FK · snapshot_hash\nfan_in_json · fan_out_json\ncycles_json · pagerank_json",
        COLORS["purple"], COLORS["purple_edge"], 7.2)

    # 关系连线：repositories → commits / snapshots
    arrow(ax, 38, 85, 25, 77.5, style="-", lw=1.2)
    arrow(ax, 48, 85, 50, 78.0, style="-", lw=1.2)
    # commits → commit_files，snapshots → 三张明细表
    arrow(ax, 18, 61, 18, 50.8, style="-", lw=1.2)
    arrow(ax, 50, 58.3, 50, 48.8, style="-", lw=1.2)
    arrow(ax, 65, 64, 73, 66, style="-", lw=1.2)
    arrow(ax, 65, 61, 73, 48, style="-", lw=1.2)
    # repositories → dependencies（左侧绕行）
    ax.plot([25, 1.2, 1.2, 1.7], [84, 84, 20, 20], color="#4B5563", lw=1.2, zorder=1)
    arrow(ax, 2.4, 20, 2.0, 20, style="-", lw=1.2)
    # repositories → dependency_metrics（右侧绕行）
    ax.plot([75, 99.3, 99.3, 97.8], [84, 84, 20, 20], color="#4B5563", lw=1.2, zorder=1)
    arrow(ax, 98.6, 20, 97.6, 20, style="-", lw=1.2)

    ax.text(50, 8.5, "注：连线表示一对多关系（repositories → commits/snapshots/dependencies，snapshots → file_metrics/function_metrics/smells，commits → commit_files）；",
            ha="center", fontsize=8.2, fontproperties=FONT, color="#4B5563")
    ax.text(50, 4.5, "repositories 与 dependency_metrics 为一对一。所有表以 qwerty_ 为前缀，外键启用 ON DELETE CASCADE。",
            ha="center", fontsize=8.2, fontproperties=FONT, color="#4B5563")
    ax.set_title("qwerty 数据库实体关系图", fontsize=15, fontproperties=FONT, pad=10, fontweight="bold")
    fig.savefig(FIG_DIR / "fig_er.png", dpi=170, bbox_inches="tight")
    plt.close(fig)


def make_comparison():
    path = ROOT / "examples" / "experiment_summary.json"
    if not path.exists():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    projects = data.get("real_projects", {})
    names = list(projects.keys())
    if data.get("self_analysis"):
        names.append("qwerty(self)")
    summaries = []
    dists = []
    for name in names:
        item = data["self_analysis"] if name == "qwerty(self)" else projects[name]
        summaries.append(item["summary"])
        dists.append(item.get("smell_distribution", {}))

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.2))
    x = range(len(names))
    width = 0.36
    mi = [s["mean_mi"] for s in summaries]
    doc = [s["docstring_coverage"] for s in summaries]
    ax1.bar([i - width / 2 for i in x], mi, width, label="Maintainability Index", color="#3B6EA5")
    ax1.bar([i + width / 2 for i in x], doc, width, label="Docstring coverage (%)", color="#D97757")
    for i, (a, b) in enumerate(zip(mi, doc)):
        ax1.text(i - width / 2, a + 0.8, f"{a:.1f}", ha="center", fontsize=8, fontproperties=FONT)
        ax1.text(i + width / 2, b + 0.8, f"{b:.1f}", ha="center", fontsize=8, fontproperties=FONT)
    ax1.set_xticks(list(x))
    ax1.set_xticklabels(names, fontproperties=FONT)
    ax1.set_ylim(0, 72)
    ax1.set_title("Maintainability Index and docstring coverage", fontproperties=FONT, fontsize=11)
    ax1.legend(prop=FONT, fontsize=8, loc="upper right")
    ax1.grid(axis="y", alpha=0.25)

    categories = ["high_complexity", "long_function", "too_many_arguments", "broad_except", "unused_import", "other"]
    labels_zh = {
        "high_complexity": "high CC",
        "long_function": "long function",
        "too_many_arguments": "too many args",
        "broad_except": "broad except",
        "unused_import": "unused import",
        "other": "other",
    }
    palette = ["#3B6EA5", "#D97757", "#5B8C5A", "#8E6C9A", "#C9A227", "#9AA5B1"]
    bottom = [0.0] * len(names)
    for category, color in zip(categories, palette):
        values = []
        for name, dist, summary in zip(names, dists, summaries):
            if category == "other":
                count = sum(v for k, v in dist.items() if k not in categories[:-1])
            else:
                count = dist.get(category, 0)
            values.append(count * 1000.0 / summary["sloc"] if summary["sloc"] else 0)
        ax2.bar(list(x), values, bottom=bottom, label=labels_zh[category], color=color, width=0.55)
        bottom = [b + v for b, v in zip(bottom, values)]
    ax2.set_xticks(list(x))
    ax2.set_xticklabels(names, fontproperties=FONT)
    ax2.set_ylabel("Smells per 1k SLOC", fontproperties=FONT)
    ax2.set_title("Smell density by category", fontproperties=FONT, fontsize=11)
    ax2.legend(prop=FONT, fontsize=7.5, ncol=2, loc="upper right")
    ax2.grid(axis="y", alpha=0.25)

    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig_project_comparison.png", dpi=170, bbox_inches="tight")
    plt.close(fig)


def main():
    make_architecture()
    make_flow()
    make_er()
    make_comparison()
    assets = ROOT / "examples" / "reports" / "mini_ledger" / "assets"
    mapping = {
        "commit_activity.png": "fig_demo_activity.png",
        "evolution.png": "fig_demo_evolution.png",
        "smell_distribution.png": "fig_demo_smell.png",
        "hotspots.png": "fig_demo_hotspots.png",
        "dependency.png": "fig_demo_dependency.png",
    }
    for source, target in mapping.items():
        if (assets / source).exists():
            shutil.copyfile(assets / source, FIG_DIR / target)
    print(f"figures written to {FIG_DIR}")


if __name__ == "__main__":
    main()
