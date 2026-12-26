"""提交历史统计：提交分类、月度活跃度、文件变动与热点风险评分。"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime
from typing import Iterable, Optional

from .models import CommitInfo, FileMetrics, Hotspot

# Conventional Commits 前缀
_CONVENTIONAL_RE = re.compile(
    r"^\s*(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)"
    r"(?:\([^)]*\))?!?\s*:\s*",
    re.IGNORECASE,
)

_FIX_RE = re.compile(
    r"\b(fix|fixes|fixed|fixing|bug|bugfix|hotfix|error|crash|correct|corrects|"
    r"wrong|broken|fail|fails|failure|issue|regression)\b|"
    r"修复|修正|错误|缺陷|异常|问题",
    re.IGNORECASE,
)
_TEST_RE = re.compile(r"\b(tests?|testing|unittest|pytest)\b|测试", re.IGNORECASE)
_DOCS_RE = re.compile(
    r"\b(docs?|documentation|readme|docstring|typo)\b|文档|注释|说明", re.IGNORECASE
)
_REFACTOR_RE = re.compile(
    r"\b(refactor|refactoring|rename|cleanup|clean up|simplify|restructure)\b|重构|整理",
    re.IGNORECASE,
)
_PERF_RE = re.compile(
    r"\b(perf|performance|optimize|optimise|speed up)\b|性能|优化", re.IGNORECASE
)
_FEAT_RE = re.compile(
    r"\b(add|adds|added|implement|implements|support|supports|introduce|feature)\b|"
    r"新增|添加|实现|支持|功能",
    re.IGNORECASE,
)
_REVERT_RE = re.compile(r"^\s*revert\b|回滚", re.IGNORECASE)
_CHORE_RE = re.compile(
    r"\b(chore|bump|release|version|deps|dependency|dependencies|merge|update)\b|"
    r"版本|依赖|杂务",
    re.IGNORECASE,
)


def classify_commit(commit: CommitInfo) -> CommitInfo:
    """根据提交信息判定类别并标记是否为缺陷修复提交。

    优先识别 Conventional Commits 前缀（如 ``fix(parser): ...``），
    否则使用中英文关键词启发式规则。结果直接写回 ``commit`` 并返回。
    """
    if commit.is_merge:
        commit.category = "merge"
        commit.is_fix = False
        return commit

    message = commit.message
    match = _CONVENTIONAL_RE.match(commit.subject)
    if match:
        prefix = match.group(1).lower()
        commit.category = prefix
        commit.is_fix = prefix == "fix"
        return commit

    if _REVERT_RE.search(commit.subject):
        commit.category = "revert"
        commit.is_fix = False
    elif _DOCS_RE.search(message):
        commit.category = "docs"
        commit.is_fix = False
    elif _TEST_RE.search(message):
        commit.category = "test"
        commit.is_fix = False
    elif _REFACTOR_RE.search(message):
        commit.category = "refactor"
        commit.is_fix = bool(_FIX_RE.search(message))
    elif _PERF_RE.search(message):
        commit.category = "perf"
        commit.is_fix = False
    elif _FIX_RE.search(message):
        commit.category = "fix"
        commit.is_fix = True
    elif _FEAT_RE.search(message):
        commit.category = "feat"
        commit.is_fix = False
    elif _CHORE_RE.search(message):
        commit.category = "chore"
        commit.is_fix = False
    else:
        commit.category = "other"
        commit.is_fix = False
    return commit


def classify_commits(commits: Iterable[CommitInfo]) -> list[CommitInfo]:
    result = []
    for commit in commits:
        classify_commit(commit)
        result.append(commit)
    return result


def monthly_statistics(commits: Iterable[CommitInfo]) -> list[dict]:
    """按自然月统计非合并提交的活跃度。"""
    buckets: dict[str, dict] = {}
    for commit in commits:
        if commit.is_merge:
            continue
        key = commit.date.strftime("%Y-%m")
        bucket = buckets.setdefault(
            key,
            {
                "month": key,
                "commits": 0,
                "fixes": 0,
                "additions": 0,
                "deletions": 0,
                "churn": 0,
            },
        )
        bucket["commits"] += 1
        bucket["fixes"] += 1 if commit.is_fix else 0
        bucket["additions"] += commit.insertions
        bucket["deletions"] += commit.deletions
        bucket["churn"] += commit.churn
    return [buckets[key] for key in sorted(buckets)]


def commit_statistics(commits: Iterable[CommitInfo]) -> dict:
    commits = list(commits)
    non_merge = [c for c in commits if not c.is_merge]
    fixes = [c for c in non_merge if c.is_fix]
    categories = Counter(c.category for c in non_merge)
    authors = {c.author for c in commits}
    dates = [c.date for c in commits]
    monthly = monthly_statistics(non_merge)
    return {
        "total_commits": len(commits),
        "merge_commits": len(commits) - len(non_merge),
        "non_merge_commits": len(non_merge),
        "fix_commits": len(fixes),
        "fix_ratio": (len(fixes) / len(non_merge) * 100.0) if non_merge else 0.0,
        "insertions": sum(c.insertions for c in non_merge),
        "deletions": sum(c.deletions for c in non_merge),
        "churn": sum(c.churn for c in non_merge),
        "author_count": len(authors),
        "first_commit_at": min(dates) if dates else None,
        "last_commit_at": max(dates) if dates else None,
        "categories": dict(categories),
        "monthly": monthly,
    }


def author_statistics(commits: Iterable[CommitInfo]) -> list[dict]:
    """按作者聚合提交数与增删行，按提交数降序返回。"""
    stats: dict[str, dict] = {}
    for commit in commits:
        if commit.is_merge:
            continue
        key = commit.email or commit.author
        bucket = stats.setdefault(
            key,
            {
                "author": commit.author,
                "email": commit.email,
                "commits": 0,
                "fixes": 0,
                "insertions": 0,
                "deletions": 0,
                "first": commit.date,
                "last": commit.date,
            },
        )
        bucket["commits"] += 1
        bucket["fixes"] += 1 if commit.is_fix else 0
        bucket["insertions"] += commit.insertions
        bucket["deletions"] += commit.deletions
        bucket["first"] = min(bucket["first"], commit.date)
        bucket["last"] = max(bucket["last"], commit.date)
    return sorted(stats.values(), key=lambda x: (-x["commits"], x["author"]))


def file_churn_statistics(commits: Iterable[CommitInfo]) -> dict[str, dict]:
    """统计每个文件被修改的次数、增删行与修复提交触及次数。"""
    stats: dict[str, dict] = {}
    for commit in commits:
        if commit.is_merge:
            continue
        for change in commit.files:
            bucket = stats.setdefault(
                change.path,
                {
                    "path": change.path,
                    "churn": 0,
                    "commits": 0,
                    "fix_touches": 0,
                    "added": 0,
                    "deleted": 0,
                },
            )
            bucket["commits"] += 1
            bucket["churn"] += change.churn
            bucket["added"] += change.added
            bucket["deleted"] += change.deleted
            if commit.is_fix:
                bucket["fix_touches"] += 1
    return stats


def _normalize(value: float, maximum: float) -> float:
    if maximum <= 0:
        return 0.0
    return max(0.0, min(1.0, value / maximum))


def compute_hotspots(
    commits: Iterable[CommitInfo],
    latest_files: Iterable[FileMetrics],
    top_n: Optional[int] = 20,
    churn_weight: float = 0.5,
    complexity_weight: float = 0.3,
    fix_weight: float = 0.2,
) -> list[Hotspot]:
    """计算 Python 文件的热点风险指数。

    风险指数 = 100 × (w1·归一化 churn + w2·归一化最大圈复杂度 + w3·归一化修复触及次数)。
    三个分量分别刻画“改得多”“本身复杂”“修得频繁”，权重之和为 1。
    """
    metrics_by_path = {fm.path: fm for fm in latest_files}
    churn_stats = file_churn_statistics(commits)
    candidates = [
        (path, stat) for path, stat in churn_stats.items() if path.endswith(".py")
    ]
    if not candidates:
        return []

    max_churn = max(stat["churn"] for _, stat in candidates)
    max_complexity = max(
        (metrics_by_path.get(path).complexity_max for path, _ in candidates if path in metrics_by_path),
        default=0,
    )
    max_fix = max(stat["fix_touches"] for _, stat in candidates)

    hotspots: list[Hotspot] = []
    for path, stat in candidates:
        fm = metrics_by_path.get(path)
        complexity_max = fm.complexity_max if fm else 0
        complexity_avg = fm.complexity_avg if fm else 0.0
        sloc = fm.sloc if fm else 0
        score = 100.0 * (
            churn_weight * _normalize(stat["churn"], max_churn)
            + complexity_weight * _normalize(complexity_max, max_complexity)
            + fix_weight * _normalize(stat["fix_touches"], max_fix)
        )
        hotspots.append(
            Hotspot(
                path=path,
                churn=stat["churn"],
                commits=stat["commits"],
                fix_touches=stat["fix_touches"],
                complexity_max=complexity_max,
                complexity_avg=complexity_avg,
                sloc=sloc,
                risk_score=round(score, 2),
            )
        )
    hotspots.sort(key=lambda h: (-h.risk_score, -h.churn, h.path))
    return hotspots[:top_n] if top_n is not None else hotspots
