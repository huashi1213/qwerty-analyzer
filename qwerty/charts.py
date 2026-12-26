"""使用 Matplotlib 生成分析报告图表（无界面 Agg 后端）。"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Optional

import matplotlib

matplotlib.use("Agg")  # 必须在 pyplot 导入前设置，保证服务器/无桌面环境可用
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import rcParams  # noqa: E402

from .models import DependencyReport, Hotspot, Smell, SnapshotMetrics  # noqa: E402

rcParams["font.family"] = "DejaVu Sans"
rcParams["axes.unicode_minus"] = False

_COLORS = ["#3B6EA5", "#D97757", "#5B8C5A", "#8E6C9A", "#C9A227", "#4F8FA8"]


def _save(fig, out_path: Path) -> str:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return str(out_path)


def plot_commit_activity(monthly: list[dict], out_path: str | Path) -> Optional[str]:
    if not monthly:
        return None
    months = [m["month"] for m in monthly]
    commits = [m["commits"] for m in monthly]
    fixes = [m["fixes"] for m in monthly]
    additions = [m["additions"] for m in monthly]

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6), sharex=True)
    x = range(len(months))
    ax1.bar([i - 0.2 for i in x], commits, width=0.4, label="All commits", color=_COLORS[0])
    ax1.bar([i + 0.2 for i in x], fixes, width=0.4, label="Fix commits", color=_COLORS[1])
    ax1.set_ylabel("Commits")
    ax1.set_title("Monthly commit activity")
    ax1.legend(loc="upper right", fontsize=8)
    ax1.grid(axis="y", alpha=0.25)

    ax2.plot(list(x), additions, marker="o", markersize=3, color=_COLORS[2], label="Added lines")
    ax2.set_ylabel("Added lines")
    ax2.set_title("Monthly code additions")
    ax2.grid(alpha=0.25)
    ax2.legend(loc="upper right", fontsize=8)
    step = max(1, len(months) // 12)
    ax2.set_xticks(list(x)[::step])
    ax2.set_xticklabels(months[::step], rotation=45, ha="right", fontsize=8)
    return _save(fig, Path(out_path))


def plot_evolution(snapshots: list[SnapshotMetrics], out_path: str | Path) -> Optional[str]:
    if not snapshots:
        return None
    labels = [
        (s.authored_at.strftime("%Y-%m-%d") if s.authored_at else s.short_hash or f"#{i + 1}")
        for i, s in enumerate(snapshots)
    ]
    x = list(range(len(snapshots)))
    fig, axes = plt.subplots(2, 2, figsize=(12, 8))

    ax = axes[0][0]
    ax.plot(x, [s.sloc for s in snapshots], marker="o", markersize=3, color=_COLORS[0], label="SLOC")
    ax.plot(x, [s.total_lines for s in snapshots], marker="s", markersize=3, color=_COLORS[5], label="Total lines")
    ax.set_title("Code size evolution")
    ax.set_ylabel("Lines")
    ax.grid(alpha=0.25)
    ax.legend(fontsize=8)

    ax = axes[0][1]
    ax.plot(x, [s.avg_complexity for s in snapshots], marker="o", markersize=3, color=_COLORS[1], label="Average CC")
    ax.plot(x, [s.max_complexity for s in snapshots], marker="s", markersize=3, color=_COLORS[3], label="Max CC")
    ax.set_title("Cyclomatic complexity evolution")
    ax.set_ylabel("Complexity")
    ax.grid(alpha=0.25)
    ax.legend(fontsize=8)

    ax = axes[1][0]
    ax.plot(x, [s.mean_mi for s in snapshots], marker="o", markersize=3, color=_COLORS[2])
    ax.set_title("Maintainability index evolution")
    ax.set_ylabel("MI (0-100)")
    ax.set_ylim(0, 100)
    ax.grid(alpha=0.25)

    ax = axes[1][1]
    ax.plot(x, [s.docstring_coverage for s in snapshots], marker="o", markersize=3, color=_COLORS[4], label="Docstring coverage")
    ax.plot(x, [s.annotation_coverage for s in snapshots], marker="s", markersize=3, color=_COLORS[5], label="Annotation coverage")
    ax.set_title("Documentation and typing coverage")
    ax.set_ylabel("Percent")
    ax.set_ylim(0, 100)
    ax.grid(alpha=0.25)
    ax.legend(fontsize=8)

    step = max(1, len(labels) // 8)
    for ax in axes[1]:
        ax.set_xticks(x[::step])
        ax.set_xticklabels(labels[::step], rotation=30, ha="right", fontsize=8)
    return _save(fig, Path(out_path))


def plot_smell_distribution(smells: list[Smell], out_path: str | Path) -> Optional[str]:
    if not smells:
        return None
    counter = Counter(s.rule_id for s in smells)
    items = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    labels = [k for k, _ in items][::-1]
    values = [v for _, v in items][::-1]
    fig, ax = plt.subplots(figsize=(9, max(3.5, 0.42 * len(items) + 1.5)))
    bars = ax.barh(labels, values, color=_COLORS[0])
    for bar, value in zip(bars, values):
        ax.text(bar.get_width() + max(values) * 0.01, bar.get_y() + bar.get_height() / 2,
                str(value), va="center", fontsize=8)
    ax.set_title("Code smell distribution (latest snapshot)")
    ax.set_xlabel("Count")
    ax.grid(axis="x", alpha=0.25)
    return _save(fig, Path(out_path))


def plot_hotspots(hotspots: list[Hotspot], out_path: str | Path, top_n: int = 12) -> Optional[str]:
    if not hotspots:
        return None
    top = hotspots[:top_n][::-1]
    labels = [h.path for h in top]
    values = [h.risk_score for h in top]
    fig, ax = plt.subplots(figsize=(10, max(3.5, 0.42 * len(top) + 1.5)))
    bars = ax.barh(labels, values, color=_COLORS[1])
    for bar, value in zip(bars, values):
        ax.text(bar.get_width() + max(values) * 0.01, bar.get_y() + bar.get_height() / 2,
                f"{value:.1f}", va="center", fontsize=8)
    ax.set_title("Top hotspot files by risk score")
    ax.set_xlabel("Risk score (0-100)")
    ax.grid(axis="x", alpha=0.25)
    return _save(fig, Path(out_path))


def plot_dependency_graph(dependency: DependencyReport, out_path: str | Path) -> Optional[str]:
    if not dependency or dependency.node_count == 0 or dependency.edge_count == 0:
        return None
    if dependency.node_count > 40:
        return None
    try:
        import networkx as nx
    except Exception:
        return None
    graph = nx.DiGraph()
    graph.add_nodes_from(dependency.nodes)
    graph.add_edges_from(dependency.edges)
    fig, ax = plt.subplots(figsize=(10, 7))
    pos = nx.spring_layout(graph, seed=42, k=1.2)
    fan_in = dependency.fan_in or {}
    max_fan = max(fan_in.values(), default=1) or 1
    node_colors = ["#D97757" if fan_in.get(n, 0) >= max(1, max_fan * 0.6) else "#3B6EA5" for n in graph.nodes()]
    nx.draw_networkx_edges(graph, pos, ax=ax, arrows=True, arrowstyle="-|>", arrowsize=10,
                           edge_color="#9AA5B1", width=1.0, connectionstyle="arc3,rad=0.08")
    nx.draw_networkx_nodes(graph, pos, ax=ax, node_color=node_colors, node_size=900,
                           edgecolors="white", linewidths=1.2)
    labels = {n: (n.split(".")[-1] or n) for n in graph.nodes()}
    nx.draw_networkx_labels(graph, pos, labels=labels, ax=ax, font_size=8, font_color="white")
    ax.set_title("Module dependency graph (latest snapshot)")
    ax.axis("off")
    return _save(fig, Path(out_path))
