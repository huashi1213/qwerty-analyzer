"""qwerty — 基于 AST 与 Git 历史的 Python 开源项目演化分析工具。

本包提供四个层次的公开接口：

* :mod:`qwerty.ast_analyzer` —— 单文件/目录的 AST 静态度量与代码异味检测；
* :mod:`qwerty.git_reader`  —— 通过 git 命令行读取提交历史与历史快照；
* :mod:`qwerty.engine`      —— 将历史分析与快照分析组合成一次完整分析；
* :mod:`qwerty.storage`     —— 以 SQLite 数据库 ``qwerty`` 持久化分析结果。
"""

__version__ = "1.0.0"
__all__ = ["__version__"]
