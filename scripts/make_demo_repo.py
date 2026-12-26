#!/usr/bin/env python3
"""构造用于验证 qwerty-analyzer 的演示 Git 仓库。

演示仓库 mini_ledger 的 35 次提交全部由本脚本确定性生成（固定作者、日期与
提交信息），用于展示工具的完整分析流程。它不是任何真实开源项目的代码，
也不应被当作真实项目的历史数据引用。

用法::

    python scripts/make_demo_repo.py [--dest examples/demo_repo] [--force]
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

AUTHORS = [
    ("Lin Wei", "lin.wei@example.com"),
    ("Chen Yu", "chen.yu@example.com"),
    ("Maya Zhou", "maya.zhou@example.com"),
]

ROOT = Path(__file__).resolve().parent.parent


def replace_once(text: str, old: str, new: str) -> str:
    if old not in text:
        raise AssertionError(f"replacement target not found:\n{old[:200]}")
    return text.replace(old, new, 1)


# ---------------------------------------------------------------------------
# 源文件内容
# ---------------------------------------------------------------------------
README_V1 = """# mini_ledger

A small personal finance ledger used as the demo repository for qwerty-analyzer.
"""

README_V2 = """# mini_ledger

A small personal finance ledger used as the demo repository for qwerty-analyzer.

## Usage

```bash
python -m mini_ledger --db ledger.db add --date 2025-02-01 --amount -12.50 --category food --memo lunch
python -m mini_ledger --db ledger.db list
python -m mini_ledger --db ledger.db balance --month 2025-02
```
"""

README_V3 = """# mini_ledger

A small personal finance ledger used as the demo repository for qwerty-analyzer.

## Usage

```bash
# add and list transactions
python -m mini_ledger --db ledger.db add --date 2025-02-01 --amount -12.50 --category food --memo lunch
python -m mini_ledger --db ledger.db list

# export / import CSV
python -m mini_ledger --db ledger.db export --output february.csv
python -m mini_ledger --db ledger.db import-csv --file february.csv

# monthly report (text or json)
python -m mini_ledger --db ledger.db report --month 2025-02 --format json

# budgets
python -m mini_ledger --db ledger.db set-budget --category food --limit 300
python -m mini_ledger --db ledger.db budget --month 2025-02
```
"""

README_V4 = """# mini_ledger

A small personal finance ledger used as the demo repository for qwerty-analyzer.

Version 1.0.0

## Features

- SQLite backed transactions and budgets
- Monthly summaries in plain text or JSON
- CSV import and export
- Recurring transaction rules
- Budget alerts

## Usage

```bash
# add and list transactions
python -m mini_ledger --db ledger.db add --date 2025-02-01 --amount -12.50 --category food --memo lunch
python -m mini_ledger --db ledger.db list

# export / import CSV
python -m mini_ledger --db ledger.db export --output february.csv
python -m mini_ledger --db ledger.db import-csv --file february.csv

# monthly report (text or json)
python -m mini_ledger --db ledger.db report --month 2025-02 --format json

# budgets
python -m mini_ledger --db ledger.db set-budget --category food --limit 300
python -m mini_ledger --db ledger.db budget --month 2025-02
```

## Tests

```bash
python -m unittest discover -s tests -v
```
"""

INIT_V1 = '''"""mini_ledger: a tiny personal finance ledger."""

__version__ = "0.1.0"
'''

INIT_FINAL = '''"""mini_ledger: a tiny personal finance ledger."""

__version__ = "1.0.0"
'''

MODELS = '''"""Data models for the mini_ledger package."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional


CATEGORIES = ("food", "transport", "rent", "salary", "other")


@dataclass
class Transaction:
    """A single income or expense entry."""

    occurred_on: date
    amount: float
    category: str
    memo: str = ""
    account: str = "default"
    id: Optional[int] = None


@dataclass
class Budget:
    """A monthly spending limit for one category."""

    category: str
    limit: float
'''

STORAGE_V1 = '''"""SQLite storage for transactions."""
from __future__ import annotations

import sqlite3
from datetime import date
from typing import Optional

from .models import Transaction

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_on TEXT NOT NULL,
    amount REAL NOT NULL,
    category TEXT NOT NULL,
    memo TEXT NOT NULL DEFAULT '',
    account TEXT NOT NULL DEFAULT 'default'
);
"""


class Storage:
    """A small wrapper around a sqlite3 connection."""

    def __init__(self, path: str = ":memory:") -> None:
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def add(self, tx: Transaction) -> int:
        cursor = self.conn.execute(
            "INSERT INTO transactions (occurred_on, amount, category, memo, account) "
            "VALUES (?, ?, ?, ?, ?)",
            (tx.occurred_on.isoformat(), tx.amount, tx.category, tx.memo, tx.account),
        )
        self.conn.commit()
        return int(cursor.lastrowid)

    def list(self, month: Optional[str] = None, category: Optional[str] = None) -> list[Transaction]:
        sql = "SELECT * FROM transactions"
        clauses = []
        params = []
        if month:
            clauses.append("substr(occurred_on, 1, 7) = ?")
            params.append(month)
        if category:
            clauses.append("category = ?")
            params.append(category)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY occurred_on, id"
        rows = self.conn.execute(sql, params).fetchall()
        return [
            Transaction(
                id=row["id"],
                occurred_on=date.fromisoformat(row["occurred_on"]),
                amount=row["amount"],
                category=row["category"],
                memo=row["memo"],
                account=row["account"],
            )
            for row in rows
        ]

    def delete(self, tx_id: int) -> bool:
        cursor = self.conn.execute("DELETE FROM transactions WHERE id = ?", (tx_id,))
        self.conn.commit()
        return cursor.rowcount > 0

    def close(self) -> None:
        self.conn.close()
'''

STORAGE_V2 = replace_once(
    STORAGE_V1,
    '''SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (''',
    '''SCHEMA = """
CREATE TABLE IF NOT EXISTS budgets (
    category TEXT PRIMARY KEY,
    limit_amount REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS transactions (''',
)
STORAGE_V2 = replace_once(
    STORAGE_V2,
    '''    def delete(self, tx_id: int) -> bool:''',
    '''    def set_budget(self, category: str, limit: float) -> None:
        self.conn.execute(
            "INSERT INTO budgets (category, limit_amount) VALUES (?, ?) "
            "ON CONFLICT(category) DO UPDATE SET limit_amount = excluded.limit_amount",
            (category, limit),
        )
        self.conn.commit()

    def get_budget(self, category: str) -> Optional[float]:
        row = self.conn.execute(
            "SELECT limit_amount FROM budgets WHERE category = ?", (category,)
        ).fetchone()
        return float(row["limit_amount"]) if row else None

    def delete(self, tx_id: int) -> bool:''',
)
STORAGE_V3 = replace_once(
    STORAGE_V2,
    '''    account TEXT NOT NULL DEFAULT 'default'
);
"""''',
    '''    account TEXT NOT NULL DEFAULT 'default'
);

CREATE INDEX IF NOT EXISTS idx_transactions_date ON transactions (occurred_on);
"""''',
)

UTILS_V1 = '''"""Small shared helpers."""
from __future__ import annotations

from datetime import date


def parse_date(text: str) -> date:
    """Parse an ISO date string such as ``2025-01-31``."""
    return date.fromisoformat(text.strip())


def format_money(value: float) -> str:
    """Format an amount with two decimal places."""
    if not value:
        return ""
    return f"{value:.2f}"


def month_prefix(value: date) -> str:
    """Return ``YYYY-MM`` for a date."""
    return value.strftime("%Y-%m")
'''

UTILS_V2 = replace_once(
    UTILS_V1,
    '''def parse_date(text: str) -> date:
    """Parse an ISO date string such as ``2025-01-31``."""
    return date.fromisoformat(text.strip())''',
    '''def parse_date(text: str) -> date:
    """Parse an ISO date string such as ``2025-01-31``."""
    cleaned = text.strip()
    try:
        return date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(f"invalid date: {text!r}") from exc''',
)
UTILS_V3 = replace_once(
    UTILS_V2,
    '''def format_money(value: float) -> str:''',
    '''def try_parse_date(text: str) -> date | None:
    """Parse a date, returning ``None`` instead of raising on bad input."""
    try:
        return parse_date(text)
    except (ValueError, TypeError):
        return None


def format_money(value: float) -> str:''',
)
UTILS_V4 = replace_once(
    UTILS_V3,
    '''def format_money(value: float) -> str:
    """Format an amount with two decimal places."""
    if not value:
        return ""
    return f"{value:.2f}"''',
    '''def format_money(value: float) -> str:
    """Format an amount with two decimal places."""
    return f"{value:.2f}"''',
)

SERVICE_V1 = '''"""Business logic for ledger operations."""
from __future__ import annotations

from datetime import date
from typing import Optional

from .models import Transaction
from .storage import Storage


class LedgerService:
    """High level operations used by the CLI and tests."""

    def __init__(self, storage: Storage) -> None:
        self.storage = storage

    def add_transaction(self, occurred_on: date, amount: float, category: str,
                        memo: str = "", account: str = "default") -> Transaction:
        if amount == 0:
            raise ValueError("amount must be non-zero")
        if not category:
            raise ValueError("category is required")
        transaction = Transaction(
            occurred_on=occurred_on,
            amount=amount,
            category=category,
            memo=memo,
            account=account,
        )
        transaction.id = self.storage.add(transaction)
        return transaction

    def balance(self, month: Optional[str] = None) -> float:
        rows = self.storage.list(month=month)
        if not rows:
            return None
        return sum(row.amount for row in rows)

    def monthly_summary(self, month: str) -> dict[str, float]:
        summary: dict[str, float] = {}
        for row in self.storage.list(month=month):
            summary[row.category] = summary.get(row.category, 0.0) + row.amount
        return summary

    def delete_transaction(self, tx_id: int) -> bool:
        return self.storage.delete(tx_id)
'''

SERVICE_V2 = replace_once(
    SERVICE_V1,
    '''        if not rows:
            return None''',
    '''        if not rows:
            return 0.0''',
)
SERVICE_V3 = replace_once(
    SERVICE_V2,
    '''    def add_transaction(self, occurred_on: date, amount: float, category: str,
                        memo: str = "", account: str = "default") -> Transaction:
        if amount == 0:
            raise ValueError("amount must be non-zero")
        if not category:''',
    '''    @staticmethod
    def _validate_amount(amount: float) -> None:
        if amount == 0:
            raise ValueError("amount must be non-zero")

    def add_transaction(self, occurred_on: date, amount: float, category: str,
                        memo: str = "", account: str = "default") -> Transaction:
        self._validate_amount(amount)
        if not category:''',
)
SERVICE_V4 = replace_once(
    SERVICE_V3,
    '''            summary[row.category] = summary.get(row.category, 0.0) + row.amount
        return summary''',
    '''            summary[row.category] = summary.get(row.category, 0.0) + row.amount
        return {category: round(value, 2) for category, value in summary.items()}''',
)
SERVICE_V5 = replace_once(
    SERVICE_V4,
    '''        for row in self.storage.list(month=month):
            summary[row.category] = summary.get(row.category, 0.0) + row.amount''',
    '''        for row in self.storage.list(month=month):
            category = row.category or "uncategorized"
            summary[category] = summary.get(category, 0.0) + row.amount''',
)
SERVICE_V6 = replace_once(
    SERVICE_V5,
    '''    def delete_transaction(self, tx_id: int) -> bool:''',
    '''    def list_transactions(self, month: Optional[str] = None,
                          category: Optional[str] = None) -> list[Transaction]:
        return self.storage.list(month=month, category=category)

    def delete_transaction(self, tx_id: int) -> bool:''',
)

EXPORT_PY = '''"""CSV export helper."""
from __future__ import annotations

import csv
from typing import Iterable

from .models import Transaction

FIELDS = ("id", "occurred_on", "amount", "category", "memo", "account")


def export_transactions(rows: Iterable[Transaction], path: str) -> int:
    """Write transactions to ``path`` and return the number of rows."""
    count = 0
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        for tx in rows:
            writer.writerow(
                {
                    "id": tx.id,
                    "occurred_on": tx.occurred_on.isoformat(),
                    "amount": tx.amount,
                    "category": tx.category,
                    "memo": tx.memo,
                    "account": tx.account,
                }
            )
            count += 1
    return count
'''

REPORT_V1 = '''"""Monthly report rendering."""
from __future__ import annotations

from .utils import format_money


def render_text(month: str, summary: dict[str, float], total: float) -> str:
    lines = [f"Monthly report for {month}", "-" * 32]
    for category in sorted(summary):
        amount = summary[category]
        lines.append(f"{category:<12} {format_money(amount):>10}")
    lines.append("-" * 32)
    lines.append(f"{'total':<12} {format_money(total):>10}")
    return "\\n".join(lines)
'''
REPORT_V2 = replace_once(
    REPORT_V1,
    '''def render_text(''',
    '''CATEGORY_ORDER = ("food", "transport", "rent", "salary", "other")
_CATEGORY_RANK = {name: index for index, name in enumerate(CATEGORY_ORDER)}


def _category_rank(category: str) -> tuple[int, str]:
    return (_CATEGORY_RANK.get(category, len(CATEGORY_ORDER)), category)


def render_text(''',
)
REPORT_V2 = replace_once(
    REPORT_V2,
    '''    for category in sorted(summary):''',
    '''    for category in sorted(summary, key=_category_rank):''',
)
REPORT_V3 = replace_once(
    REPORT_V2,
    '''from __future__ import annotations

from .utils import format_money''',
    '''from __future__ import annotations

import json

from .utils import format_money''',
)
REPORT_V3 = replace_once(
    REPORT_V3,
    '''    return "\\n".join(lines)''',
    '''    return "\\n".join(lines)


def render_json(month: str, summary: dict[str, float], total: float) -> str:
    payload = {"month": month, "summary": summary, "total": total}
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)''',
)
REPORT_V4 = replace_once(
    REPORT_V3,
    '''def render_json(''',
    '''def build_report(service, month: str, fmt: str = "text") -> str:
    """Load data for ``month`` and render it in the requested format."""
    summary = service.monthly_summary(month)
    total = service.balance(month)
    if fmt == "json":
        return render_json(month, summary, total)
    return render_text(month, summary, total)


def render_json(''',
)

IMPORTER_V1 = '''"""Import transactions from a CSV file."""
from __future__ import annotations

import csv
import os

from .service import LedgerService
from .utils import parse_date

REQUIRED_COLUMNS = ("date", "amount", "category")


def import_csv(path: str, service: LedgerService) -> int:
    count = 0
    with open(path, "r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = set(REQUIRED_COLUMNS) - set(reader.fieldnames)
        if missing:
            raise ValueError(f"missing columns: {sorted(missing)}")
        for row in reader:
            occurred = parse_date(row["date"])
            amount = float(row["amount"])
            service.add_transaction(occurred, amount, row["category"], row.get("memo", ""))
            count += 1
    return count
'''
IMPORTER_V2 = replace_once(
    IMPORTER_V1,
    '''            amount = float(row["amount"])
            service.add_transaction(occurred, amount, row["category"], row.get("memo", ""))''',
    '''            amount = float(row["amount"])
            if amount <= 0:
                raise ValueError("imported amounts must be positive expenses")
            service.add_transaction(occurred, amount, row["category"], row.get("memo", ""))''',
)
IMPORTER_V3 = replace_once(
    IMPORTER_V2,
    '''from .service import LedgerService
from .utils import parse_date''',
    '''from .service import LedgerService
from .utils import try_parse_date''',
)
IMPORTER_V3 = replace_once(
    IMPORTER_V3,
    '''            occurred = parse_date(row["date"])
            amount = float(row["amount"])''',
    '''            occurred = try_parse_date(row.get("date", ""))
            if occurred is None:
                continue
            amount = float(row["amount"])''',
)
IMPORTER_V4 = replace_once(
    IMPORTER_V3,
    '''        reader = csv.DictReader(handle)
        missing = set(REQUIRED_COLUMNS) - set(reader.fieldnames)''',
    '''        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            return 0
        missing = set(REQUIRED_COLUMNS) - set(reader.fieldnames)''',
)

BUDGET_V1 = '''"""Budget checks."""
from __future__ import annotations

from .service import LedgerService


def check_budgets(service: LedgerService, month: str) -> list[dict]:
    """Return one alert dict for every category that reached its limit."""
    alerts: list[dict] = []
    summary = service.monthly_summary(month)
    for category, spent in summary.items():
        limit = service.storage.get_budget(category)
        if limit is not None and spent >= limit:
            alerts.append(
                {
                    "category": category,
                    "spent": spent,
                    "limit": limit,
                    "over": spent - limit,
                }
            )
    return alerts
'''
BUDGET_V2 = replace_once(
    BUDGET_V1,
    '''        if limit is not None and spent >= limit:''',
    '''        if limit is not None and spent > limit:''',
)

RECURRING_V1 = '''"""Recurring transaction rules."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .service import LedgerService


@dataclass
class RecurringRule:
    """A rule that books a transaction on ``day`` of every month."""

    day: int
    amount: float
    category: str
    memo: str = ""


def due_date(rule: RecurringRule, year: int, month: int) -> date:
    """Return the booking date, clamping the day to the 28th."""
    return date(year, month, min(rule.day, 28))


def apply_rules(service: LedgerService, rules: list[RecurringRule],
                year: int, month: int) -> int:
    """Book every rule for the given month and return how many were booked."""
    applied = 0
    for rule in rules:
        service.add_transaction(due_date(rule, year, month), rule.amount, rule.category, rule.memo)
        applied += 1
    return applied
'''
RECURRING_V2 = replace_once(
    RECURRING_V1,
    '''    applied = 0
    for rule in rules:
        service.add_transaction(due_date(rule, year, month), rule.amount, rule.category, rule.memo)
        applied += 1
    return applied''',
    '''    applied = 0
    month_key = f"{year:04d}-{month:02d}"
    existing = {tx.memo for tx in service.storage.list(month=month_key)}
    for rule in rules:
        if rule.memo and rule.memo in existing:
            continue
        service.add_transaction(due_date(rule, year, month), rule.amount, rule.category, rule.memo)
        existing.add(rule.memo)
        applied += 1
    return applied''',
)

CLI_V1 = '''"""Command line interface for mini_ledger."""
from __future__ import annotations

import argparse
import sys

from .service import LedgerService
from .storage import Storage
from .utils import parse_date


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mini-ledger")
    parser.add_argument("--db", default="ledger.db", help="path to the sqlite database")
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="add a new transaction")
    add.add_argument("--date", required=True)
    add.add_argument("--amount", type=float, required=True)
    add.add_argument("--category", required=True)
    add.add_argument("--memo", default="")

    sub.add_parser("list", help="list all transactions")

    balance = sub.add_parser("balance", help="show balance")
    balance.add_argument("--month")

    return parser


def run(args: argparse.Namespace) -> int:
    storage = Storage(args.db)
    service = LedgerService(storage)
    if args.command == "add":
        transaction = service.add_transaction(
            parse_date(args.date), args.amount, args.category, args.memo
        )
        print(f"added transaction #{transaction.id}")
    elif args.command == "list":
        for tx in storage.list():
            print(f"{tx.id:>4} {tx.occurred_on} {tx.amount:>10.2f} {tx.category:<12} {tx.memo}")
    elif args.command == "balance":
        print(f"{service.balance(args.month):.2f}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
'''

CLI_V2 = replace_once(
    CLI_V1,
    '''from .service import LedgerService''',
    '''from .export import export_transactions
from .service import LedgerService''',
)
CLI_V2 = replace_once(
    CLI_V2,
    '''    balance = sub.add_parser("balance", help="show balance")
    balance.add_argument("--month")

    return parser''',
    '''    balance = sub.add_parser("balance", help="show balance")
    balance.add_argument("--month")

    export = sub.add_parser("export", help="export transactions to csv")
    export.add_argument("--output", required=True)

    return parser''',
)
CLI_V2 = replace_once(
    CLI_V2,
    '''    elif args.command == "balance":
        print(f"{service.balance(args.month):.2f}")
    return 0''',
    '''    elif args.command == "balance":
        print(f"{service.balance(args.month):.2f}")
    elif args.command == "export":
        count = export_transactions(storage.list(), args.output)
        print(f"exported {count} transactions to {args.output}")
    return 0''',
)

CLI_V3 = replace_once(
    CLI_V3_SRC := CLI_V2,
    '''from .export import export_transactions''',
    '''from .export import export_transactions
from .report import render_text''',
)
CLI_V3 = replace_once(
    CLI_V3,
    '''    export = sub.add_parser("export", help="export transactions to csv")
    export.add_argument("--output", required=True)

    return parser''',
    '''    export = sub.add_parser("export", help="export transactions to csv")
    export.add_argument("--output", required=True)

    report = sub.add_parser("report", help="render a monthly report")
    report.add_argument("--month", required=True)

    return parser''',
)
CLI_V3 = replace_once(
    CLI_V3,
    '''        print(f"exported {count} transactions to {args.output}")
    return 0''',
    '''        print(f"exported {count} transactions to {args.output}")
    elif args.command == "report":
        summary = service.monthly_summary(args.month)
        print(render_text(args.month, summary, service.balance(args.month)))
    return 0''',
)

CLI_V4 = replace_once(
    CLI_V3,
    '''from .export import export_transactions''',
    '''from .export import export_transactions
from .importer import import_csv''',
)
CLI_V4 = replace_once(
    CLI_V4,
    '''    report = sub.add_parser("report", help="render a monthly report")
    report.add_argument("--month", required=True)

    return parser''',
    '''    report = sub.add_parser("report", help="render a monthly report")
    report.add_argument("--month", required=True)

    import_csv_parser = sub.add_parser("import-csv", help="import transactions from csv")
    import_csv_parser.add_argument("--file", required=True)

    return parser''',
)
CLI_V4 = replace_once(
    CLI_V4,
    '''    elif args.command == "report":
        summary = service.monthly_summary(args.month)
        print(render_text(args.month, summary, service.balance(args.month)))
    return 0''',
    '''    elif args.command == "report":
        summary = service.monthly_summary(args.month)
        print(render_text(args.month, summary, service.balance(args.month)))
    elif args.command == "import-csv":
        count = import_csv(args.file, service)
        print(f"imported {count} transactions from {args.file}")
    return 0''',
)

CLI_V5 = replace_once(
    CLI_V4,
    '''from .export import export_transactions''',
    '''from .budget import check_budgets
from .export import export_transactions''',
)
CLI_V5 = replace_once(
    CLI_V5,
    '''    import_csv_parser = sub.add_parser("import-csv", help="import transactions from csv")
    import_csv_parser.add_argument("--file", required=True)

    return parser''',
    '''    import_csv_parser = sub.add_parser("import-csv", help="import transactions from csv")
    import_csv_parser.add_argument("--file", required=True)

    set_budget = sub.add_parser("set-budget", help="set a monthly budget limit")
    set_budget.add_argument("--category", required=True)
    set_budget.add_argument("--limit", type=float, required=True)

    budget = sub.add_parser("budget", help="show budget alerts for a month")
    budget.add_argument("--month", required=True)

    return parser''',
)
CLI_V5 = replace_once(
    CLI_V5,
    '''    elif args.command == "import-csv":
        count = import_csv(args.file, service)
        print(f"imported {count} transactions from {args.file}")
    return 0''',
    '''    elif args.command == "import-csv":
        count = import_csv(args.file, service)
        print(f"imported {count} transactions from {args.file}")
    elif args.command == "set-budget":
        storage.set_budget(args.category, args.limit)
        print(f"budget for {args.category} set to {args.limit:.2f}")
    elif args.command == "budget":
        alerts = check_budgets(service, args.month)
        if not alerts:
            print("all budgets ok")
        for alert in alerts:
            print(f"{alert['category']}: spent {alert['spent']:.2f} over limit {alert['limit']:.2f}")
    return 0''',
)

CLI_V6 = replace_once(
    CLI_V5,
    '''from .report import render_text''',
    '''from .report import render_json, render_text''',
)
CLI_V6 = replace_once(
    CLI_V6,
    '''    report = sub.add_parser("report", help="render a monthly report")
    report.add_argument("--month", required=True)''',
    '''    report = sub.add_parser("report", help="render a monthly report")
    report.add_argument("--month", required=True)
    report.add_argument("--format", choices=["text", "json"], default="text")''',
)
CLI_V6 = replace_once(
    CLI_V6,
    '''    elif args.command == "report":
        summary = service.monthly_summary(args.month)
        print(render_text(args.month, summary, service.balance(args.month)))''',
    '''    elif args.command == "report":
        summary = service.monthly_summary(args.month)
        total = service.balance(args.month)
        if args.format == "json":
            print(render_json(args.month, summary, total))
        else:
            print(render_text(args.month, summary, total))''',
)

CLI_V7 = replace_once(
    CLI_V6,
    '''def run(args: argparse.Namespace) -> int:
    storage = Storage(args.db)
    service = LedgerService(storage)
    if args.command == "add":''',
    '''def make_service(db_path: str) -> tuple[Storage, LedgerService]:
    storage = Storage(db_path)
    return storage, LedgerService(storage)


def run(args: argparse.Namespace) -> int:
    storage, service = make_service(args.db)
    if args.command == "add":''',
)

CLI_V8 = replace_once(
    CLI_V7,
    '''def run(args: argparse.Namespace) -> int:
    storage, service = make_service(args.db)
    if args.command == "add":''',
    '''def run(args: argparse.Namespace) -> int:
    storage, service = make_service(args.db)
    try:
        return dispatch(args, storage, service)
    finally:
        storage.close()


def dispatch(args: argparse.Namespace, storage: Storage, service: LedgerService) -> int:
    if args.command == "add":''',
)

MAIN_PY = '''"""Entry point for ``python -m mini_ledger``."""
from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
'''

TEST_SERVICE = '''import unittest
from datetime import date

from mini_ledger.service import LedgerService
from mini_ledger.storage import Storage


class LedgerServiceTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.service = LedgerService(self.storage)

    def tearDown(self):
        self.storage.close()

    def test_balance_on_empty_ledger_is_zero(self):
        self.assertEqual(self.service.balance(), 0.0)

    def test_balance_sums_transactions_in_month(self):
        self.service.add_transaction(date(2025, 1, 3), 12.5, "food", "lunch")
        self.service.add_transaction(date(2025, 1, 4), -3.0, "food", "coffee")
        self.service.add_transaction(date(2025, 2, 1), -20.0, "transport")
        self.assertEqual(self.service.balance("2025-01"), 9.5)

    def test_rejects_zero_amount(self):
        with self.assertRaises(ValueError):
            self.service.add_transaction(date(2025, 1, 1), 0, "food")


if __name__ == "__main__":
    unittest.main()
'''

TEST_IMPORTER = '''import os
import tempfile
import unittest
from datetime import date

from mini_ledger.importer import import_csv
from mini_ledger.service import LedgerService
from mini_ledger.storage import Storage


class ImporterTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.service = LedgerService(self.storage)
        self.tempdir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.storage.close()
        self.tempdir.cleanup()

    def write_csv(self, content: str) -> str:
        path = os.path.join(self.tempdir.name, "input.csv")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return path

    def test_imports_valid_rows(self):
        path = self.write_csv(
            "date,amount,category,memo\\n"
            "2025-03-01,12.50,food,lunch\\n"
            "2025-03-02,3.00,transport,bus\\n"
        )
        self.assertEqual(import_csv(path, self.service), 2)
        self.assertEqual(self.service.balance("2025-03"), 15.5)

    def test_rejects_negative_amount(self):
        path = self.write_csv(
            "date,amount,category,memo\\n"
            "2025-03-04,-8.00,food,refund\\n"
        )
        with self.assertRaises(ValueError):
            import_csv(path, self.service)


if __name__ == "__main__":
    unittest.main()
'''

TEST_IMPORTER_JUL = replace_once(
    TEST_IMPORTER,
    '''    def test_rejects_negative_amount(self):''',
    '''    def test_skips_malformed_dates(self):
        path = self.write_csv(
            "date,amount,category,memo\\n"
            "not-a-date,9.00,food,broken\\n"
            "2025-03-03,4.00,food,snack\\n"
        )
        self.assertEqual(import_csv(path, self.service), 1)

    def test_rejects_negative_amount(self):''',
)

TEST_IMPORTER_V2 = replace_once(
    TEST_IMPORTER_JUL,
    '''    def test_rejects_negative_amount(self):''',
    '''    def test_empty_file_returns_zero(self):
        path = self.write_csv("")
        self.assertEqual(import_csv(path, self.service), 0)

    def test_rejects_negative_amount(self):''',
)

TEST_REPORT = '''import unittest

from mini_ledger.report import render_text


class ReportTest(unittest.TestCase):
    def test_text_report_contains_categories_and_total(self):
        text = render_text("2025-01", {"food": 9.5, "transport": 20.0}, 29.5)
        self.assertIn("Monthly report for 2025-01", text)
        self.assertIn("food", text)
        self.assertIn("29.50", text)


if __name__ == "__main__":
    unittest.main()
'''

TEST_REPORT_V2 = '''import json
import unittest

from mini_ledger.report import render_json, render_text


class ReportTest(unittest.TestCase):
    def test_text_report_contains_categories_and_total(self):
        text = render_text("2025-01", {"food": 9.5, "transport": 20.0}, 29.5)
        self.assertIn("Monthly report for 2025-01", text)
        self.assertIn("food", text)
        self.assertIn("29.50", text)

    def test_json_report_is_valid_json(self):
        payload = json.loads(render_json("2025-01", {"food": 9.5}, 9.5))
        self.assertEqual(payload["month"], "2025-01")
        self.assertEqual(payload["total"], 9.5)


if __name__ == "__main__":
    unittest.main()
'''

TEST_BUDGET = '''import unittest
from datetime import date

from mini_ledger.budget import check_budgets
from mini_ledger.service import LedgerService
from mini_ledger.storage import Storage


class BudgetTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.service = LedgerService(self.storage)

    def tearDown(self):
        self.storage.close()

    def test_reports_category_over_limit(self):
        self.storage.set_budget("food", 100.0)
        self.service.add_transaction(date(2025, 6, 2), 120.0, "food")
        alerts = check_budgets(self.service, "2025-06")
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["over"], 20.0)

    def test_exact_limit_is_not_an_alert(self):
        self.storage.set_budget("food", 100.0)
        self.service.add_transaction(date(2025, 6, 2), 100.0, "food")
        self.assertEqual(check_budgets(self.service, "2025-06"), [])


if __name__ == "__main__":
    unittest.main()
'''

TEST_BUDGET_V2 = replace_once(
    TEST_BUDGET,
    '''    def test_exact_limit_is_not_an_alert(self):
        self.storage.set_budget("food", 100.0)
        self.service.add_transaction(date(2025, 6, 2), 100.0, "food")
        self.assertEqual(check_budgets(self.service, "2025-06"), [])''',
    '''    def test_exact_limit_is_not_an_alert(self):
        self.storage.set_budget("food", 100.0)
        self.service.add_transaction(date(2025, 6, 2), 100.0, "food")
        self.assertEqual(check_budgets(self.service, "2025-06"), [])

    def test_category_without_budget_is_ignored(self):
        self.service.add_transaction(date(2025, 6, 3), 12.0, "transport")
        self.assertEqual(check_budgets(self.service, "2025-06"), [])

    def test_reports_multiple_categories(self):
        self.storage.set_budget("food", 50.0)
        self.storage.set_budget("transport", 20.0)
        self.service.add_transaction(date(2025, 6, 4), 60.0, "food")
        self.service.add_transaction(date(2025, 6, 5), 25.0, "transport")
        self.assertEqual(len(check_budgets(self.service, "2025-06")), 2)''',
)

TEST_RECURRING = '''import unittest
from datetime import date

from mini_ledger.recurring import RecurringRule, apply_rules, due_date
from mini_ledger.service import LedgerService
from mini_ledger.storage import Storage


class RecurringTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.service = LedgerService(self.storage)

    def tearDown(self):
        self.storage.close()

    def test_due_date_clamps_to_28(self):
        rule = RecurringRule(day=31, amount=-50.0, category="rent", memo="rent")
        self.assertEqual(due_date(rule, 2025, 2), date(2025, 2, 28))

    def test_apply_rules_is_idempotent_per_month(self):
        rules = [RecurringRule(day=1, amount=-50.0, category="rent", memo="rent")]
        self.assertEqual(apply_rules(self.service, rules, 2025, 9), 1)
        self.assertEqual(apply_rules(self.service, rules, 2025, 9), 0)
        self.assertEqual(len(self.service.storage.list(month="2025-09")), 1)


if __name__ == "__main__":
    unittest.main()
'''


def _git(repo: Path, args: list[str], env_extra: dict | None = None) -> None:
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
        sys.stderr.write(proc.stdout.decode("utf-8", "replace"))
        sys.stderr.write(proc.stderr.decode("utf-8", "replace"))
        raise SystemExit(f"git {' '.join(args)} failed")


def build(dest: Path, force: bool = False) -> None:
    if dest.exists():
        if not force:
            raise SystemExit(f"{dest} already exists; pass --force to rebuild")
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    _git(dest, ["init", "-q", "-b", "main"])
    _git(dest, ["config", "user.name", "Demo Builder"])
    _git(dest, ["config", "user.email", "demo@example.com"])

    state: dict[str, str] = {}

    def commit(message: str, date: str, author_index: int, files: dict[str, str]) -> None:
        for rel, content in files.items():
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="\n")
        _git(dest, ["add", "-A"])
        name, email = AUTHORS[author_index]
        _git(
            dest,
            ["commit", "-q", "-m", message],
            env_extra={
                "GIT_AUTHOR_NAME": name,
                "GIT_AUTHOR_EMAIL": email,
                "GIT_AUTHOR_DATE": date,
                "GIT_COMMITTER_NAME": name,
                "GIT_COMMITTER_EMAIL": email,
                "GIT_COMMITTER_DATE": date,
            },
        )

    # 2025-01
    commit("chore: initialize repository with project skeleton", "2025-01-06T10:00:00+08:00", 0, {
        "README.md": README_V1,
        "mini_ledger/__init__.py": INIT_V1,
        ".gitignore": "__pycache__/\n*.pyc\n*.db\n.venv/\n",
    })
    commit("feat: add transaction and budget data models", "2025-01-10T14:20:00+08:00", 0, {
        "mini_ledger/models.py": MODELS,
    })
    commit("feat: add sqlite storage layer", "2025-01-15T16:05:00+08:00", 0, {
        "mini_ledger/storage.py": STORAGE_V1,
    })
    commit("feat: add ledger service with balance calculation", "2025-01-24T11:30:00+08:00", 0, {
        "mini_ledger/utils.py": UTILS_V1,
        "mini_ledger/service.py": SERVICE_V1,
    })

    # 2025-02
    commit("fix: return zero balance for an empty ledger", "2025-02-03T09:45:00+08:00", 1, {
        "mini_ledger/service.py": SERVICE_V2,
    })
    commit("test: add unit tests for ledger service", "2025-02-10T15:10:00+08:00", 1, {
        "tests/__init__.py": "",
        "tests/test_service.py": TEST_SERVICE,
    })
    commit("feat: add command line interface", "2025-02-18T17:40:00+08:00", 2, {
        "mini_ledger/cli.py": CLI_V1,
        "mini_ledger/__main__.py": MAIN_PY,
    })
    commit("docs: add usage examples to README", "2025-02-27T10:15:00+08:00", 1, {
        "README.md": README_V2,
    })

    # 2025-03
    commit("feat: support csv export of transactions", "2025-03-08T13:25:00+08:00", 2, {
        "mini_ledger/export.py": EXPORT_PY,
        "mini_ledger/cli.py": CLI_V2,
    })
    commit("refactor: extract amount validation into helper method", "2025-03-19T10:50:00+08:00", 0, {
        "mini_ledger/service.py": SERVICE_V3,
    })
    commit("fix: correct rounding of monthly totals", "2025-03-28T16:35:00+08:00", 1, {
        "mini_ledger/service.py": SERVICE_V4,
        "tests/test_service.py": replace_once(
            TEST_SERVICE,
            '''    def test_rejects_zero_amount(self):''',
            '''    def test_monthly_summary_rounds_to_cents(self):
        self.service.add_transaction(date(2025, 1, 5), 0.1, "food")
        self.service.add_transaction(date(2025, 1, 6), 0.2, "food")
        self.assertEqual(self.service.monthly_summary("2025-01")["food"], 0.3)

    def test_rejects_zero_amount(self):''',
        ),
    })

    # 2025-04
    commit("feat: add monthly summary report", "2025-04-07T14:00:00+08:00", 2, {
        "mini_ledger/report.py": REPORT_V1,
        "mini_ledger/cli.py": CLI_V3,
    })
    commit("feat: add recurring transaction rules", "2025-04-16T11:20:00+08:00", 0, {
        "mini_ledger/recurring.py": RECURRING_V1,
    })
    commit("fix: handle missing category in monthly summary", "2025-04-25T09:30:00+08:00", 1, {
        "mini_ledger/service.py": SERVICE_V5,
    })

    # 2025-05
    commit("feat: import transactions from csv", "2025-05-06T15:45:00+08:00", 2, {
        "mini_ledger/importer.py": IMPORTER_V1,
        "mini_ledger/cli.py": CLI_V4,
    })
    commit("fix: reject negative amounts in csv importer", "2025-05-16T10:05:00+08:00", 0, {
        "mini_ledger/importer.py": IMPORTER_V2,
    })
    commit("test: add tests for csv import and report", "2025-05-26T16:20:00+08:00", 1, {
        "tests/test_importer.py": TEST_IMPORTER,
        "tests/test_report.py": TEST_REPORT,
    })

    # 2025-06
    commit("feat: add budget limits and alerts", "2025-06-05T13:15:00+08:00", 2, {
        "mini_ledger/storage.py": STORAGE_V2,
        "mini_ledger/budget.py": BUDGET_V1,
        "mini_ledger/cli.py": CLI_V5,
    })
    commit("fix: fix off-by-one in budget alert threshold", "2025-06-16T09:55:00+08:00", 0, {
        "mini_ledger/budget.py": BUDGET_V2,
        "tests/test_budget.py": TEST_BUDGET,
    })
    commit("perf: cache category rank lookups in monthly report", "2025-06-25T14:30:00+08:00", 2, {
        "mini_ledger/report.py": REPORT_V2,
    })

    # 2025-07
    commit("refactor: simplify date parsing helper", "2025-07-07T10:40:00+08:00", 1, {
        "mini_ledger/utils.py": UTILS_V2,
    })
    commit("feat: add json output format", "2025-07-18T15:00:00+08:00", 0, {
        "mini_ledger/report.py": REPORT_V3,
        "mini_ledger/cli.py": CLI_V6,
        "tests/test_report.py": TEST_REPORT_V2,
    })
    commit("fix: handle malformed dates gracefully", "2025-07-28T11:10:00+08:00", 2, {
        "mini_ledger/utils.py": UTILS_V3,
        "mini_ledger/importer.py": IMPORTER_V3,
        "tests/test_importer.py": TEST_IMPORTER_JUL,
    })

    # 2025-08
    commit("test: add tests for budget alerts", "2025-08-06T16:50:00+08:00", 1, {
        "tests/test_budget.py": TEST_BUDGET_V2,
    })
    commit("fix: correct currency formatting for zero amounts", "2025-08-18T09:25:00+08:00", 0, {
        "mini_ledger/utils.py": UTILS_V4,
    })
    commit("refactor: split report rendering from data loading", "2025-08-28T14:45:00+08:00", 2, {
        "mini_ledger/report.py": REPORT_V4,
    })

    # 2025-09
    commit("docs: update README for budget and json options", "2025-09-09T10:30:00+08:00", 1, {
        "README.md": README_V3,
    })
    commit("feat: support filtering transactions by category", "2025-09-22T13:05:00+08:00", 0, {
        "mini_ledger/service.py": SERVICE_V6,
    })

    # 2025-10
    commit("fix: resolve duplicate recurring entries in same month", "2025-10-08T15:35:00+08:00", 2, {
        "mini_ledger/recurring.py": RECURRING_V2,
    })
    commit("perf: add index on transaction date", "2025-10-20T11:00:00+08:00", 1, {
        "mini_ledger/storage.py": STORAGE_V3,
    })

    # 2025-11
    commit("refactor: extract service factory in cli", "2025-11-03T14:15:00+08:00", 0, {
        "mini_ledger/cli.py": CLI_V7,
    })
    commit("fix: avoid crash when csv file is empty", "2025-11-17T09:40:00+08:00", 2, {
        "mini_ledger/importer.py": IMPORTER_V4,
        "tests/test_importer.py": TEST_IMPORTER_V2,
    })
    commit("test: cover recurring rules and ledger filters", "2025-11-28T16:10:00+08:00", 1, {
        "tests/test_recurring.py": TEST_RECURRING,
    })

    # 2025-12
    commit("chore: bump version to 1.0.0", "2025-12-08T10:00:00+08:00", 0, {
        "mini_ledger/__init__.py": INIT_FINAL,
    })
    commit("docs: finalize README for v1.0", "2025-12-15T15:20:00+08:00", 2, {
        "README.md": README_V4,
    })
    commit("fix: close database connection in cli", "2025-12-18T11:30:00+08:00", 0, {
        "mini_ledger/cli.py": CLI_V8,
    })


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", default=str(ROOT / "examples" / "demo_repo"))
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    dest = Path(args.dest).resolve()
    build(dest, force=args.force)
    print(f"demo repository created at {dest}")


if __name__ == "__main__":
    main()
