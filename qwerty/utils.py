"""通用小工具：编码探测、路径处理、安全除法等。"""
from __future__ import annotations

import io
import tokenize
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


def utcnow() -> datetime:
    """返回带时区的当前 UTC 时间。"""
    return datetime.now(timezone.utc)


def safe_div(numerator: float, denominator: float, default: float = 0.0) -> float:
    """分母为 0 时返回默认值，避免除零异常。"""
    if not denominator:
        return default
    return numerator / denominator


def read_python_source(path: str | Path) -> str:
    """读取 Python 源文件并尽量遵循 PEP 263 编码声明。

    优先使用 :func:`tokenize.detect_encoding` 识别 BOM 与 ``# -*- coding -*-``；
    无法识别时退回到 UTF-8（容错替换），保证分析过程不会因单个坏文件中断。
    """
    p = Path(path)
    data = p.read_bytes()
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
        return data.decode(encoding, errors="replace")
    except (SyntaxError, LookupError, UnicodeDecodeError):
        for enc in ("utf-8-sig", "gb18030", "latin-1"):
            try:
                return data.decode(enc)
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="replace")


def decode_bytes(data: bytes) -> str:
    """解码来自 git 的字节串，逻辑与 :func:`read_python_source` 类似。"""
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
        return data.decode(encoding, errors="replace")
    except (SyntaxError, LookupError, UnicodeDecodeError):
        for enc in ("utf-8-sig", "gb18030"):
            try:
                return data.decode(enc)
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="replace")


def to_posix(path: str | Path) -> str:
    """统一使用正斜杠表示相对路径。"""
    return str(path).replace("\\", "/")


def chunked(items: Iterable, size: int) -> Iterable[list]:
    """按固定大小切分可迭代对象。"""
    buf = []
    for item in items:
        buf.append(item)
        if len(buf) >= size:
            yield buf
            buf = []
    if buf:
        yield buf


def truncate(text: str, width: int = 60) -> str:
    """截断过长文本，便于在终端表格中显示。"""
    text = (text or "").replace("\n", " ")
    if len(text) <= width:
        return text
    return text[: max(0, width - 1)] + "…"
