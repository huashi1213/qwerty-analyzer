"""基于 import 语句构建项目内部模块依赖图。

使用 NetworkX 计算入度、出度、PageRank 与循环依赖。若运行环境未安装
NetworkX，则退化为纯标准库实现（不计算 PageRank，循环检测仍可用）。
"""
from __future__ import annotations

from itertools import islice
from pathlib import PurePosixPath
from typing import Optional

from .models import DependencyReport, FileMetrics

try:  # NetworkX 为可选依赖
    import networkx as nx  # type: ignore
except Exception:  # pragma: no cover - 环境缺少 networkx 时的降级分支
    nx = None  # type: ignore


def module_name(path: str) -> str:
    """由相对路径推断模块名。

    例如 ``pkg/__init__.py`` → ``pkg``，``pkg/a/b.py`` → ``pkg.a.b``。
    """
    pure = PurePosixPath(path)
    parts = list(pure.parts)
    if not parts:
        return "root"
    if parts[-1] == "__init__.py":
        parts = parts[:-1]
    elif parts[-1].endswith(".py"):
        parts[-1] = parts[-1][:-3]
    name = ".".join(parts)
    return name or "root"


def _package_parts(current: str, is_package: bool) -> list[str]:
    parts = current.split(".") if current else []
    if is_package:
        return parts
    return parts[:-1]


def _candidates_for_import(
    record, current_module: str, is_package: bool
) -> list[str]:
    """为一条 import 记录生成按优先级排序的候选模块名。"""
    candidates: list[str] = []
    if record.level and record.level > 0:
        package = _package_parts(current_module, is_package)
        ascend = record.level - 1
        if ascend > 0:
            package = package[: max(0, len(package) - ascend)]
        base = ".".join(package)
        if record.module:
            full = f"{base}.{record.module}" if base else record.module
            candidates.append(full)
        for name in record.names:
            if name == "*":
                continue
            candidates.append(f"{base}.{name}" if base else name)
    else:
        if record.is_from:
            if record.module:
                candidates.append(record.module)
                for name in record.names:
                    if name != "*":
                        candidates.append(f"{record.module}.{name}")
        else:
            for name in record.names:
                candidates.append(name)
                parts = name.split(".")
                for index in range(1, len(parts)):
                    candidates.append(".".join(parts[:index]))
    return candidates


def _resolve(candidates: list[str], modules: set[str]) -> Optional[str]:
    for candidate in candidates:
        if candidate in modules:
            return candidate
        parts = candidate.split(".")
        for index in range(len(parts) - 1, 0, -1):
            prefix = ".".join(parts[:index])
            if prefix in modules:
                return prefix
    return None


def _simple_cycles(edges: list[tuple[str, str]], limit: int = 50, max_len: int = 6) -> list[list[str]]:
    """不使用 NetworkX 时的循环检测（Johnson 算法的简化版本，限制长度）。"""
    graph: dict[str, list[str]] = {}
    for source, target in edges:
        graph.setdefault(source, []).append(target)
    cycles: set[tuple[str, ...]] = set()

    def dfs(start: str, node: str, path: list[str], visited: set[str]) -> None:
        if len(cycles) >= limit or len(path) > max_len:
            return
        for nxt in graph.get(node, []):
            if nxt == start and len(path) >= 2:
                cycle = tuple(path)
                min_index = cycle.index(min(cycle))
                rotated = cycle[min_index:] + cycle[:min_index]
                cycles.add(rotated)
            elif nxt not in visited and nxt > start and len(path) < max_len:
                visited.add(nxt)
                path.append(nxt)
                dfs(start, nxt, path, visited)
                path.pop()
                visited.remove(nxt)

    for node in sorted(graph):
        dfs(node, node, [node], {node})
    return [list(c) for c in sorted(cycles, key=lambda c: (len(c), c))]


def analyze_dependencies(files: list[FileMetrics]) -> DependencyReport:
    """根据文件级 import 记录构建项目内部依赖图。"""
    modules: dict[str, FileMetrics] = {}
    for fm in files:
        modules[module_name(fm.path)] = fm
        # 兼容以 / 开头或带前导 ./ 的路径
        normalized = fm.path.lstrip("./")
        alt = module_name(normalized)
        if alt not in modules:
            modules[alt] = fm

    module_names = set(modules)
    edges: set[tuple[str, str]] = set()

    for module, fm in modules.items():
        is_package = fm.path.endswith("__init__.py")
        for record in fm.imports:
            candidates = _candidates_for_import(record, module, is_package)
            target = _resolve(candidates, module_names)
            if target and target != module:
                edges.add((module, target))

    sorted_nodes = sorted(module_names)
    sorted_edges = sorted(edges)
    report = DependencyReport(nodes=sorted_nodes, edges=sorted_edges)
    report.fan_in = {node: 0 for node in sorted_nodes}
    report.fan_out = {node: 0 for node in sorted_nodes}
    for source, target in sorted_edges:
        report.fan_out[source] = report.fan_out.get(source, 0) + 1
        report.fan_in[target] = report.fan_in.get(target, 0) + 1

    if nx is not None and sorted_nodes:
        graph = nx.DiGraph()
        graph.add_nodes_from(sorted_nodes)
        graph.add_edges_from(sorted_edges)
        try:
            cycles_iter = nx.simple_cycles(graph, length_bound=6)
            raw_cycles = list(islice(cycles_iter, 50))
        except TypeError:  # 旧版本 NetworkX 不支持 length_bound
            raw_cycles = list(islice(nx.simple_cycles(graph), 50))
        except Exception:
            raw_cycles = []
        normalized_cycles: set[tuple[str, ...]] = set()
        for cycle in raw_cycles:
            if len(cycle) < 2:
                continue
            min_index = cycle.index(min(cycle))
            rotated = tuple(cycle[min_index:] + cycle[:min_index])
            normalized_cycles.add(rotated)
        report.cycles = [
            list(c) for c in sorted(normalized_cycles, key=lambda c: (len(c), c))
        ]
        try:
            report.pagerank = {
                k: round(v, 6) for k, v in nx.pagerank(graph, alpha=0.85).items()
            }
        except Exception:
            report.pagerank = {}
    else:
        report.cycles = _simple_cycles(sorted_edges)

    return report
