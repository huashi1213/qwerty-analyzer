"""SQLite 持久化层。

数据库名称为 **qwerty**（默认文件 ``qwerty.db``），核心数据访问类同样命名为
:class:`qwerty`。所有表均以 ``qwerty_`` 为前缀，便于在同一个库中与其他
工具共存。
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

from .models import (
    CommitInfo,
    DependencyReport,
    FileChange,
    FileMetrics,
    FunctionMetrics,
    Smell,
    SnapshotMetrics,
)

SCHEMA_VERSION = "1"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS qwerty_repositories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    path TEXT NOT NULL,
    url TEXT NOT NULL DEFAULT '',
    head_hash TEXT,
    analyzed_at TEXT NOT NULL,
    commit_count INTEGER NOT NULL DEFAULT 0,
    first_commit_at TEXT,
    last_commit_at TEXT
);

CREATE TABLE IF NOT EXISTS qwerty_commits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_id INTEGER NOT NULL REFERENCES qwerty_repositories(id) ON DELETE CASCADE,
    hash TEXT NOT NULL,
    short_hash TEXT,
    author TEXT,
    email TEXT,
    authored_at TEXT,
    subject TEXT,
    body TEXT,
    category TEXT,
    is_fix INTEGER NOT NULL DEFAULT 0,
    is_merge INTEGER NOT NULL DEFAULT 0,
    files_changed INTEGER NOT NULL DEFAULT 0,
    insertions INTEGER NOT NULL DEFAULT 0,
    deletions INTEGER NOT NULL DEFAULT 0,
    UNIQUE(repo_id, hash)
);

CREATE TABLE IF NOT EXISTS qwerty_commit_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_id INTEGER NOT NULL REFERENCES qwerty_repositories(id) ON DELETE CASCADE,
    commit_hash TEXT NOT NULL,
    path TEXT NOT NULL,
    added INTEGER NOT NULL DEFAULT 0,
    deleted INTEGER NOT NULL DEFAULT 0,
    binary INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS qwerty_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_id INTEGER NOT NULL REFERENCES qwerty_repositories(id) ON DELETE CASCADE,
    commit_hash TEXT NOT NULL,
    short_hash TEXT,
    authored_at TEXT,
    analyzed_at TEXT NOT NULL,
    python_files INTEGER NOT NULL DEFAULT 0,
    total_lines INTEGER NOT NULL DEFAULT 0,
    sloc INTEGER NOT NULL DEFAULT 0,
    functions INTEGER NOT NULL DEFAULT 0,
    classes INTEGER NOT NULL DEFAULT 0,
    avg_complexity REAL NOT NULL DEFAULT 0,
    max_complexity INTEGER NOT NULL DEFAULT 0,
    mean_mi REAL NOT NULL DEFAULT 100,
    docstring_coverage REAL NOT NULL DEFAULT 0,
    annotation_coverage REAL NOT NULL DEFAULT 0,
    smell_count INTEGER NOT NULL DEFAULT 0,
    parse_error_count INTEGER NOT NULL DEFAULT 0,
    total_halstead_volume REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS qwerty_file_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id INTEGER NOT NULL REFERENCES qwerty_snapshots(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    lines INTEGER NOT NULL DEFAULT 0,
    sloc INTEGER NOT NULL DEFAULT 0,
    blank_lines INTEGER NOT NULL DEFAULT 0,
    comment_lines INTEGER NOT NULL DEFAULT 0,
    functions INTEGER NOT NULL DEFAULT 0,
    classes INTEGER NOT NULL DEFAULT 0,
    complexity_total INTEGER NOT NULL DEFAULT 0,
    complexity_avg REAL NOT NULL DEFAULT 0,
    complexity_max INTEGER NOT NULL DEFAULT 0,
    halstead_volume REAL NOT NULL DEFAULT 0,
    halstead_difficulty REAL NOT NULL DEFAULT 0,
    halstead_effort REAL NOT NULL DEFAULT 0,
    maintainability_index REAL NOT NULL DEFAULT 100,
    docstring_coverage REAL NOT NULL DEFAULT 100,
    annotation_coverage REAL NOT NULL DEFAULT 100,
    smell_count INTEGER NOT NULL DEFAULT 0,
    parse_error TEXT
);

CREATE TABLE IF NOT EXISTS qwerty_function_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id INTEGER NOT NULL REFERENCES qwerty_snapshots(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    name TEXT NOT NULL,
    qualname TEXT NOT NULL,
    lineno INTEGER NOT NULL DEFAULT 0,
    end_lineno INTEGER NOT NULL DEFAULT 0,
    sloc INTEGER NOT NULL DEFAULT 0,
    complexity INTEGER NOT NULL DEFAULT 1,
    nesting INTEGER NOT NULL DEFAULT 0,
    args_count INTEGER NOT NULL DEFAULT 0,
    has_docstring INTEGER NOT NULL DEFAULT 0,
    has_return_annotation INTEGER NOT NULL DEFAULT 0,
    class_name TEXT
);

CREATE TABLE IF NOT EXISTS qwerty_smells (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id INTEGER NOT NULL REFERENCES qwerty_snapshots(id) ON DELETE CASCADE,
    rule_id TEXT NOT NULL,
    severity TEXT NOT NULL,
    path TEXT NOT NULL,
    line INTEGER NOT NULL DEFAULT 0,
    column INTEGER NOT NULL DEFAULT 0,
    symbol TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS qwerty_dependencies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_id INTEGER NOT NULL REFERENCES qwerty_repositories(id) ON DELETE CASCADE,
    source_module TEXT NOT NULL,
    target_module TEXT NOT NULL,
    UNIQUE(repo_id, source_module, target_module)
);

CREATE TABLE IF NOT EXISTS qwerty_dependency_metrics (
    repo_id INTEGER PRIMARY KEY REFERENCES qwerty_repositories(id) ON DELETE CASCADE,
    snapshot_hash TEXT,
    fan_in_json TEXT,
    fan_out_json TEXT,
    cycles_json TEXT,
    pagerank_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_qwerty_commits_repo
    ON qwerty_commits(repo_id, authored_at);
CREATE INDEX IF NOT EXISTS idx_qwerty_commit_files_repo
    ON qwerty_commit_files(repo_id, commit_hash);
CREATE INDEX IF NOT EXISTS idx_qwerty_file_metrics_snapshot
    ON qwerty_file_metrics(snapshot_id);
CREATE INDEX IF NOT EXISTS idx_qwerty_function_metrics_snapshot
    ON qwerty_function_metrics(snapshot_id);
CREATE INDEX IF NOT EXISTS idx_qwerty_smells_snapshot
    ON qwerty_smells(snapshot_id);
"""


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    return datetime.fromisoformat(value)


class qwerty:
    """``qwerty`` 数据库访问对象（DAO），封装建表、写入与查询。"""

    def __init__(self, db_path: str | Path = "qwerty.db") -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            path = Path(self.db_path)
            if path.parent and not path.parent.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._init_schema()

    # -- 生命周期 -------------------------------------------------------
    def _init_schema(self) -> None:
        with self.conn:
            self.conn.executescript(_SCHEMA)
            self.conn.execute(f"PRAGMA user_version = {int(SCHEMA_VERSION)}")

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "qwerty":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # -- 写入 -----------------------------------------------------------
    def save_analysis(
        self,
        name: str,
        path: str,
        url: str,
        head_hash: str,
        commits: Iterable[CommitInfo],
        snapshots: Iterable[SnapshotMetrics],
        dependency: Optional[DependencyReport] = None,
        analyzed_at: Optional[datetime] = None,
    ) -> int:
        """保存一次完整分析。同名仓库会被覆盖（级联删除旧数据）。返回 repo_id。"""
        commits = list(commits)
        snapshots = list(snapshots)
        analyzed = analyzed_at or datetime.now().astimezone()
        first_at = min((c.date for c in commits), default=None)
        last_at = max((c.date for c in commits), default=None)

        with self.conn:
            old = self.conn.execute(
                "SELECT id FROM qwerty_repositories WHERE name = ?", (name,)
            ).fetchone()
            if old is not None:
                self.conn.execute(
                    "DELETE FROM qwerty_repositories WHERE id = ?", (old["id"],)
                )
            cursor = self.conn.execute(
                """INSERT INTO qwerty_repositories
                   (name, path, url, head_hash, analyzed_at, commit_count,
                    first_commit_at, last_commit_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    name,
                    str(path),
                    url or "",
                    head_hash,
                    analyzed.isoformat(),
                    len(commits),
                    _iso(first_at),
                    _iso(last_at),
                ),
            )
            repo_id = int(cursor.lastrowid)

            for commit in commits:
                self.conn.execute(
                    """INSERT INTO qwerty_commits
                       (repo_id, hash, short_hash, author, email, authored_at,
                        subject, body, category, is_fix, is_merge, files_changed,
                        insertions, deletions)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        repo_id,
                        commit.hash,
                        commit.short_hash,
                        commit.author,
                        commit.email,
                        _iso(commit.date),
                        commit.subject,
                        commit.body,
                        commit.category,
                        int(commit.is_fix),
                        int(commit.is_merge),
                        commit.files_changed,
                        commit.insertions,
                        commit.deletions,
                    ),
                )
                if commit.files:
                    self.conn.executemany(
                        """INSERT INTO qwerty_commit_files
                           (repo_id, commit_hash, path, added, deleted, binary)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        [
                            (
                                repo_id,
                                commit.hash,
                                f.path,
                                f.added,
                                f.deleted,
                                int(f.binary),
                            )
                            for f in commit.files
                        ],
                    )

            for snapshot in snapshots:
                cursor = self.conn.execute(
                    """INSERT INTO qwerty_snapshots
                       (repo_id, commit_hash, short_hash, authored_at, analyzed_at,
                        python_files, total_lines, sloc, functions, classes,
                        avg_complexity, max_complexity, mean_mi, docstring_coverage,
                        annotation_coverage, smell_count, parse_error_count,
                        total_halstead_volume)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        repo_id,
                        snapshot.commit_hash,
                        snapshot.short_hash,
                        _iso(snapshot.authored_at),
                        snapshot.analyzed_at.isoformat(),
                        snapshot.python_files,
                        snapshot.total_lines,
                        snapshot.sloc,
                        snapshot.functions,
                        snapshot.classes,
                        snapshot.avg_complexity,
                        snapshot.max_complexity,
                        snapshot.mean_mi,
                        snapshot.docstring_coverage,
                        snapshot.annotation_coverage,
                        snapshot.smell_count,
                        snapshot.parse_error_count,
                        snapshot.total_halstead_volume,
                    ),
                )
                snapshot_id = int(cursor.lastrowid)
                snapshot.id = snapshot_id

                if snapshot.file_metrics:
                    self.conn.executemany(
                        """INSERT INTO qwerty_file_metrics
                           (snapshot_id, path, lines, sloc, blank_lines, comment_lines,
                            functions, classes, complexity_total, complexity_avg,
                            complexity_max, halstead_volume, halstead_difficulty,
                            halstead_effort, maintainability_index, docstring_coverage,
                            annotation_coverage, smell_count, parse_error)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        [
                            (
                                snapshot_id,
                                fm.path,
                                fm.lines,
                                fm.sloc,
                                fm.blank_lines,
                                fm.comment_lines,
                                fm.functions,
                                fm.classes,
                                fm.complexity_total,
                                fm.complexity_avg,
                                fm.complexity_max,
                                fm.halstead_volume,
                                fm.halstead_difficulty,
                                fm.halstead_effort,
                                fm.maintainability_index,
                                fm.docstring_coverage,
                                fm.annotation_coverage,
                                fm.smell_count,
                                fm.parse_error,
                            )
                            for fm in snapshot.file_metrics
                        ],
                    )

                if snapshot.function_metrics:
                    self.conn.executemany(
                        """INSERT INTO qwerty_function_metrics
                           (snapshot_id, path, name, qualname, lineno, end_lineno,
                            sloc, complexity, nesting, args_count, has_docstring,
                            has_return_annotation, class_name)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        [
                            (
                                snapshot_id,
                                fn.path,
                                fn.name,
                                fn.qualname,
                                fn.lineno,
                                fn.end_lineno,
                                fn.sloc,
                                fn.complexity,
                                fn.nesting,
                                fn.args_count,
                                int(fn.has_docstring),
                                int(fn.has_return_annotation),
                                fn.class_name,
                            )
                            for fn in snapshot.function_metrics
                        ],
                    )

                if snapshot.smells:
                    self.conn.executemany(
                        """INSERT INTO qwerty_smells
                           (snapshot_id, rule_id, severity, path, line, column, symbol, message)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        [
                            (
                                snapshot_id,
                                smell.rule_id,
                                smell.severity,
                                smell.path,
                                smell.line,
                                smell.column,
                                smell.symbol,
                                smell.message,
                            )
                            for smell in snapshot.smells
                        ],
                    )

            if dependency is not None:
                self.conn.executemany(
                    """INSERT OR IGNORE INTO qwerty_dependencies
                       (repo_id, source_module, target_module) VALUES (?, ?, ?)""",
                    [(repo_id, s, t) for s, t in dependency.edges],
                )
                self.conn.execute(
                    """INSERT INTO qwerty_dependency_metrics
                       (repo_id, snapshot_hash, fan_in_json, fan_out_json,
                        cycles_json, pagerank_json)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (
                        repo_id,
                        dependency.snapshot_hash or None,
                        json.dumps(dependency.fan_in, ensure_ascii=False),
                        json.dumps(dependency.fan_out, ensure_ascii=False),
                        json.dumps(dependency.cycles, ensure_ascii=False),
                        json.dumps(dependency.pagerank, ensure_ascii=False),
                    ),
                )
        return repo_id

    # -- 查询 -----------------------------------------------------------
    def list_repositories(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM qwerty_repositories ORDER BY analyzed_at DESC, id DESC"
        ).fetchall()
        return [dict(row) for row in rows]

    def get_repository(self, name_or_id: str | int) -> Optional[dict]:
        if isinstance(name_or_id, int):
            row = self.conn.execute(
                "SELECT * FROM qwerty_repositories WHERE id = ?", (name_or_id,)
            ).fetchone()
        else:
            row = self.conn.execute(
                "SELECT * FROM qwerty_repositories WHERE name = ?", (name_or_id,)
            ).fetchone()
            if row is None and str(name_or_id).isdigit():
                row = self.conn.execute(
                    "SELECT * FROM qwerty_repositories WHERE id = ?",
                    (int(name_or_id),),
                ).fetchone()
        return dict(row) if row else None

    def delete_repository(self, name_or_id: str | int) -> bool:
        repo = self.get_repository(name_or_id)
        if repo is None:
            return False
        with self.conn:
            self.conn.execute(
                "DELETE FROM qwerty_repositories WHERE id = ?", (repo["id"],)
            )
        return True

    def get_commits(self, repo_id: int) -> list[CommitInfo]:
        rows = self.conn.execute(
            "SELECT * FROM qwerty_commits WHERE repo_id = ? ORDER BY authored_at, id",
            (repo_id,),
        ).fetchall()
        file_rows = self.conn.execute(
            "SELECT * FROM qwerty_commit_files WHERE repo_id = ?", (repo_id,)
        ).fetchall()
        files_by_commit: dict[str, list[FileChange]] = {}
        for row in file_rows:
            files_by_commit.setdefault(row["commit_hash"], []).append(
                FileChange(
                    path=row["path"],
                    added=row["added"],
                    deleted=row["deleted"],
                    binary=bool(row["binary"]),
                )
            )
        commits = []
        for row in rows:
            commits.append(
                CommitInfo(
                    hash=row["hash"],
                    short_hash=row["short_hash"] or row["hash"][:7],
                    author=row["author"] or "",
                    email=row["email"] or "",
                    date=_parse_dt(row["authored_at"]) or datetime.now().astimezone(),
                    subject=row["subject"] or "",
                    body=row["body"] or "",
                    files=files_by_commit.get(row["hash"], []),
                    category=row["category"] or "other",
                    is_fix=bool(row["is_fix"]),
                    is_merge=bool(row["is_merge"]),
                )
            )
        return commits

    def get_snapshots(self, repo_id: int) -> list[SnapshotMetrics]:
        rows = self.conn.execute(
            "SELECT * FROM qwerty_snapshots WHERE repo_id = ? ORDER BY authored_at, id",
            (repo_id,),
        ).fetchall()
        result = []
        for row in rows:
            result.append(
                SnapshotMetrics(
                    id=row["id"],
                    commit_hash=row["commit_hash"],
                    short_hash=row["short_hash"] or "",
                    authored_at=_parse_dt(row["authored_at"]),
                    analyzed_at=_parse_dt(row["analyzed_at"]) or datetime.now().astimezone(),
                    python_files=row["python_files"],
                    total_lines=row["total_lines"],
                    sloc=row["sloc"],
                    functions=row["functions"],
                    classes=row["classes"],
                    avg_complexity=row["avg_complexity"],
                    max_complexity=row["max_complexity"],
                    mean_mi=row["mean_mi"],
                    docstring_coverage=row["docstring_coverage"],
                    annotation_coverage=row["annotation_coverage"],
                    smell_count=row["smell_count"],
                    parse_error_count=row["parse_error_count"],
                    total_halstead_volume=row["total_halstead_volume"],
                )
            )
        return result

    def get_file_metrics(self, snapshot_id: int) -> list[FileMetrics]:
        rows = self.conn.execute(
            "SELECT * FROM qwerty_file_metrics WHERE snapshot_id = ? ORDER BY path",
            (snapshot_id,),
        ).fetchall()
        return [
            FileMetrics(
                path=row["path"],
                lines=row["lines"],
                sloc=row["sloc"],
                blank_lines=row["blank_lines"],
                comment_lines=row["comment_lines"],
                functions=row["functions"],
                classes=row["classes"],
                complexity_total=row["complexity_total"],
                complexity_avg=row["complexity_avg"],
                complexity_max=row["complexity_max"],
                halstead_volume=row["halstead_volume"],
                halstead_difficulty=row["halstead_difficulty"],
                halstead_effort=row["halstead_effort"],
                maintainability_index=row["maintainability_index"],
                docstring_coverage=row["docstring_coverage"],
                annotation_coverage=row["annotation_coverage"],
                smell_count=row["smell_count"],
                parse_error=row["parse_error"],
            )
            for row in rows
        ]

    def get_function_metrics(self, snapshot_id: int) -> list[FunctionMetrics]:
        rows = self.conn.execute(
            """SELECT * FROM qwerty_function_metrics
               WHERE snapshot_id = ? ORDER BY path, lineno""",
            (snapshot_id,),
        ).fetchall()
        return [
            FunctionMetrics(
                name=row["name"],
                qualname=row["qualname"],
                lineno=row["lineno"],
                end_lineno=row["end_lineno"],
                sloc=row["sloc"],
                complexity=row["complexity"],
                nesting=row["nesting"],
                args_count=row["args_count"],
                has_docstring=bool(row["has_docstring"]),
                has_return_annotation=bool(row["has_return_annotation"]),
                class_name=row["class_name"],
                path=row["path"],
            )
            for row in rows
        ]

    def get_smells(self, snapshot_id: int) -> list[Smell]:
        rows = self.conn.execute(
            """SELECT * FROM qwerty_smells
               WHERE snapshot_id = ? ORDER BY path, line, rule_id""",
            (snapshot_id,),
        ).fetchall()
        return [
            Smell(
                rule_id=row["rule_id"],
                severity=row["severity"],
                path=row["path"],
                line=row["line"],
                column=row["column"],
                symbol=row["symbol"] or "",
                message=row["message"],
            )
            for row in rows
        ]

    def latest_snapshot_id(self, repo_id: int) -> Optional[int]:
        row = self.conn.execute(
            """SELECT id FROM qwerty_snapshots WHERE repo_id = ?
               ORDER BY authored_at DESC, id DESC LIMIT 1""",
            (repo_id,),
        ).fetchone()
        return int(row["id"]) if row else None

    def get_dependencies(self, repo_id: int) -> DependencyReport:
        rows = self.conn.execute(
            "SELECT source_module, target_module FROM qwerty_dependencies WHERE repo_id = ?",
            (repo_id,),
        ).fetchall()
        edges = sorted((row["source_module"], row["target_module"]) for row in rows)
        nodes = sorted({n for edge in edges for n in edge})
        report = DependencyReport(nodes=nodes, edges=edges)
        report.fan_in = {n: 0 for n in nodes}
        report.fan_out = {n: 0 for n in nodes}
        for source, target in edges:
            report.fan_out[source] = report.fan_out.get(source, 0) + 1
            report.fan_in[target] = report.fan_in.get(target, 0) + 1

        meta = self.conn.execute(
            "SELECT * FROM qwerty_dependency_metrics WHERE repo_id = ?", (repo_id,)
        ).fetchone()
        if meta is not None:
            try:
                report.fan_in = json.loads(meta["fan_in_json"] or "{}") or report.fan_in
                report.fan_out = json.loads(meta["fan_out_json"] or "{}") or report.fan_out
                report.cycles = json.loads(meta["cycles_json"] or "[]") or []
                report.pagerank = json.loads(meta["pagerank_json"] or "{}") or {}
                # 孤立模块（没有任何依赖边）的信息保存在 fan_in/fan_out 的零值键中
                report.nodes = sorted(
                    set(report.nodes) | set(report.fan_in) | set(report.fan_out)
                )
            except (ValueError, TypeError):
                pass
        return report
