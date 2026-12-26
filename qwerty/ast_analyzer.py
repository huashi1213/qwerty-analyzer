"""基于 Python 标准库 ``ast`` 的静态分析器。

本模块不执行被分析代码，仅解析语法树与词法单元，计算：

* 规模度量：物理行、空行、注释行、有效代码行（SLOC）；
* 圈复杂度（McCabe）与函数嵌套深度；
* Halstead 体积/难度/工作量；
* 可维护性指数（Maintainability Index, MI）；
* 文档字符串覆盖率与类型注解覆盖率；
* 10 类代码异味规则（见 :mod:`qwerty.rules`）。
"""
from __future__ import annotations

import ast
import io
import keyword
import math
import re
import token
import tokenize
from dataclasses import dataclass, field
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path
from typing import Iterable, Optional

from .models import (
    FileMetrics,
    FunctionMetrics,
    ImportRecord,
    Smell,
    SnapshotMetrics,
)
from .rules import RULES, SmellConfig
from .utils import read_python_source, to_posix, utcnow

# Python 3.10+ 的 match 语句、3.11 的 except* 需要做版本兼容判断
_MATCH_TYPE = getattr(ast, "Match", None)
_TRY_TYPES = tuple(
    t for t in (ast.Try, getattr(ast, "TryStar", None)) if t is not None
)
_COMPOUND_TYPES = tuple(
    t
    for t in (
        ast.If,
        ast.For,
        ast.AsyncFor,
        ast.While,
        ast.With,
        ast.AsyncWith,
        ast.Try,
        getattr(ast, "TryStar", None),
        _MATCH_TYPE,
    )
    if t is not None
)

DEFAULT_EXCLUDED_DIRS = {
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "build",
    "dist",
    ".tox",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "site-packages",
}

_TODO_RE = re.compile(r"\b(TODO|FIXME|HACK|XXX)\b")

_MUTABLE_NODES = tuple(
    t
    for t in (
        ast.List,
        ast.Dict,
        ast.Set,
        ast.ListComp,
        ast.DictComp,
        ast.SetComp,
    )
    if t is not None
)
_MUTABLE_FACTORIES = {"list", "dict", "set"}

_BROAD_EXCEPTIONS = {"Exception", "BaseException"}


# ---------------------------------------------------------------------------
# 圈复杂度与嵌套深度
# ---------------------------------------------------------------------------
class _ComplexityVisitor(ast.NodeVisitor):
    """统计一个函数体内的判定点数量。

    嵌套的 ``def`` 与 ``lambda`` 会跳过，由各自的函数节点单独计算，
    避免父函数的复杂度被嵌套函数的实现细节污染。
    """

    def __init__(self) -> None:
        self.score = 1  # 函数本身贡献 1

    def visit_FunctionDef(self, node: ast.AST) -> None:  # noqa: N802
        return

    def visit_AsyncFunctionDef(self, node: ast.AST) -> None:  # noqa: N802
        return

    def visit_Lambda(self, node: ast.AST) -> None:  # noqa: N802
        return

    def visit_If(self, node: ast.If) -> None:  # noqa: N802
        self.score += 1
        self.generic_visit(node)

    def visit_IfExp(self, node: ast.IfExp) -> None:  # noqa: N802
        self.score += 1
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> None:  # noqa: N802
        self.score += 1
        self.generic_visit(node)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:  # noqa: N802
        self.score += 1
        self.generic_visit(node)

    def visit_While(self, node: ast.While) -> None:  # noqa: N802
        self.score += 1
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:  # noqa: N802
        self.score += 1
        self.generic_visit(node)

    def visit_BoolOp(self, node: ast.BoolOp) -> None:  # noqa: N802
        # a and b and c 视为 2 个判定点
        self.score += max(0, len(node.values) - 1)
        self.generic_visit(node)

    def visit_comprehension(self, node: ast.comprehension) -> None:
        self.score += len(node.ifs)
        self.generic_visit(node)

    def visit_Match(self, node: ast.AST) -> None:  # noqa: N802
        for case in getattr(node, "cases", []):
            self.score += 1
            if getattr(case, "guard", None) is not None:
                self.score += 1
        self.generic_visit(node)


def compute_complexity(func_node: ast.AST) -> int:
    """计算函数/方法节点的 McCabe 圈复杂度（最小为 1）。"""
    visitor = _ComplexityVisitor()
    for stmt in getattr(func_node, "body", []):
        visitor.visit(stmt)
    return visitor.score


def compute_nesting(func_node: ast.AST) -> int:
    """计算函数体内控制结构（if/for/while/with/try/match）的最大嵌套层数。"""

    def walk(stmts: list[ast.stmt], depth: int) -> int:
        best = depth
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if not isinstance(stmt, _COMPOUND_TYPES):
                continue
            child_depth = depth + 1
            best = max(best, child_depth)

            if isinstance(stmt, ast.If):
                best = max(best, walk(stmt.body, child_depth))
                if len(stmt.orelse) == 1 and isinstance(stmt.orelse[0], ast.If):
                    # elif 链在语法树上表现为 else 中的单个 If，不应重复加深
                    best = max(best, walk(stmt.orelse, depth))
                else:
                    best = max(best, walk(stmt.orelse, child_depth))
            else:
                for attr in ("body", "orelse", "finalbody"):
                    child = getattr(stmt, attr, None)
                    if child:
                        best = max(best, walk(child, child_depth))
                if _TRY_TYPES and isinstance(stmt, _TRY_TYPES):
                    for handler in stmt.handlers:
                        best = max(best, walk(handler.body, child_depth))
                if _MATCH_TYPE is not None and isinstance(stmt, _MATCH_TYPE):
                    for case in stmt.cases:
                        best = max(best, walk(case.body, child_depth))
        return best

    return walk(getattr(func_node, "body", []), 0)


# ---------------------------------------------------------------------------
# 函数、类与文档字符串收集
# ---------------------------------------------------------------------------
class _FunctionCollector(ast.NodeVisitor):
    """收集所有函数/方法/嵌套函数节点及其限定名、所属类。"""

    def __init__(self) -> None:
        self.functions: list[tuple[ast.AST, str, Optional[str]]] = []
        self.classes = 0
        self.class_docs = 0
        self.function_docs = 0
        self._scope: list[tuple[str, str]] = []

    def visit_ClassDef(self, node: ast.ClassDef) -> None:  # noqa: N802
        self.classes += 1
        if ast.get_docstring(node, clean=False) is not None:
            self.class_docs += 1
        self._scope.append(("class", node.name))
        self.generic_visit(node)
        self._scope.pop()

    def _visit_function(self, node: ast.AST) -> None:
        parent_is_class = bool(self._scope and self._scope[-1][0] == "class")
        class_name = self._scope[-1][1] if parent_is_class else None
        qualname = ".".join([name for _, name in self._scope] + [node.name])
        self.functions.append((node, qualname, class_name))
        if ast.get_docstring(node, clean=False) is not None:
            self.function_docs += 1
        self._scope.append(("func", node.name))
        self.generic_visit(node)
        self._scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:  # noqa: N802
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:  # noqa: N802
        self._visit_function(node)


def _argument_stats(
    node: ast.AST, class_name: Optional[str]
) -> tuple[int, int, int]:
    """返回 (参数个数, 注解槽位总数, 已注解槽位数)。"""
    args = node.args
    positional = list(getattr(args, "posonlyargs", [])) + list(args.args)
    is_method = class_name is not None and bool(positional)
    if is_method and positional[0].arg in ("self", "cls"):
        positional = positional[1:]

    named = positional + list(args.kwonlyargs)
    arg_count = len(named)
    total_slots = len(named)
    annotated_slots = sum(1 for a in named if a.annotation is not None)

    if args.vararg is not None:
        arg_count += 1
        total_slots += 1
        if args.vararg.annotation is not None:
            annotated_slots += 1
    if args.kwarg is not None:
        arg_count += 1
        total_slots += 1
        if args.kwarg.annotation is not None:
            annotated_slots += 1

    total_slots += 1  # 返回值注解槽位
    if getattr(node, "returns", None) is not None:
        annotated_slots += 1
    return arg_count, total_slots, annotated_slots


# ---------------------------------------------------------------------------
# import 使用情况
# ---------------------------------------------------------------------------
@dataclass
class _ImportBinding:
    bound: str
    source: str
    lineno: int
    in_try: bool


class _ImportVisitor(ast.NodeVisitor):
    """收集 import 绑定、使用到的名称以及通配符导入行号。"""

    def __init__(self) -> None:
        self.bindings: list[_ImportBinding] = []
        self.records: list[ImportRecord] = []
        self.used: set[str] = set()
        self.star_lines: list[int] = []
        self._try_depth = 0

    def visit_Import(self, node: ast.Import) -> None:  # noqa: N802
        for alias in node.names:
            bound = alias.asname or alias.name.split(".")[0]
            self.bindings.append(
                _ImportBinding(bound, alias.name, node.lineno, self._try_depth > 0)
            )
            self.records.append(
                ImportRecord(
                    module=alias.name,
                    names=[alias.name],
                    level=0,
                    lineno=node.lineno,
                    is_from=False,
                )
            )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:  # noqa: N802
        module = node.module or ""
        if node.module == "__future__":
            return
        if any(alias.name == "*" for alias in node.names):
            self.star_lines.append(node.lineno)
            self.records.append(
                ImportRecord(
                    module=module,
                    names=["*"],
                    level=node.level or 0,
                    lineno=node.lineno,
                    is_from=True,
                )
            )
            return
        names = []
        for alias in node.names:
            bound = alias.asname or alias.name
            names.append(alias.name)
            self.bindings.append(
                _ImportBinding(
                    bound, f"{module}.{alias.name}", node.lineno, self._try_depth > 0
                )
            )
        self.records.append(
            ImportRecord(
                module=module,
                names=names,
                level=node.level or 0,
                lineno=node.lineno,
                is_from=True,
            )
        )

    def _visit_try(self, node: ast.AST) -> None:
        # try 块中的导入通常是可选依赖，不报告“未使用导入”
        self._try_depth += 1
        for stmt in node.body:
            self.visit(stmt)
        self._try_depth -= 1
        for handler in getattr(node, "handlers", []):
            self.visit(handler)
        for stmt in getattr(node, "orelse", []):
            self.visit(stmt)
        for stmt in getattr(node, "finalbody", []):
            self.visit(stmt)

    def visit_Try(self, node: ast.Try) -> None:  # noqa: N802
        self._visit_try(node)

    if hasattr(ast, "TryStar"):
        visit_TryStar = visit_Try  # type: ignore[attr-defined]

    def visit_Name(self, node: ast.Name) -> None:  # noqa: N802
        if isinstance(node.ctx, ast.Load):
            self.used.add(node.id)


def _collect_dunder_all(tree: ast.AST) -> set[str]:
    """收集 ``__all__ = [...]`` 中声明的导出名称。"""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name) and target.id == "__all__":
                    value = node.value
                    if isinstance(value, (ast.List, ast.Tuple, ast.Set)):
                        for elt in value.elts:
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                names.add(elt.value)
    return names


# ---------------------------------------------------------------------------
# 语法树层面的代码异味
# ---------------------------------------------------------------------------
def _exception_names(node: ast.AST) -> set[str]:
    if isinstance(node, ast.Name):
        return {node.id}
    if isinstance(node, ast.Attribute):
        return {node.attr}
    if isinstance(node, ast.Tuple):
        result: set[str] = set()
        for elt in node.elts:
            result |= _exception_names(elt)
        return result
    return set()


class _SmellVisitor(ast.NodeVisitor):
    def __init__(self, path: str) -> None:
        self.path = path
        self.smells: list[Smell] = []

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:  # noqa: N802
        if node.type is None:
            self.smells.append(
                Smell(
                    rule_id="bare_except",
                    severity=RULES["bare_except"].severity,
                    path=self.path,
                    line=node.lineno,
                    message="使用了裸 except:，建议明确捕获具体异常类型",
                )
            )
        else:
            names = _exception_names(node.type)
            if names & _BROAD_EXCEPTIONS:
                self.smells.append(
                    Smell(
                        rule_id="broad_except",
                        severity=RULES["broad_except"].severity,
                        path=self.path,
                        line=node.lineno,
                        message="捕获了过于宽泛的异常类型 Exception/BaseException",
                    )
                )
        self.generic_visit(node)

    def _check_function(self, node: ast.AST) -> None:
        args = node.args
        defaults = list(args.defaults)
        positional = list(getattr(args, "posonlyargs", [])) + list(args.args)
        # defaults 对应最后 len(defaults) 个位置参数
        offset = len(positional) - len(defaults)
        for index, default in enumerate(defaults):
            self._check_default(node, default, positional[offset + index].arg)
        kwonly = list(args.kwonlyargs)
        kw_defaults = list(args.kw_defaults)
        for index, default in enumerate(kw_defaults):
            if default is not None:
                self._check_default(node, default, kwonly[index].arg)
        self.generic_visit(node)

    def _check_default(self, func: ast.AST, default: ast.AST, arg_name: str) -> None:
        is_mutable = isinstance(default, _MUTABLE_NODES)
        if (
            isinstance(default, ast.Call)
            and isinstance(default.func, ast.Name)
            and default.func.id in _MUTABLE_FACTORIES
        ):
            is_mutable = True
        if is_mutable:
            self.smells.append(
                Smell(
                    rule_id="mutable_default",
                    severity=RULES["mutable_default"].severity,
                    path=self.path,
                    line=getattr(default, "lineno", func.lineno),
                    message=f"函数 {func.name} 的参数 {arg_name} 使用了可变默认值",
                    symbol=func.name,
                )
            )

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:  # noqa: N802
        self._check_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:  # noqa: N802
        self._check_function(node)


# ---------------------------------------------------------------------------
# Halstead 度量与可维护性指数
# ---------------------------------------------------------------------------
def compute_halstead(source: str) -> tuple[float, float, float]:
    """基于词法单元近似计算 Halstead 体积、难度与工作量。

    运算符包括所有 OP 词法单元与 Python 关键字；操作数为标识符、数字与字符串。
    返回 ``(volume, difficulty, effort)``。
    """
    operators: list[str] = []
    operands: list[str] = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type in (
                tokenize.ENCODING,
                tokenize.ENDMARKER,
                tokenize.NEWLINE,
                tokenize.NL,
                tokenize.INDENT,
                tokenize.DEDENT,
                tokenize.COMMENT,
            ):
                continue
            if tok.type == tokenize.OP:
                operators.append(tok.string)
            elif tok.type == tokenize.NAME and keyword.iskeyword(tok.string):
                operators.append(tok.string)
            elif tok.type == tokenize.NAME:
                operands.append(tok.string)
            elif tok.type in (tokenize.NUMBER, tokenize.STRING):
                operands.append(tok.string)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return 0.0, 0.0, 0.0

    n1 = len(set(operators))
    n2 = len(set(operands))
    big_n1 = len(operators)
    big_n2 = len(operands)
    vocabulary = n1 + n2
    length = big_n1 + big_n2
    if vocabulary <= 1 or length == 0:
        return 0.0, 0.0, 0.0
    volume = length * math.log2(vocabulary)
    difficulty = (n1 / 2.0) * (big_n2 / n2) if n2 else 0.0
    effort = difficulty * volume
    return volume, difficulty, effort


def maintainability_index(
    halstead_volume: float, complexity: float, sloc: int
) -> float:
    """按 Oman & Hagemeister 公式计算归一化到 0~100 的可维护性指数。"""
    volume = max(halstead_volume, 1.0)
    lines = max(sloc, 1)
    raw = (
        171.0
        - 5.2 * math.log(volume)
        - 0.23 * complexity
        - 16.2 * math.log(lines)
    )
    return max(0.0, min(100.0, raw * 100.0 / 171.0))


@dataclass
class TreeAnalysis:
    """一个目录（或单文件）的静态分析结果。"""

    files: list[FileMetrics] = field(default_factory=list)
    functions: list[FunctionMetrics] = field(default_factory=list)
    smells: list[Smell] = field(default_factory=list)

    def to_snapshot(
        self,
        commit_hash: str = "",
        short_hash: str = "",
        authored_at: Optional[datetime] = None,
        analyzed_at: Optional[datetime] = None,
    ) -> SnapshotMetrics:
        return summarize_snapshot(
            self.files,
            self.functions,
            self.smells,
            commit_hash=commit_hash,
            short_hash=short_hash,
            authored_at=authored_at,
            analyzed_at=analyzed_at or utcnow(),
        )


class AstAnalyzer:
    """AST 静态分析器门面。"""

    def __init__(self, config: Optional[SmellConfig] = None) -> None:
        self.config = config or SmellConfig()

    # -- 单文件 ---------------------------------------------------------
    def analyze_source(
        self, source: str, path: str = "<string>"
    ) -> tuple[FileMetrics, list[FunctionMetrics], list[Smell]]:
        lines = source.splitlines()
        stripped = [line.strip() for line in lines]
        blank_lines = sum(1 for line in stripped if not line)
        comment_lines = sum(1 for line in stripped if line.startswith("#"))
        sloc = len(lines) - blank_lines - comment_lines
        sloc_lines = {
            index
            for index, line in enumerate(stripped, start=1)
            if line and not line.startswith("#")
        }

        metrics = FileMetrics(
            path=path,
            lines=len(lines),
            sloc=max(0, sloc),
            blank_lines=blank_lines,
            comment_lines=comment_lines,
        )
        smells: list[Smell] = []

        try:
            tree = ast.parse(source, filename=path)
        except SyntaxError as exc:
            metrics.parse_error = f"{exc.msg} (line {exc.lineno})"
            smells.append(
                Smell(
                    rule_id="syntax_error",
                    severity=RULES["syntax_error"].severity,
                    path=path,
                    line=exc.lineno or 1,
                    column=exc.offset or 0,
                    message=f"语法错误：{exc.msg}",
                )
            )
            volume, difficulty, effort = compute_halstead(source)
            metrics.halstead_volume = volume
            metrics.halstead_difficulty = difficulty
            metrics.halstead_effort = effort
            metrics.smell_count = len(smells)
            return metrics, [], smells

        # Halstead 与 MI
        volume, difficulty, effort = compute_halstead(source)
        metrics.halstead_volume = volume
        metrics.halstead_difficulty = difficulty
        metrics.halstead_effort = effort

        # 函数与类
        collector = _FunctionCollector()
        collector.visit(tree)
        metrics.functions = len(collector.functions)
        metrics.classes = collector.classes

        functions: list[FunctionMetrics] = []
        total_complexity = 0
        max_complexity = 0
        annotation_total = 0
        annotation_done = 0

        for node, qualname, class_name in collector.functions:
            complexity = compute_complexity(node)
            nesting = compute_nesting(node)
            arg_count, slots, annotated = _argument_stats(node, class_name)
            annotation_total += slots
            annotation_done += annotated
            end_lineno = getattr(node, "end_lineno", None) or node.lineno
            func_sloc = sum(
                1 for line_no in range(node.lineno, end_lineno + 1) if line_no in sloc_lines
            )
            has_doc = ast.get_docstring(node, clean=False) is not None
            has_return = getattr(node, "returns", None) is not None
            functions.append(
                FunctionMetrics(
                    name=node.name,
                    qualname=qualname,
                    lineno=node.lineno,
                    end_lineno=end_lineno,
                    sloc=func_sloc,
                    complexity=complexity,
                    nesting=nesting,
                    args_count=arg_count,
                    has_docstring=has_doc,
                    has_return_annotation=has_return,
                    class_name=class_name,
                    path=path,
                )
            )
            total_complexity += complexity
            max_complexity = max(max_complexity, complexity)

            if complexity > self.config.max_complexity:
                smells.append(
                    Smell(
                        rule_id="high_complexity",
                        severity=RULES["high_complexity"].severity,
                        path=path,
                        line=node.lineno,
                        message=(
                            f"函数 {qualname} 的圈复杂度为 {complexity}，"
                            f"超过阈值 {self.config.max_complexity}"
                        ),
                        symbol=qualname,
                    )
                )
            if func_sloc > self.config.max_function_sloc:
                smells.append(
                    Smell(
                        rule_id="long_function",
                        severity=RULES["long_function"].severity,
                        path=path,
                        line=node.lineno,
                        message=(
                            f"函数 {qualname} 有 {func_sloc} 行有效代码，"
                            f"超过阈值 {self.config.max_function_sloc}"
                        ),
                        symbol=qualname,
                    )
                )
            if nesting > self.config.max_nesting:
                smells.append(
                    Smell(
                        rule_id="deep_nesting",
                        severity=RULES["deep_nesting"].severity,
                        path=path,
                        line=node.lineno,
                        message=(
                            f"函数 {qualname} 的最大嵌套深度为 {nesting}，"
                            f"超过阈值 {self.config.max_nesting}"
                        ),
                        symbol=qualname,
                    )
                )
            if arg_count > self.config.max_args:
                smells.append(
                    Smell(
                        rule_id="too_many_arguments",
                        severity=RULES["too_many_arguments"].severity,
                        path=path,
                        line=node.lineno,
                        message=(
                            f"函数 {qualname} 有 {arg_count} 个参数，"
                            f"超过阈值 {self.config.max_args}"
                        ),
                        symbol=qualname,
                    )
                )

        metrics.functions = len(functions)
        metrics.complexity_total = total_complexity
        metrics.complexity_avg = (
            total_complexity / len(functions) if functions else 0.0
        )
        metrics.complexity_max = max_complexity
        metrics.annotation_coverage = (
            annotation_done * 100.0 / annotation_total if annotation_total else 100.0
        )

        documented = collector.function_docs + collector.class_docs
        symbols = len(functions) + collector.classes
        metrics.docstring_coverage = documented * 100.0 / symbols if symbols else 100.0

        metrics.maintainability_index = maintainability_index(
            volume, metrics.complexity_avg, metrics.sloc
        )

        # 语法树异味规则
        smell_visitor = _SmellVisitor(path)
        smell_visitor.visit(tree)
        smells.extend(smell_visitor.smells)

        # import 相关规则
        import_visitor = _ImportVisitor()
        import_visitor.visit(tree)
        metrics.imports = import_visitor.records
        for line_no in import_visitor.star_lines:
            smells.append(
                Smell(
                    rule_id="star_import",
                    severity=RULES["star_import"].severity,
                    path=path,
                    line=line_no,
                    message="使用了通配符导入（from ... import *）",
                )
            )
        exported = _collect_dunder_all(tree)
        is_package_init = path.replace("\\", "/").endswith("__init__.py")
        for binding in import_visitor.bindings:
            if binding.in_try:
                continue
            if binding.bound in import_visitor.used or binding.bound in exported:
                continue
            if is_package_init:
                # __init__.py 中的导入常用于对外 re-export，不按未使用处理
                continue
            source_line = lines[binding.lineno - 1] if 0 < binding.lineno <= len(lines) else ""
            if "# noqa" in source_line.lower():
                continue
            smells.append(
                Smell(
                    rule_id="unused_import",
                    severity=RULES["unused_import"].severity,
                    path=path,
                    line=binding.lineno,
                    message=f"导入的名称 {binding.bound} 未被使用（来源：{binding.source}）",
                    symbol=binding.bound,
                )
            )

        # 注释中的待办标记
        if self.config.enable_todo:
            for line_no, line in enumerate(lines, start=1):
                match = _TODO_RE.search(line)
                if match:
                    smells.append(
                        Smell(
                            rule_id="todo_comment",
                            severity=RULES["todo_comment"].severity,
                            path=path,
                            line=line_no,
                            message=f"存在待办标记 {match.group(1)}，请确认是否已处理",
                            column=match.start() + 1,
                        )
                    )

        smells.sort(key=lambda s: (s.line, s.rule_id, s.message))
        metrics.smell_count = len(smells)
        return metrics, functions, smells

    def analyze_file(self, file_path: str | Path) -> TreeAnalysis:
        path = Path(file_path)
        source = read_python_source(path)
        metrics, functions, smells = self.analyze_source(source, path=path.name)
        return TreeAnalysis(files=[metrics], functions=functions, smells=smells)

    # -- 目录 -----------------------------------------------------------
    def analyze_tree(
        self,
        root: str | Path,
        exclude: Optional[Iterable[str]] = None,
        base_dir: Optional[str | Path] = None,
    ) -> TreeAnalysis:
        """递归分析目录下所有 ``.py`` 文件。

        ``base_dir`` 用于计算展示路径（例如 git 归档解压目录以仓库根为基准）。
        """
        root_path = Path(root)
        base = Path(base_dir) if base_dir is not None else root_path
        patterns = list(exclude or [])
        result = TreeAnalysis()

        if root_path.is_file():
            candidates = [root_path]
        else:
            candidates = sorted(root_path.rglob("*.py"))

        for file_path in candidates:
            try:
                rel = file_path.relative_to(base)
            except ValueError:
                rel = Path(file_path.name)
            parts = set(rel.parts[:-1])
            if parts & DEFAULT_EXCLUDED_DIRS:
                continue
            rel_posix = to_posix(rel)
            if any(fnmatch(rel_posix, pattern) or fnmatch(part, pattern) for pattern in patterns for part in rel.parts):
                continue
            if not file_path.is_file():
                continue
            try:
                source = read_python_source(file_path)
            except OSError as exc:
                metrics = FileMetrics(path=rel_posix, parse_error=f"无法读取文件：{exc}")
                result.files.append(metrics)
                result.smells.append(
                    Smell("syntax_error", "error", rel_posix, 1, f"无法读取文件：{exc}")
                )
                continue
            metrics, functions, smells = self.analyze_source(source, path=rel_posix)
            result.files.append(metrics)
            result.functions.extend(functions)
            result.smells.extend(smells)

        result.files.sort(key=lambda f: f.path)
        result.functions.sort(key=lambda f: (f.qualname, f.lineno))
        result.smells.sort(key=lambda s: (s.path, s.line, s.rule_id))
        return result


def summarize_snapshot(
    files: list[FileMetrics],
    functions: list[FunctionMetrics],
    smells: list[Smell],
    commit_hash: str = "",
    short_hash: str = "",
    authored_at: Optional[datetime] = None,
    analyzed_at: Optional[datetime] = None,
) -> SnapshotMetrics:
    """将文件级结果聚合为项目快照级指标。"""
    total_sloc = sum(f.sloc for f in files)
    total_functions = sum(f.functions for f in files)
    total_classes = sum(f.classes for f in files)
    complexity_total = sum(f.complexity_total for f in files)
    max_complexity = max((f.complexity_max for f in files), default=0)

    doc_weight = sum(f.functions + f.classes for f in files)
    if doc_weight:
        doc_cov = (
            sum(f.docstring_coverage * (f.functions + f.classes) for f in files)
            / doc_weight
        )
    else:
        doc_cov = 100.0

    ann_weight = sum(f.functions for f in files)
    if ann_weight:
        ann_cov = sum(f.annotation_coverage * f.functions for f in files) / ann_weight
    else:
        ann_cov = 100.0

    mi_values = [f.maintainability_index for f in files if f.parse_error is None]
    mean_mi = sum(mi_values) / len(mi_values) if mi_values else 100.0

    return SnapshotMetrics(
        commit_hash=commit_hash,
        short_hash=short_hash,
        authored_at=authored_at,
        analyzed_at=analyzed_at or utcnow(),
        python_files=len(files),
        total_lines=sum(f.lines for f in files),
        sloc=total_sloc,
        functions=total_functions,
        classes=total_classes,
        avg_complexity=complexity_total / total_functions if total_functions else 0.0,
        max_complexity=max_complexity,
        mean_mi=mean_mi,
        docstring_coverage=doc_cov,
        annotation_coverage=ann_cov,
        smell_count=len(smells),
        parse_error_count=sum(1 for f in files if f.parse_error),
        total_halstead_volume=sum(f.halstead_volume for f in files),
        file_metrics=list(files),
        function_metrics=list(functions),
        smells=list(smells),
    )
