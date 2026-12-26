"""代码异味规则清单与阈值配置。"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RuleDefinition:
    rule_id: str
    name_zh: str
    severity: str
    description: str


# 规则编号与 models.SEVERITY_LABELS 中的级别一一对应
RULES: dict[str, RuleDefinition] = {
    "bare_except": RuleDefinition(
        "bare_except", "裸 except", "error",
        "使用不带异常类型的 except:，会捕获 KeyboardInterrupt/SystemExit 并掩盖真实错误。",
    ),
    "broad_except": RuleDefinition(
        "broad_except", "过宽异常捕获", "warning",
        "直接捕获 Exception/BaseException，容易吞掉本应暴露的编程错误。",
    ),
    "mutable_default": RuleDefinition(
        "mutable_default", "可变默认参数", "warning",
        "函数参数默认值使用 list/dict/set 字面量，多次调用会共享同一对象。",
    ),
    "star_import": RuleDefinition(
        "star_import", "通配符导入", "warning",
        "使用 from ... import *，污染命名空间并妨碍静态分析。",
    ),
    "unused_import": RuleDefinition(
        "unused_import", "未使用的导入", "warning",
        "导入的名称在文件内从未被引用，增加阅读负担与加载开销。",
    ),
    "high_complexity": RuleDefinition(
        "high_complexity", "圈复杂度过高", "warning",
        "函数的 McCabe 圈复杂度超过阈值（默认 10）。",
    ),
    "long_function": RuleDefinition(
        "long_function", "函数过长", "warning",
        "函数有效代码行数超过阈值（默认 50 行）。",
    ),
    "deep_nesting": RuleDefinition(
        "deep_nesting", "嵌套过深", "warning",
        "函数内控制结构最大嵌套层数超过阈值（默认 4 层）。",
    ),
    "too_many_arguments": RuleDefinition(
        "too_many_arguments", "参数过多", "warning",
        "函数位置参数与关键字参数总数超过阈值（默认 5 个，不含 self/cls）。",
    ),
    "todo_comment": RuleDefinition(
        "todo_comment", "待办注释", "info",
        "源码中存在 TODO/FIXME/HACK/XXX 标记，提示未完成或需复核的逻辑。",
    ),
    "syntax_error": RuleDefinition(
        "syntax_error", "语法错误", "error",
        "当前 Python 版本无法解析该文件，可能使用了不兼容语法或文件已损坏。",
    ),
}

RULE_ORDER = list(RULES.keys())


@dataclass
class SmellConfig:
    """阈值配置，可由命令行或配置文件覆盖。"""

    max_complexity: int = 10
    max_function_sloc: int = 50
    max_nesting: int = 4
    max_args: int = 5
    enable_todo: bool = True

    def enabled_rules(self) -> dict[str, RuleDefinition]:
        result = dict(RULES)
        if not self.enable_todo:
            result.pop("todo_comment", None)
        return result
