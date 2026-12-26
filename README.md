# qwerty-analyzer

**基于 AST 与 Git 历史的 Python 开源项目演化分析工具**

2026 年《开源软件基础》课程大作业项目。工具以本地 Git 仓库为输入，结合 Python 标准库 `ast` 的静态分析与 Git 提交历史挖掘，量化项目的代码规模、复杂度、可维护性、代码异味、提交类型、缺陷修复活动、热点文件与模块依赖演化，并生成 Markdown / 自包含 HTML 分析报告。

> 命名要求：项目中的数据库名称为 **qwerty**（SQLite 文件为 `qwerty.db`），核心数据访问类为 `qwerty.qwerty`，示例数据表均以 `qwerty_` 为前缀。

## 功能特性

- **Git 历史挖掘**：读取提交历史、逐文件增删行、作者、标签；基于 Conventional Commits 前缀与中英文关键词识别提交类别，计算缺陷修复提交占比。
- **AST 静态度量**：物理行 / SLOC / 注释行、函数与类数量、McCabe 圈复杂度、最大嵌套深度、Halstead 体积/难度/工作量、可维护性指数（MI）、文档字符串覆盖率、类型注解覆盖率。
- **10 类代码异味规则**：裸 `except`、过宽异常捕获、可变默认参数、通配符导入、未使用导入、圈复杂度超阈值、函数过长、嵌套过深、参数过多、TODO/FIXME 注释；无法解析的文件单独记录语法错误。
- **历史快照演化**：在非合并提交中均匀抽样（始终包含最早提交和 HEAD），逐个快照计算聚合指标，刻画规模、复杂度、MI、文档/注解覆盖率与异味数量的演化趋势。
- **热点风险评分**：综合 churn、最大圈复杂度与修复触及次数，给出 0~100 的 Python 文件风险指数。
- **模块依赖分析**：解析绝对/相对 import，构建内部模块依赖图，使用 NetworkX 计算 fan-in、fan-out、PageRank 与循环依赖。
- **多维报告**：输出 Markdown、自包含 HTML（图片以 data URI 内嵌）、`summary.json` 与 Matplotlib 图表。
- **SQLite 持久化**：结果写入 `qwerty.db`，支持重新生成报告、横向比较两个版本。
- **仅依赖 Python 标准库 + 少量开源库**：核心分析全部使用 `ast`、`tokenize`、`sqlite3`、`subprocess`、`unittest`；依赖图使用 `networkx`，绘图使用 `matplotlib`，均为课程允许使用的开源软件。

## 环境要求

- Python 3.10 及以上（开发环境 Python 3.11）
- Git 命令行工具（需已加入 `PATH`）
- 第三方库（仅报告图表与依赖图需要）：

```bash
pip install -r requirements.txt
```

## 快速开始

```bash
# 1. 构造演示仓库（确定性生成 36 次提交的 mini_ledger 项目）
python scripts/make_demo_repo.py --force

# 2. 完整分析：历史 + 8 个快照 + SQLite + 报告 + 图表
python -m qwerty analyze examples/demo_repo --db examples/qwerty_demo.db --name mini_ledger \
    --out examples/reports/mini_ledger --snapshots 8

# 3. 查看结果
#    examples/reports/mini_ledger/report.md
#    examples/reports/mini_ledger/report.html
#    examples/reports/mini_ledger/summary.json
```

也可以直接运行全部实验（演示仓库 + click / jinja2 / flask 真实项目 + 自举分析）：

```bash
python scripts/run_experiments.py
```

## 命令行用法

| 子命令 | 作用 | 示例 |
| --- | --- | --- |
| `analyze` | 分析 Git 仓库并生成报告 | `python -m qwerty analyze <repo> --snapshots 8` |
| `report` | 从 `qwerty.db` 重新生成报告 | `python -m qwerty report --name mini_ledger` |
| `metrics` | 分析目录或单个文件的静态度量 | `python -m qwerty metrics qwerty --json out.json` |
| `smells` | 检测代码异味 | `python -m qwerty smells <path> --severity error` |
| `diff` | 比较两个提交的度量差异 | `python -m qwerty diff <repo> v1.0 HEAD` |
| `history` | 只统计提交历史（不做 AST 分析） | `python -m qwerty history <repo> --top 10` |
| `repos` | 列出数据库中的仓库 | `python -m qwerty repos --db qwerty.db` |
| `init-db` | 初始化 `qwerty` 数据库 | `python -m qwerty init-db --db qwerty.db` |

完整参数可通过 `python -m qwerty <子命令> --help` 查看。

常用选项：

- `--db PATH`：数据库路径，默认 `qwerty.db`；
- `--snapshots N`：历史快照数量，默认 8；
- `--since / --until`：限定提交时间范围；
- `--exclude PATTERN`：排除路径或目录（可重复）；
- `--max-complexity / --max-function-sloc / --max-nesting / --max-args`：代码异味阈值；
- `--no-charts`：跳过图表生成；
- `--json PATH`：`metrics` / `smells` / `diff` / `history` 的机器可读输出。

## 项目结构

```text
qwerty-analyzer/
├── qwerty/
│   ├── __init__.py          # 包信息
│   ├── __main__.py          # python -m qwerty 入口
│   ├── cli.py               # argparse 命令行
│   ├── models.py            # 数据类（CommitInfo、FileMetrics、Smell 等）
│   ├── rules.py             # 代码异味规则清单与阈值配置
│   ├── ast_analyzer.py      # AST 度量、复杂度、Halstead、MI、异味检测
│   ├── dependency.py        # import 解析与 NetworkX 依赖图
│   ├── git_reader.py        # git log / ls-tree / archive 封装
│   ├── history.py           # 提交分类、月度统计、churn、热点评分
│   ├── engine.py            # 分析流水线（抽样、快照、diff）
│   ├── storage.py           # 类 qwerty：SQLite DAO（qwerty.db）
│   ├── charts.py            # Matplotlib 图表
│   ├── report.py            # Markdown / HTML / summary.json 报告
│   └── utils.py             # 编码探测、安全除法等
├── tests/                   # unittest 单元测试（63 个用例）
├── scripts/
│   ├── make_demo_repo.py    # 构造演示仓库 mini_ledger
│   └── run_experiments.py   # 运行全部实验并输出摘要
├── examples/
│   ├── reports/mini_ledger/ # 演示报告（Markdown / HTML / 图表 / JSON）
│   ├── experiment_summary.json
│   ├── click_metrics.json
│   ├── jinja2_metrics.json
│   ├── flask_metrics.json
│   └── qwerty_metrics.json
├── docs/                    # 大作业文档（docx / md）与架构图
├── requirements.txt
├── pyproject.toml
└── LICENSE
```

## 测试

```bash
python -m unittest discover -s tests -v
```

测试覆盖 AST 度量与全部异味规则、提交分类与统计、依赖图与循环检测、SQLite 存取与级联删除、Git 读取（含合并提交与快照导出）、分析流水线、报告生成及命令行参数。需要 Git 的用例在缺少 `git` 时自动跳过。

## 分析口径

- **SLOC**：物理行数减去空行和以 `#` 开头的整行注释；多行字符串（含文档字符串）计为代码行。
- **圈复杂度（McCabe）**：函数基线为 1；每个 `if`、`for`、`while`、`except`、条件表达式、布尔运算的额外操作数、推导式 `if`、`match case` 各加 1；嵌套函数单独计算。
- **嵌套深度**：函数体内 `if/for/while/with/try/match` 的最大嵌套层数，`elif` 链不重复计深。
- **Halstead 体积**：基于 `tokenize` 统计运算符与操作数，`V = N × log2(n)`。
- **可维护性指数**：`MI = max(0, (171 − 5.2·ln(V) − 0.23·CC_avg − 16.2·ln(SLOC)) × 100 / 171)`；参考 Radon 分级：≥20 高、10~20 中、<10 低。
- **修复提交**：优先识别 `fix:` 等 Conventional Commits 前缀，否则使用修复类中英文关键词；合并提交不计入修复占比。
- **热点风险**：`100 × (0.5·norm(churn) + 0.3·norm(CC_max) + 0.2·norm(fix_touches))`，各分量按候选文件最大值归一化。

## 主要实验结果（详情见 `examples/experiment_summary.json` 与 `docs/`）

| 项目 | Python 文件 | SLOC | 平均 CC | 最大 CC | 平均 MI | 文档覆盖 | 注解覆盖 | 异味数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| mini_ledger（演示仓库，最新快照） | 18 | 524 | 1.66 | 13 | 52.6 | 20.6% | 59.4% | 4 |
| click 8.4.1 | 17 | 8888 | 3.22 | 47 | 17.0 | 39.0% | 99.5% | 100 |
| jinja2 3.1.6 | 25 | 11094 | 2.72 | 43 | 23.4 | 50.6% | 98.5% | 119 |
| flask 3.1.3 | 24 | 6744 | 2.56 | 22 | 26.5 | 60.9% | 99.7% | 37 |
| qwerty（自举分析） | 14 | 4076 | 4.22 | 48 | 25.9 | 32.3% | 96.4% | 48 |

> 演示仓库 `mini_ledger` 由 `scripts/make_demo_repo.py` 确定性构造，仅用于验证工具流程，不代表真实开源项目数据。click / jinja2 / flask 为当前 Python 环境中安装的真实开源项目快照，不包含其 Git 历史。

## 已知局限

- `unused_import` 为基于名称使用的启发式规则，已跳过 `__init__.py`、`try` 块内导入与带 `# noqa` 的行，但仍可能对动态引用、字符串形式类型注解产生误报。
- 修复提交识别基于提交信息，未实现完整 SZZ 算法回溯引入缺陷的提交。
- 快照分析按提交全量重新计算，未利用文件级增量缓存；对超大仓库建议通过 `--snapshots` 与 `--exclude` 控制规模。
- 未解析跨仓库、动态 import 与条件导入的依赖关系。

## 提交前需要完成的事项

1. **填写组员信息**：打开 `docs/大作业报告.docx`，在封面信息表与附录 A 的“（请填写）”处填入真实姓名、学号、分工与贡献占比；组员少于 5 人时删除多余行。若同时使用 Markdown 版本，请同步修改 `docs/大作业报告.md` 并重新执行 `python scripts/build_doc.py`。
2. **更新目录**：DOCX 中的目录是 Word 域，首次打开时按提示“更新域”，或全选后按 `F9` 生成带页码的目录。
3. **GitHub 提交**：由组长创建仓库并邀请组员，每位成员使用自己的 GitHub 账号在功能分支提交并合并，保留真实提交记录；本仓库未由工具自动创建远端。
4. **提交材料**：电子版（`docs/大作业报告.docx`、可选的 Markdown 版与 `examples/reports/`）发送至助教邮箱；纸质版打印 DOCX；GitHub 仓库公开并打标签 `v1.0`。

## 许可

本项目采用 MIT License，详见 `LICENSE`。
