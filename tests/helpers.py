"""测试辅助：在临时目录中创建确定性的微型 Git 仓库。"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def run_git(repo: Path, args: list[str], env_extra: dict | None = None) -> str:
    env = os.environ.copy()
    env.setdefault("GIT_CONFIG_NOSYSTEM", "1")
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run(
        ["git", "-c", "core.autocrlf=false", "-C", str(repo)] + args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed: {proc.stderr.decode('utf-8', 'replace')}"
        )
    return proc.stdout.decode("utf-8", "replace")


def init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    run_git(path, ["init", "-q", "-b", "main"])
    run_git(path, ["config", "user.name", "Test User"])
    run_git(path, ["config", "user.email", "test@example.com"])
    return path


def commit(
    repo: Path,
    files: dict[str, str],
    message: str,
    date: str = "2025-01-01T10:00:00+00:00",
    author: tuple[str, str] = ("Test User", "test@example.com"),
    deletes: list[str] | None = None,
) -> str:
    for rel, content in files.items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    for rel in deletes or []:
        target = repo / rel
        if target.exists():
            target.unlink()
    run_git(repo, ["add", "-A"])
    run_git(
        repo,
        ["commit", "-q", "-m", message],
        env_extra={
            "GIT_AUTHOR_NAME": author[0],
            "GIT_AUTHOR_EMAIL": author[1],
            "GIT_AUTHOR_DATE": date,
            "GIT_COMMITTER_NAME": author[0],
            "GIT_COMMITTER_EMAIL": author[1],
            "GIT_COMMITTER_DATE": date,
        },
    )
    return run_git(repo, ["rev-parse", "HEAD"]).strip()


def make_small_repo(base: Path) -> Path:
    """创建一个包含三次提交、覆盖新增/修改/修复场景的仓库。"""
    repo = init_repo(base)
    commit(repo, {
        "pkg/__init__.py": '"""Small package."""\n\n__version__ = "0.1.0"\n',
        "pkg/calc.py": '''"""Calculator module."""


def add(a, b):
    """Return the sum of two numbers."""
    return a + b
''',
        "README.md": "# small repo\n",
    }, "chore: initial import", "2025-01-01T10:00:00+00:00", ("Alice", "alice@example.com"))
    commit(repo, {
        "pkg/calc.py": '''"""Calculator module."""


def add(a, b):
    """Return the sum of two numbers."""
    return a + b


def divide(a, b):
    """Divide a by b, returning zero for an empty denominator."""
    if b == 0:
        return 0
    return a / b
''',
        "pkg/io.py": '''"""Input helpers."""
import os


def read(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()
''',
    }, "feat: add divide and io helpers", "2025-02-01T10:00:00+00:00", ("Bob", "bob@example.com"))
    commit(repo, {
        "pkg/calc.py": '''"""Calculator module."""


def add(a, b):
    """Return the sum of two numbers."""
    return a + b


def divide(a, b):
    """Divide a by b, returning zero for an empty denominator."""
    total = 0
    for index in range(3):
        if index < 0 and b == 0:
            total += 1
    return a / b
''',
    }, "fix: correct division check for zero", "2025-03-01T10:00:00+00:00", ("Alice", "alice@example.com"))
    return repo
