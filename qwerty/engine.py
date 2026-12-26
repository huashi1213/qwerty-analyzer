"""分析流水线：把 Git 历史读取、AST 快照分析与数据库持久化串起来。"""
from __future__ import annotations

import hashlib
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from .ast_analyzer import AstAnalyzer, TreeAnalysis
from .dependency import analyze_dependencies
from .git_reader import GitError, GitRepository
from .history import (
    author_statistics,
    classify_commits,
    commit_statistics,
    compute_hotspots,
    file_churn_statistics,
)
from .models import CommitInfo, DependencyReport, Hotspot, SnapshotMetrics
from .rules import SmellConfig
from .storage import qwerty
from .utils import to_posix, utcnow


class AnalysisError(RuntimeError):
    """分析流程无法继续时抛出（非 Git 仓库、空仓库等）。"""


@dataclass
class AnalysisConfig:
    """一次仓库分析的配置。"""

    max_commits: int = 5000
    snapshot_count: int = 8
    since: Optional[str] = None
    until: Optional[str] = None
    exclude: list[str] = field(default_factory=list)
    max_complexity: int = 10
    max_function_sloc: int = 50
    max_nesting: int = 4
    max_args: int = 5
    enable_todo: bool = True

    def smell_config(self) -> SmellConfig:
        return SmellConfig(
            max_complexity=self.max_complexity,
            max_function_sloc=self.max_function_sloc,
            max_nesting=self.max_nesting,
            max_args=self.max_args,
            enable_todo=self.enable_todo,
        )


@dataclass
class RepoAnalysis:
    """一次完整仓库分析的内存结果。"""

    repo_name: str
    repo_path: str
    repo_url: str
    head_hash: str
    commits: list[CommitInfo]
    snapshots: list[SnapshotMetrics]
    dependency: DependencyReport
    hotspots: list[Hotspot]
    stats: dict
    authors: list[dict]
    churn_stats: dict
    tags: list[dict]
    config: AnalysisConfig
    analyzed_at: datetime
    repo_id: Optional[int] = None

    @property
    def latest_snapshot(self) -> Optional[SnapshotMetrics]:
        return self.snapshots[-1] if self.snapshots else None


def select_snapshot_commits(
    commits: list[CommitInfo], count: int
) -> list[CommitInfo]:
    """从提交历史中均匀选取用于静态分析的快照提交（按时间升序）。

    仅在非合并提交中采样；始终包含最早提交与最新提交（HEAD）。
    """
    candidates = [c for c in commits if not c.is_merge]
    if not candidates:
        return []
    candidates = list(reversed(candidates))  # 由旧到新
    if count <= 0:
        return [candidates[-1]]
    n = len(candidates)
    if n <= count:
        return candidates
    if count == 1:
        return [candidates[-1]]
    indices = sorted({round(i * (n - 1) / (count - 1)) for i in range(count)})
    return [candidates[i] for i in indices]


def _display_path(path: Path) -> str:
    """优先保存相对当前工作目录的 POSIX 路径，便于报告在不同机器上复现。"""
    try:
        return to_posix(path.resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(path)


def _tree_hashes(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        result[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def analyze_repository(
    repo_path: str | Path,
    name: Optional[str] = None,
    config: Optional[AnalysisConfig] = None,
    progress: Optional[Callable[[str], None]] = None,
) -> RepoAnalysis:
    """分析一个本地 Git 仓库的完整演化过程。"""
    config = config or AnalysisConfig()
    path = Path(repo_path).resolve()
    log = progress or (lambda _msg: None)
    try:
        git = GitRepository(path)
    except GitError as exc:
        raise AnalysisError(str(exc)) from exc

    try:
        commits = git.commits(
            max_count=config.max_commits if config.max_commits > 0 else None,
            since=config.since,
            until=config.until,
        )
    except GitError as exc:
        raise AnalysisError(f"读取提交历史失败：{exc}") from exc
    if not commits:
        raise AnalysisError("仓库中没有任何提交，无法分析")
    classify_commits(commits)
    log(f"读取到 {len(commits)} 条提交")

    try:
        head_hash = git.head_hash
        url = git.remote_url
        tags = git.tags()
    except GitError:
        head_hash = commits[0].hash
        url = ""
        tags = []

    selected = select_snapshot_commits(commits, config.snapshot_count)
    log(f"将分析 {len(selected)} 个历史快照")
    analyzer = AstAnalyzer(config.smell_config())
    snapshots: list[SnapshotMetrics] = []
    dependency = DependencyReport()

    for index, commit in enumerate(selected, start=1):
        log(
            f"[{index}/{len(selected)}] 分析快照 {commit.short_hash} "
            f"{commit.date.strftime('%Y-%m-%d')} {commit.subject[:40]}"
        )
        with tempfile.TemporaryDirectory(prefix="qwerty-snap-") as tmp:
            try:
                git.export_tree(commit.hash, tmp)
            except GitError as exc:
                raise AnalysisError(f"导出快照 {commit.short_hash} 失败：{exc}") from exc
            tree = analyzer.analyze_tree(tmp, exclude=config.exclude, base_dir=tmp)
        snapshot = tree.to_snapshot(
            commit_hash=commit.hash,
            short_hash=commit.short_hash,
            authored_at=commit.date,
            analyzed_at=utcnow(),
        )
        snapshots.append(snapshot)
        if index == len(selected):
            dependency = analyze_dependencies(tree.files)
            dependency.snapshot_hash = commit.hash

    latest_files = snapshots[-1].file_metrics if snapshots else []
    hotspots = compute_hotspots(commits, latest_files)
    stats = commit_statistics(commits)
    authors = author_statistics(commits)
    churn_stats = file_churn_statistics(commits)

    return RepoAnalysis(
        repo_name=name or path.name,
        repo_path=_display_path(path),
        repo_url=url,
        head_hash=head_hash,
        commits=commits,
        snapshots=snapshots,
        dependency=dependency,
        hotspots=hotspots,
        stats=stats,
        authors=authors,
        churn_stats=churn_stats,
        tags=tags,
        config=config,
        analyzed_at=utcnow(),
    )


def persist_analysis(analysis: RepoAnalysis, db_path: str | Path = "qwerty.db") -> int:
    """把内存分析结果写入 ``qwerty`` 数据库，返回 repo_id。"""
    with qwerty(db_path) as db:
        repo_id = db.save_analysis(
            name=analysis.repo_name,
            path=analysis.repo_path,
            url=analysis.repo_url,
            head_hash=analysis.head_hash,
            commits=analysis.commits,
            snapshots=analysis.snapshots,
            dependency=analysis.dependency,
            analyzed_at=analysis.analyzed_at,
        )
    analysis.repo_id = repo_id
    return repo_id


def analyze_directory(
    path: str | Path, config: Optional[AnalysisConfig] = None
) -> tuple[TreeAnalysis, DependencyReport]:
    """分析一个普通目录或文件（不要求 Git 仓库）。"""
    config = config or AnalysisConfig()
    root = Path(path).resolve()
    if not root.exists():
        raise AnalysisError(f"路径不存在：{root}")
    analyzer = AstAnalyzer(config.smell_config())
    if root.is_file():
        tree = analyzer.analyze_file(root)
        tree.files[0].path = root.name
        dependency = analyze_dependencies(tree.files)
        return tree, dependency
    # 若目录本身是一个 Python 包，以父目录为基准，保留包名作为模块前缀
    base = root.parent if (root / "__init__.py").exists() else root
    tree = analyzer.analyze_tree(root, exclude=config.exclude, base_dir=base)
    dependency = analyze_dependencies(tree.files)
    return tree, dependency


def compare_revisions(
    repo_path: str | Path,
    rev_a: str,
    rev_b: str,
    config: Optional[AnalysisConfig] = None,
) -> dict:
    """比较两个提交（或标签/分支）之间的 Python 代码度量差异。"""
    config = config or AnalysisConfig()
    git = GitRepository(repo_path)
    config = config or AnalysisConfig()
    analyzer = AstAnalyzer(config.smell_config())

    def collect(rev: str) -> tuple[str, dict, TreeAnalysis]:
        resolved = git.resolve(rev)
        with tempfile.TemporaryDirectory(prefix="qwerty-diff-") as tmp:
            git.export_tree(resolved, tmp)
            tree = analyzer.analyze_tree(tmp, exclude=config.exclude, base_dir=tmp)
            hashes = _tree_hashes(Path(tmp))
        tree.files.sort(key=lambda f: f.path)
        return resolved, hashes, tree

    hash_a, hashes_a, tree_a = collect(rev_a)
    hash_b, hashes_b, tree_b = collect(rev_b)

    map_a = {f.path: f for f in tree_a.files}
    map_b = {f.path: f for f in tree_b.files}
    rows = []
    for path in sorted(set(map_a) | set(map_b)):
        a = map_a.get(path)
        b = map_b.get(path)
        if a is None:
            status = "added"
        elif b is None:
            status = "removed"
        elif hashes_a.get(path) != hashes_b.get(path):
            status = "modified"
        else:
            status = "unchanged"

        def value(obj, attr, default=0):
            return getattr(obj, attr) if obj is not None else default

        rows.append(
            {
                "path": path,
                "status": status,
                "sloc_a": value(a, "sloc"),
                "sloc_b": value(b, "sloc"),
                "delta_sloc": value(b, "sloc") - value(a, "sloc"),
                "functions_a": value(a, "functions"),
                "functions_b": value(b, "functions"),
                "complexity_avg_a": round(value(a, "complexity_avg"), 2),
                "complexity_avg_b": round(value(b, "complexity_avg"), 2),
                "delta_complexity_avg": round(
                    value(b, "complexity_avg") - value(a, "complexity_avg"), 2
                ),
                "complexity_max_a": value(a, "complexity_max"),
                "complexity_max_b": value(b, "complexity_max"),
                "smells_a": value(a, "smell_count"),
                "smells_b": value(b, "smell_count"),
                "delta_smells": value(b, "smell_count") - value(a, "smell_count"),
                "mi_a": round(value(a, "maintainability_index", 100.0), 2),
                "mi_b": round(value(b, "maintainability_index", 100.0), 2),
                "delta_mi": round(
                    value(b, "maintainability_index", 100.0)
                    - value(a, "maintainability_index", 100.0),
                    2,
                ),
            }
        )

    snap_a = tree_a.to_snapshot(commit_hash=hash_a)
    snap_b = tree_b.to_snapshot(commit_hash=hash_b)
    return {
        "rev_a": hash_a,
        "rev_b": hash_b,
        "files": rows,
        "summary": {
            "added": sum(1 for r in rows if r["status"] == "added"),
            "removed": sum(1 for r in rows if r["status"] == "removed"),
            "modified": sum(1 for r in rows if r["status"] == "modified"),
            "unchanged": sum(1 for r in rows if r["status"] == "unchanged"),
            "delta_sloc": snap_b.sloc - snap_a.sloc,
            "delta_functions": snap_b.functions - snap_a.functions,
            "delta_smells": snap_b.smell_count - snap_a.smell_count,
            "delta_complexity_avg": round(
                snap_b.avg_complexity - snap_a.avg_complexity, 2
            ),
            "delta_mi": round(snap_b.mean_mi - snap_a.mean_mi, 2),
            "sloc_a": snap_a.sloc,
            "sloc_b": snap_b.sloc,
            "smells_a": snap_a.smell_count,
            "smells_b": snap_b.smell_count,
            "mi_a": round(snap_a.mean_mi, 2),
            "mi_b": round(snap_b.mean_mi, 2),
        },
    }
