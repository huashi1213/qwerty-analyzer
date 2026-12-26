"""Git 仓库读取封装。

仅依赖本机安装的 ``git`` 命令行（不依赖 GitPython），通过统一格式解析
``git log --numstat`` 输出，并利用 ``git archive`` 批量导出历史快照，
避免逐个文件调用 ``git show`` 造成的大量进程开销。
"""
from __future__ import annotations

import io
import os
import re
import subprocess
import tarfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Iterable, Optional

from .models import CommitInfo, FileChange
from .utils import decode_bytes

_NUMSTAT_RE = re.compile(r"^(\d+|-)\t(\d+|-)\t(.*)$")
_FIELD_SEP = "\x1f"
_RECORD_SEP = "\x1e"
_EXCLUDED_PARTS = {".git", "__pycache__", ".venv", "venv", "node_modules"}


class GitError(RuntimeError):
    """Git 命令执行失败或目录不是 Git 仓库时抛出。"""


class GitRepository:
    """对本地 Git 仓库的只读访问。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).resolve()
        if not self.path.exists():
            raise GitError(f"路径不存在：{self.path}")
        self._run(["rev-parse", "--is-inside-work-tree"])

    # -- 底层命令 -------------------------------------------------------
    def _base_cmd(self, args: Iterable[str]) -> list[str]:
        return [
            "git",
            "-c",
            "core.quotepath=false",
            "-c",
            "i18n.logOutputEncoding=UTF-8",
            "-C",
            str(self.path),
            *args,
        ]

    def _run(self, args: Iterable[str], check: bool = True) -> str:
        cmd = self._base_cmd(args)
        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
        except FileNotFoundError as exc:  # git 未安装
            raise GitError("未找到 git 命令，请确认已安装 Git 并加入 PATH") from exc
        if check and proc.returncode != 0:
            stderr = decode_bytes(proc.stderr).strip()
            raise GitError(f"git 命令失败：{' '.join(args[:3])} …\n{stderr}")
        return decode_bytes(proc.stdout)

    def _run_bytes(self, args: Iterable[str]) -> subprocess.CompletedProcess:
        cmd = self._base_cmd(args)
        return subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )

    # -- 基础信息 -------------------------------------------------------
    @property
    def head_hash(self) -> str:
        return self._run(["rev-parse", "HEAD"]).strip()

    @property
    def head_short(self) -> str:
        return self._run(["rev-parse", "--short", "HEAD"]).strip()

    @property
    def current_branch(self) -> str:
        try:
            return self._run(["rev-parse", "--abbrev-ref", "HEAD"]).strip()
        except GitError:
            return "HEAD"

    @property
    def remote_url(self) -> str:
        try:
            url = self._run(["config", "--get", "remote.origin.url"]).strip()
            return url
        except GitError:
            return ""

    def commit_count(self) -> int:
        return int(self._run(["rev-list", "--count", "HEAD"]).strip() or "0")

    def resolve(self, rev: str) -> str:
        """把 rev 解析成完整提交哈希。"""
        return self._run(["rev-parse", f"{rev}^{{commit}}"]).strip()

    def tags(self) -> list[dict]:
        """按创建时间返回标签列表：name、date、hash。"""
        raw = self._run(
            [
                "for-each-ref",
                "--sort=creatordate",
                "--format=%(refname:short)%1f%(creatordate:iso-strict)%1f%(objectname)",
                "refs/tags",
            ]
        )
        result = []
        for line in raw.splitlines():
            parts = line.split(_FIELD_SEP)
            if len(parts) != 3:
                continue
            result.append({"name": parts[0], "date": parts[1], "hash": parts[2]})
        return result

    # -- 提交历史 -------------------------------------------------------
    def commits(
        self,
        max_count: Optional[int] = None,
        since: Optional[str] = None,
        until: Optional[str] = None,
        path: Optional[str] = None,
    ) -> list[CommitInfo]:
        """读取提交历史（按时间从新到旧）。

        返回的 :class:`CommitInfo` 已携带逐文件增删行统计，可直接用于
        提交分类与文件热度计算。
        """
        args = [
            "log",
            "--no-color",
            "--no-renames",
            f"--pretty=format:{_RECORD_SEP}%H{_FIELD_SEP}%h{_FIELD_SEP}%an{_FIELD_SEP}%ae{_FIELD_SEP}%aI{_FIELD_SEP}%P{_FIELD_SEP}%s{_FIELD_SEP}%b",
            "--numstat",
        ]
        if max_count is not None:
            args.append(f"--max-count={max_count}")
        if since:
            args.append(f"--since={since}")
        if until:
            args.append(f"--until={until}")
        args.append("HEAD")
        if path:
            args.extend(["--", path])
        raw = self._run(args)
        return self._parse_log(raw)

    @staticmethod
    def _parse_log(raw: str) -> list[CommitInfo]:
        commits: list[CommitInfo] = []
        for chunk in raw.split(_RECORD_SEP):
            if not chunk.strip():
                continue
            chunk = chunk.lstrip("\n")
            parts = chunk.split(_FIELD_SEP, 7)
            if len(parts) < 8:
                continue
            full_hash, short_hash, author, email, date_text, parents_text, subject, rest = parts
            lines = rest.splitlines()
            while lines and not lines[-1].strip():
                lines.pop()
            numstat_lines: list[str] = []
            # numstat 位于记录尾部，从后向前收集
            for line in reversed(lines):
                if _NUMSTAT_RE.match(line):
                    numstat_lines.append(line)
                elif numstat_lines:
                    break
            numstat_lines.reverse()
            body_lines = lines[: len(lines) - len(numstat_lines)] if numstat_lines else lines
            body = "\n".join(body_lines).strip()

            files: list[FileChange] = []
            for line in numstat_lines:
                match = _NUMSTAT_RE.match(line)
                if not match:
                    continue
                added_text, deleted_text, path = match.groups()
                if added_text == "-" or deleted_text == "-":
                    files.append(FileChange(path=path, binary=True))
                else:
                    files.append(
                        FileChange(
                            path=path,
                            added=int(added_text),
                            deleted=int(deleted_text),
                        )
                    )
            try:
                date = datetime.fromisoformat(date_text)
            except ValueError:
                date = datetime.fromisoformat(date_text.replace("Z", "+00:00"))
            parents = [p for p in parents_text.split() if p]
            commits.append(
                CommitInfo(
                    hash=full_hash,
                    short_hash=short_hash,
                    author=author,
                    email=email,
                    date=date,
                    subject=subject,
                    body=body,
                    parents=parents,
                    files=files,
                    is_merge=len(parents) > 1,
                )
            )
        return commits

    # -- 快照读取 -------------------------------------------------------
    def list_python_files(self, rev: str = "HEAD") -> list[str]:
        """列出某个提交中的所有 Python 文件路径（相对仓库根，POSIX 风格）。"""
        raw = self._run(["ls-tree", "-r", "-z", "--name-only", rev])
        result = []
        for path in raw.split("\0"):
            if not path or not path.endswith(".py"):
                continue
            parts = set(PurePosixPath(path).parts[:-1])
            if parts & _EXCLUDED_PARTS:
                continue
            result.append(path)
        return result

    def show_file(self, rev: str, path: str) -> str:
        proc = self._run_bytes(["show", f"{rev}:{path}"])
        if proc.returncode != 0:
            raise GitError(f"无法读取 {rev}:{path}：{decode_bytes(proc.stderr).strip()}")
        return decode_bytes(proc.stdout)

    def export_tree(self, rev: str, dest: str | Path, pathspec: tuple[str, ...] = ("*.py",)) -> Path:
        """把某个提交的树导出到 ``dest`` 目录，返回 dest。

        使用 ``git archive`` 一次导出全部匹配文件，比逐文件 ``git show``
        快一个数量级，并天然处理历史快照的目录结构。
        """
        dest_path = Path(dest)
        dest_path.mkdir(parents=True, exist_ok=True)
        proc = self._run_bytes(["archive", "--format=tar", rev, "--", *pathspec])
        if proc.returncode != 0:
            # 某些仓库/路径规范下 pathspec 可能匹配不到文件，退回导出整棵树
            proc = self._run_bytes(["archive", "--format=tar", rev])
        if proc.returncode != 0:
            raise GitError(f"导出快照失败：{decode_bytes(proc.stderr).strip()}")

        with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r:") as archive:
            for member in archive.getmembers():
                if not member.isfile():
                    continue
                pure = PurePosixPath(member.name)
                if pure.is_absolute() or ".." in pure.parts:
                    continue
                target = dest_path.joinpath(*pure.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                extracted = archive.extractfile(member)
                if extracted is None:
                    continue
                target.write_bytes(extracted.read())
        return dest_path


def is_git_repository(path: str | Path) -> bool:
    try:
        GitRepository(path)
        return True
    except GitError:
        return False
