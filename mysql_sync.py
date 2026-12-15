"""把本地 SQLite 的增量变化同步到生产 MySQL 小程序镜像表。

默认只读预检。只有显式传入 ``--apply`` 才会在一个事务中写入新增、更新和
删除结果，并在 MySQL 中记录本次同步批次。数据库连接信息只从
``MINIAPP_DB_*`` 环境变量读取，不写入命令行或日志。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Sequence

import mysql_import

PRIMARY_KEYS: dict[str, tuple[str, ...]] = {
    "posts": ("id",),
    "memes": ("slug",),
    "post_memes": ("post_id", "meme_slug"),
    "post_categories": ("post_id", "category"),
    "post_aliases": ("post_id", "alias_key"),
    "comments": ("id",),
    "comment_root_selections": ("post_id", "comment_id"),
    "comment_threads": ("post_id",),
    "comment_pics": ("id",),
}

TABLE_ORDER = (
    "memes",
    "posts",
    "post_memes",
    "post_categories",
    "post_aliases",
    "comment_threads",
    "comments",
    "comment_root_selections",
    "comment_pics",
)

# 派生关联重新计算时会刷新写入时间；只改时间、不改关系时不应产生 MySQL 更新。
IGNORED_COMPARE_COLUMNS: dict[str, frozenset[str]] = {
    "memes": frozenset({"updated_at"}),
    "post_memes": frozenset({"updated_at"}),
    "post_categories": frozenset({"classified_at"}),
    "post_aliases": frozenset({"classified_at"}),
}

CORE_TABLES = frozenset({"posts", "memes"})
DELETE_GUARD_RATIO = 0.10
DELETE_GUARD_MIN = 100
DEFAULT_BATCH_SIZE = 250

RowKey = tuple[Any, ...]
Row = tuple[Any, ...]


class SyncSafetyError(RuntimeError):
    """增量同步可能误删大量生产数据时中止。"""


@dataclass(frozen=True)
class TablePlan:
    table: str
    source_count: int
    target_count: int
    inserts: tuple[RowKey, ...]
    updates: tuple[RowKey, ...]
    deletes: tuple[RowKey, ...]
    unchanged: int

    def counts(self) -> dict[str, int]:
        return {
            "source": self.source_count,
            "target_before": self.target_count,
            "insert": len(self.inserts),
            "update": len(self.updates),
            "delete": len(self.deletes),
            "unchanged": self.unchanged,
        }


def _normalize_value(value: Any) -> Any:
    if isinstance(value, float):
        return {"type": "float", "hex": value.hex()}
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"type": "bytes", "hex": bytes(value).hex()}
    if isinstance(value, bool):
        return {"type": "bool", "value": value}
    return value


def _row_digest(row: Row, indices: Sequence[int]) -> bytes:
    payload = [_normalize_value(row[index]) for index in indices]
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).digest()


def _row_key(row: Row, key_indices: Sequence[int]) -> RowKey:
    return tuple(row[index] for index in key_indices)


def _sorted_keys(keys: Iterable[RowKey]) -> tuple[RowKey, ...]:
    return tuple(
        sorted(
            keys,
            key=lambda key: tuple(
                "" if value is None else str(value) for value in key
            ),
        )
    )


def compare_streams(
    table: str,
    columns: Sequence[str],
    source_rows: Iterable[Sequence[Any]],
    target_rows: Iterable[Sequence[Any]],
) -> TablePlan:
    """流式比较源表和目标表，返回需要写入和删除的主键。"""
    if table not in PRIMARY_KEYS:
        raise ValueError(f"未知同步表：{table}")
    columns = tuple(columns)
    pk_indices = tuple(columns.index(name) for name in PRIMARY_KEYS[table])
    ignored = IGNORED_COMPARE_COLUMNS.get(table, frozenset())
    compare_indices = tuple(
        index for index, name in enumerate(columns) if name not in ignored
    )

    source_digests: dict[RowKey, bytes] = {}
    for raw in source_rows:
        row = tuple(raw)
        key = _row_key(row, pk_indices)
        if key in source_digests:
            raise ValueError(f"SQLite 表 {table} 存在重复主键：{key}")
        source_digests[key] = _row_digest(row, compare_indices)

    target_keys: set[RowKey] = set()
    updates: set[RowKey] = set()
    target_only: set[RowKey] = set()
    for raw in target_rows:
        row = tuple(raw)
        key = _row_key(row, pk_indices)
        if key in target_keys:
            raise ValueError(f"MySQL 表 {table} 存在重复主键：{key}")
        target_keys.add(key)
        source_digest = source_digests.get(key)
        if source_digest is None:
            target_only.add(key)
        elif source_digest != _row_digest(row, compare_indices):
            updates.add(key)

    inserts = {key for key in source_digests if key not in target_keys}
    unchanged = len(source_digests) - len(updates) - len(inserts)
    return TablePlan(
        table=table,
        source_count=len(source_digests),
        target_count=len(target_keys),
        inserts=_sorted_keys(inserts),
        updates=_sorted_keys(updates),
        deletes=_sorted_keys(target_only),
        unchanged=unchanged,
    )


def validate_plans(
    plans: Sequence[TablePlan],
    *,
    allow_large_delete: bool = False,
) -> None:
    """阻止本地数据过旧或异常时误删生产镜像。"""
    by_table = {plan.table: plan for plan in plans}
    posts = by_table.get("posts")
    if posts and posts.source_count < posts.target_count:
        raise SyncSafetyError(
            "本地微博数量少于生产 MySQL，拒绝同步；请先补齐本地数据"
        )

    for plan in plans:
        delete_count = len(plan.deletes)
        if not delete_count:
            continue
        if plan.table in CORE_TABLES and not allow_large_delete:
            raise SyncSafetyError(
                f"{plan.table} 计划删除 {delete_count} 行；"
                "核心表删除必须显式传入 --allow-large-delete"
            )
        threshold = max(
            DELETE_GUARD_MIN,
            math.ceil(plan.target_count * DELETE_GUARD_RATIO),
        )
        if delete_count > threshold and not allow_large_delete:
            raise SyncSafetyError(
                f"{plan.table} 计划删除 {delete_count}/{plan.target_count} 行，"
                "超过安全阈值；确认后传入 --allow-large-delete"
            )


def _iter_source_rows(
    connection: sqlite3.Connection,
    table: str,
    columns: Sequence[str],
) -> Iterator[Row]:
    selected = ", ".join(f'"{column}"' for column in columns)
    cursor = connection.execute(f'SELECT {selected} FROM "{table}"')
    for row in cursor:
        yield tuple(row)


def _iter_mysql_rows(cursor) -> Iterator[Row]:
    for row in cursor:
        yield tuple(row)


def _select_columns_sql(columns: Sequence[str]) -> str:
    return ", ".join(f"`{column}`" for column in columns)


def _ensure_schema(connection) -> None:
    with connection.cursor() as cursor:
        for statement in mysql_import.SCHEMA.split(";"):
            if statement.strip():
                cursor.execute(statement)
    connection.commit()


def _upsert_sql(table: str, columns: Sequence[str]) -> str:
    primary = set(PRIMARY_KEYS[table])
    selected = _select_columns_sql(columns)
    placeholders = ", ".join("%s" for _ in columns)
    updates = ", ".join(
        f"`{column}` = VALUES(`{column}`)"
        for column in columns
        if column not in primary
    )
    if not updates:
        raise ValueError(f"{table} 没有可更新的非主键列")
    return (
        f"INSERT INTO `{table}` ({selected}) VALUES ({placeholders}) "
        f"ON DUPLICATE KEY UPDATE {updates}"
    )


def _delete_sql(table: str, key_count: int) -> tuple[str, list[Any]]:
    primary = PRIMARY_KEYS[table]
    if len(primary) == 1:
        placeholders = ", ".join(["%s"] * key_count)
        return (
            f"DELETE FROM `{table}` WHERE `{primary[0]}` IN ({placeholders})",
            [],
        )
    row_placeholder = "(" + ", ".join(["%s"] * len(primary)) + ")"
    placeholders = ", ".join([row_placeholder] * key_count)
    columns = ", ".join(f"`{column}`" for column in primary)
    return (
        f"DELETE FROM `{table}` WHERE ({columns}) IN ({placeholders})",
        [],
    )


def _flatten_keys(keys: Sequence[RowKey]) -> list[Any]:
    values: list[Any] = []
    for key in keys:
        values.extend(key)
    return values


def _chunks(items: Sequence[Any], size: int) -> Iterator[Sequence[Any]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def _changed_source_rows(
    source: sqlite3.Connection,
    table: str,
    columns: Sequence[str],
    keys: set[RowKey],
) -> list[Row]:
    pk_indices = tuple(columns.index(name) for name in PRIMARY_KEYS[table])
    rows: list[Row] = []
    for row in _iter_source_rows(source, table, columns):
        if _row_key(row, pk_indices) in keys:
            rows.append(row)
    return rows


def _apply_table(
    connection,
    source: sqlite3.Connection,
    plan: TablePlan,
    columns: Sequence[str],
    batch_size: int,
) -> None:
    with connection.cursor() as cursor:
        if plan.deletes:
            for key_chunk in _chunks(plan.deletes, batch_size):
                sql, _ = _delete_sql(plan.table, len(key_chunk))
                cursor.execute(sql, tuple(_flatten_keys(key_chunk)))
        changed_keys = set(plan.inserts) | set(plan.updates)
        if not changed_keys:
            return
        rows = _changed_source_rows(
            source,
            plan.table,
            columns,
            changed_keys,
        )
        if len(rows) != len(changed_keys):
            raise RuntimeError(
                f"{plan.table} 待写入行数不一致：期望 {len(changed_keys)}，"
                f"实际 {len(rows)}"
            )
        sql = _upsert_sql(plan.table, columns)
        for batch in mysql_import._chunks(rows, batch_size):
            cursor.executemany(sql, batch)


def _mysql_select_count(connection, table: str) -> int:
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT COUNT(*) AS count FROM `{table}`")
        row = cursor.fetchone()
    return int(row["count"])


def _record_batch(
    connection,
    *,
    batch_id: str,
    started_at: str,
    completed_at: str,
    result: dict,
) -> None:
    changes_json = json.dumps(result["tables"], ensure_ascii=False)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO daily_ops_batches
                (batch_id, operation, status, started_at, completed_at,
                 source_posts, changes_json, error)
            VALUES (%s, 'mysql_incremental_sync', 'success', %s, %s, %s, %s, '')
            ON DUPLICATE KEY UPDATE
                status = VALUES(status),
                completed_at = VALUES(completed_at),
                source_posts = VALUES(source_posts),
                changes_json = VALUES(changes_json),
                error = VALUES(error)
            """,
            (
                batch_id,
                started_at,
                completed_at,
                int(result["source_counts"]["posts"]),
                changes_json,
            ),
        )
        metadata = {
            "daily_sync_batch_id": batch_id,
            "daily_sync_completed_at": completed_at,
            "daily_sync_post_count": str(result["source_counts"]["posts"]),
            "daily_sync_comment_count": str(result["source_counts"]["comments"]),
            "daily_sync_totals": json.dumps(
                result["totals"],
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        }
        cursor.executemany(
            "INSERT INTO miniapp_meta (k, v) VALUES (%s, %s) "
            "ON DUPLICATE KEY UPDATE v = VALUES(v)",
            list(metadata.items()),
        )


def _default_target_connect(*, streaming: bool):
    return mysql_import.connect_mysql(streaming=streaming)


def sync_sqlite(
    source_path: str | Path,
    *,
    apply: bool = False,
    batch_id: str = "",
    batch_size: int = DEFAULT_BATCH_SIZE,
    allow_large_delete: bool = False,
    target_connect: Callable[..., Any] | None = None,
) -> dict:
    """比较本地 SQLite 与生产 MySQL；apply=True 时按事务写入。"""
    source_path = Path(source_path)
    if not source_path.is_file():
        raise FileNotFoundError(f"SQLite 数据库不存在：{source_path}")
    if not 1 <= batch_size <= 1000:
        raise ValueError("batch-size 必须在 1 到 1000 之间")

    batch_id = batch_id.strip() or datetime.now(timezone.utc).strftime(
        "daily-sync-%Y%m%dT%H%M%SZ"
    )
    if any(char.isspace() for char in batch_id) or len(batch_id) > 128:
        raise ValueError("batch_id 必须是不含空白且不超过 128 字符的字符串")

    started_at = datetime.now(timezone.utc).isoformat()
    expected = mysql_import.inspect_sqlite(source_path)
    source = sqlite3.connect(f"file:{source_path}?mode=ro", uri=True)
    connect_target = target_connect or _default_target_connect
    plans: list[TablePlan] = []
    stream = None
    target = None
    try:
        stream = connect_target(streaming=True)
        with stream.cursor() as cursor:
            for table in TABLE_ORDER:
                columns = mysql_import.TABLES[table]
                cursor.execute(
                    f"SELECT {_select_columns_sql(columns)} FROM `{table}`"
                )
                plans.append(
                    compare_streams(
                        table,
                        columns,
                        _iter_source_rows(source, table, columns),
                        _iter_mysql_rows(cursor),
                    )
                )
        if stream is not None:
            stream.close()
            stream = None

        validate_plans(plans, allow_large_delete=allow_large_delete)
        by_table = {plan.table: plan for plan in plans}
        table_results = {
            plan.table: plan.counts()
            for plan in plans
        }
        totals = {
            key: sum(plan.counts()[key] for plan in plans)
            for key in ("insert", "update", "delete", "unchanged")
        }
        predicted_counts = {
            plan.table: plan.source_count
            for plan in plans
        }
        result = {
            "mode": "apply" if apply else "dry-run",
            "batch_id": batch_id,
            "source": str(source_path),
            "tables": table_results,
            "totals": totals,
            "source_counts": {
                "posts": expected["posts"],
                "comments": expected["comments"],
            },
            "target_counts": predicted_counts,
        }
        if not apply:
            return result

        target = connect_target(streaming=False)
        _ensure_schema(target)
        for table in TABLE_ORDER:
            columns = mysql_import.TABLES[table]
            _apply_table(
                target,
                source,
                by_table[table],
                columns,
                batch_size,
            )
        actual_counts = {
            table: _mysql_select_count(target, table)
            for table in TABLE_ORDER
        }
        expected_counts = {plan.table: plan.source_count for plan in plans}
        if actual_counts != expected_counts:
            raise RuntimeError(
                f"增量同步后数量不一致：期望 {expected_counts}，实际 {actual_counts}"
            )
        result["target_counts"] = actual_counts
        completed_at = datetime.now(timezone.utc).isoformat()
        _record_batch(
            target,
            batch_id=batch_id,
            started_at=started_at,
            completed_at=completed_at,
            result=result,
        )
        target.commit()
        result["completed_at"] = completed_at
        return result
    except Exception:
        if target is not None:
            target.rollback()
        raise
    finally:
        if stream is not None:
            stream.close()
        source.close()
        if target is not None:
            target.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="把本地 SQLite 增量同步到生产 MySQL（默认只读预检）"
    )
    parser.add_argument("--sqlite", required=True, type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--batch-id", default="")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument(
        "--allow-large-delete",
        action="store_true",
        help="允许核心表删除或派生表超过默认安全阈值的删除",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = sync_sqlite(
            args.sqlite,
            apply=args.apply,
            batch_id=args.batch_id,
            batch_size=args.batch_size,
            allow_large_delete=args.allow_large_delete,
        )
    except Exception as exc:
        print(f"增量同步失败：{exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
