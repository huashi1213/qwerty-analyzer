"""分析过程中使用的数据模型（全部为纯数据类，不依赖数据库）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


# 提交类型及其中文名称，供报告与命令行展示使用
CATEGORY_LABELS = {
    "feat": "新功能",
    "fix": "缺陷修复",
    "docs": "文档",
    "refactor": "重构",
    "perf": "性能优化",
    "test": "测试",
    "chore": "构建/杂务",
    "style": "代码格式",
    "build": "构建",
    "ci": "持续集成",
    "revert": "回滚",
    "merge": "合并",
    "other": "其他",
}

SEVERITY_LABELS = {
    "info": "提示",
    "warning": "警告",
    "error": "错误",
}


@dataclass
class FileChange:
    """一次提交中对单个文件的增删行统计。"""

    path: str
    added: int = 0
    deleted: int = 0
    binary: bool = False

    @property
    def churn(self) -> int:
        return 0 if self.binary else self.added + self.deleted


@dataclass
class CommitInfo:
    """一条 Git 提交记录及其变更统计。"""

    hash: str
    short_hash: str
    author: str
    email: str
    date: datetime
    subject: str
    body: str = ""
    parents: list[str] = field(default_factory=list)
    files: list[FileChange] = field(default_factory=list)
    category: str = "other"
    is_fix: bool = False
    is_merge: bool = False

    @property
    def files_changed(self) -> int:
        return len(self.files)

    @property
    def insertions(self) -> int:
        return sum(f.added for f in self.files if not f.binary)

    @property
    def deletions(self) -> int:
        return sum(f.deleted for f in self.files if not f.binary)

    @property
    def churn(self) -> int:
        return self.insertions + self.deletions

    @property
    def message(self) -> str:
        return f"{self.subject}\n{self.body}".strip()

    def to_dict(self) -> dict:
        return {
            "hash": self.hash,
            "short_hash": self.short_hash,
            "author": self.author,
            "email": self.email,
            "date": self.date.isoformat(),
            "subject": self.subject,
            "body": self.body,
            "parents": self.parents,
            "files": [
                {
                    "path": f.path,
                    "added": f.added,
                    "deleted": f.deleted,
                    "binary": f.binary,
                }
                for f in self.files
            ],
            "category": self.category,
            "is_fix": self.is_fix,
            "is_merge": self.is_merge,
            "files_changed": self.files_changed,
            "insertions": self.insertions,
            "deletions": self.deletions,
        }


@dataclass
class ImportRecord:
    """一条 import 语句的简化表示，供依赖图构建使用。"""

    module: str
    names: list[str] = field(default_factory=list)
    level: int = 0
    lineno: int = 1
    is_from: bool = False


@dataclass
class FunctionMetrics:
    """函数/方法级别的度量。"""

    name: str
    qualname: str
    lineno: int
    end_lineno: int
    sloc: int
    complexity: int
    nesting: int
    args_count: int
    has_docstring: bool = False
    has_return_annotation: bool = False
    class_name: Optional[str] = None
    path: str = ""


@dataclass
class FileMetrics:
    """单个 Python 源文件的静态度量。"""

    path: str
    lines: int = 0
    sloc: int = 0
    blank_lines: int = 0
    comment_lines: int = 0
    functions: int = 0
    classes: int = 0
    complexity_total: int = 0
    complexity_avg: float = 0.0
    complexity_max: int = 0
    halstead_volume: float = 0.0
    halstead_difficulty: float = 0.0
    halstead_effort: float = 0.0
    maintainability_index: float = 100.0
    docstring_coverage: float = 0.0
    annotation_coverage: float = 0.0
    smell_count: int = 0
    parse_error: Optional[str] = None
    imports: list[ImportRecord] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = {
            "path": self.path,
            "lines": self.lines,
            "sloc": self.sloc,
            "blank_lines": self.blank_lines,
            "comment_lines": self.comment_lines,
            "functions": self.functions,
            "classes": self.classes,
            "complexity_total": self.complexity_total,
            "complexity_avg": self.complexity_avg,
            "complexity_max": self.complexity_max,
            "halstead_volume": self.halstead_volume,
            "halstead_difficulty": self.halstead_difficulty,
            "halstead_effort": self.halstead_effort,
            "maintainability_index": self.maintainability_index,
            "docstring_coverage": self.docstring_coverage,
            "annotation_coverage": self.annotation_coverage,
            "smell_count": self.smell_count,
            "parse_error": self.parse_error,
        }
        return data


@dataclass
class Smell:
    """一条代码异味（或语法错误）告警。"""

    rule_id: str
    severity: str
    path: str
    line: int
    message: str
    column: int = 0
    symbol: str = ""

    def to_dict(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity,
            "path": self.path,
            "line": self.line,
            "column": self.column,
            "symbol": self.symbol,
            "message": self.message,
        }


@dataclass
class SnapshotMetrics:
    """某一历史提交（或工作目录）上整个项目的聚合度量。"""

    commit_hash: str
    short_hash: str
    authored_at: Optional[datetime]
    analyzed_at: datetime
    python_files: int = 0
    total_lines: int = 0
    sloc: int = 0
    functions: int = 0
    classes: int = 0
    avg_complexity: float = 0.0
    max_complexity: int = 0
    mean_mi: float = 100.0
    docstring_coverage: float = 0.0
    annotation_coverage: float = 0.0
    smell_count: int = 0
    parse_error_count: int = 0
    total_halstead_volume: float = 0.0
    file_metrics: list[FileMetrics] = field(default_factory=list)
    function_metrics: list[FunctionMetrics] = field(default_factory=list)
    smells: list[Smell] = field(default_factory=list)
    id: Optional[int] = None


@dataclass
class Hotspot:
    """热点文件风险评分结果。"""

    path: str
    churn: int
    commits: int
    fix_touches: int
    complexity_max: int
    complexity_avg: float
    sloc: int
    risk_score: float = 0.0

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "churn": self.churn,
            "commits": self.commits,
            "fix_touches": self.fix_touches,
            "complexity_max": self.complexity_max,
            "complexity_avg": self.complexity_avg,
            "sloc": self.sloc,
            "risk_score": self.risk_score,
        }


@dataclass
class DependencyReport:
    """模块依赖图分析结果。"""

    nodes: list[str] = field(default_factory=list)
    edges: list[tuple[str, str]] = field(default_factory=list)
    fan_in: dict[str, int] = field(default_factory=dict)
    fan_out: dict[str, int] = field(default_factory=dict)
    cycles: list[list[str]] = field(default_factory=list)
    pagerank: dict[str, float] = field(default_factory=dict)
    snapshot_hash: str = ""

    @property
    def node_count(self) -> int:
        return len(self.nodes)

    @property
    def edge_count(self) -> int:
        return len(self.edges)

    @property
    def cycle_count(self) -> int:
        return len(self.cycles)

    def to_dict(self) -> dict:
        return {
            "nodes": self.nodes,
            "edges": [list(e) for e in self.edges],
            "fan_in": self.fan_in,
            "fan_out": self.fan_out,
            "cycles": self.cycles,
            "pagerank": self.pagerank,
        }
