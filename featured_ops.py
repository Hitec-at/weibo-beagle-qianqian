"""维护生产 MySQL 中的首页精选微博清单。

默认只做只读预检；只有显式传入 ``--apply`` 才替换清单并记录运营批次。
清单更新与批次记录在同一事务中提交；首次建表属于 MySQL 隐式提交的 DDL，
会在写入前单独执行。数据库连接信息只从 ``MINIAPP_DB_*`` 环境变量或私有
环境文件读取。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from typing import Any, Callable, Sequence

import mysql_import
from app.miniapp_api import FEATURED_LIMIT, _ordered_media
from app.miniapp_repository import POST_COLUMNS

FEATURED_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS featured_posts (
    post_id VARCHAR(32) PRIMARY KEY,
    media_index INT NOT NULL DEFAULT 0,
    sort_order INT NOT NULL DEFAULT 0,
    enabled TINYINT NOT NULL DEFAULT 1,
    updated_at VARCHAR(64) NOT NULL DEFAULT '',
    updated_by VARCHAR(64) NOT NULL DEFAULT '',
    INDEX idx_featured_posts_order (enabled, sort_order, post_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""

BATCH_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS daily_ops_batches (
    batch_id VARCHAR(128) PRIMARY KEY,
    operation VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL,
    started_at VARCHAR(64) NOT NULL,
    completed_at VARCHAR(64) NOT NULL,
    source_posts INT NOT NULL DEFAULT 0,
    changes_json LONGTEXT NOT NULL,
    error LONGTEXT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


def parse_choices(values: Sequence[str]) -> list[dict[str, Any]]:
    choices: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in values:
        text = str(raw or "").strip()
        if not text:
            continue
        post_id, separator, raw_index = text.partition(":")
        post_id = post_id.strip()
        if not post_id or not post_id.isdigit():
            raise ValueError(f"微博 ID 不合法：{text}")
        media_index = 0
        if separator:
            raw_index = raw_index.strip()
            if not raw_index or not raw_index.isdigit():
                raise ValueError(f"媒体序号不合法：{text}")
            media_index = int(raw_index)
        if media_index > 49:
            raise ValueError("媒体序号必须在 0 到 49 之间")
        if post_id in seen:
            raise ValueError(f"微博重复：{post_id}")
        seen.add(post_id)
        choices.append({"post_id": post_id, "media_index": media_index})
    if len(choices) > FEATURED_LIMIT:
        raise ValueError(f"精选微博最多 {FEATURED_LIMIT} 条")
    return choices


def _validate_posts(connection: Any, choices: Sequence[dict[str, Any]]) -> list[dict]:
    if not choices:
        return []
    placeholders = ", ".join(["%s"] * len(choices))
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT {POST_COLUMNS} FROM posts "
            f"WHERE id IN ({placeholders})",
            tuple(item["post_id"] for item in choices),
        )
        rows = {str(row["id"]): row for row in cursor.fetchall()}
    validated: list[dict] = []
    for order, choice in enumerate(choices, start=1):
        post_id = str(choice["post_id"])
        row = rows.get(post_id)
        if not row:
            raise ValueError(f"微博未收录：{post_id}")
        media = _ordered_media(row)
        media_index = int(choice["media_index"])
        if media_index >= len(media):
            raise ValueError(
                f"微博 {post_id} 没有第 {media_index} 个媒体，实际 {len(media)} 个"
            )
        selected = media[media_index]
        validated.append(
            {
                "post_id": post_id,
                "media_index": media_index,
                "media_type": str(selected.get("type") or ""),
                "sort_order": order * 10,
                "text": str(row.get("text_plain") or "")[:80],
            }
        )
    return validated


def _read_current(connection: Any) -> list[dict]:
    with connection.cursor() as cursor:
        try:
            cursor.execute(
                "SELECT post_id, media_index, sort_order, enabled, "
                "updated_at, updated_by FROM featured_posts "
                "ORDER BY sort_order ASC, post_id ASC"
            )
            rows = cursor.fetchall()
        except Exception as exc:
            code = exc.args[0] if getattr(exc, "args", None) else None
            if code == 1146:
                return []
            raise
    return [dict(row) for row in rows]


def _ensure_tables(connection: Any) -> None:
    with connection.cursor() as cursor:
        cursor.execute(FEATURED_TABLE_SQL)
        cursor.execute(BATCH_TABLE_SQL)


def _record_batch(
    connection: Any,
    *,
    batch_id: str,
    started_at: str,
    completed_at: str,
    items: Sequence[dict],
    before: Sequence[dict],
    updated_by: str,
) -> None:
    changes_json = json.dumps(
        {
            "updated_by": updated_by,
            "before": list(before),
            "after": list(items),
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO daily_ops_batches
                (batch_id, operation, status, started_at, completed_at,
                 source_posts, changes_json, error)
            VALUES (%s, 'featured_replace', 'success', %s, %s, %s, %s, '')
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
                len(items),
                changes_json,
            ),
        )


def show_featured(
    *,
    connect: Callable[[], Any] | None = None,
) -> dict:
    connector = connect or mysql_import.connect_mysql
    connection = connector()
    try:
        return {"mode": "show", "items": _read_current(connection)}
    finally:
        connection.close()


def replace_featured(
    values: Sequence[str],
    *,
    apply: bool = False,
    batch_id: str = "",
    updated_by: str = "featured_cli",
    connect: Callable[[], Any] | None = None,
) -> dict:
    choices = parse_choices(values)
    batch_id = batch_id.strip() or datetime.now(timezone.utc).strftime(
        "featured-%Y%m%dT%H%M%SZ"
    )
    if any(char.isspace() for char in batch_id) or len(batch_id) > 128:
        raise ValueError("batch_id 必须是不含空白且不超过 128 字符的字符串")
    updated_by = updated_by.strip() or "featured_cli"
    if len(updated_by) > 64:
        raise ValueError("updated_by 不能超过 64 字符")
    connector = connect or mysql_import.connect_mysql
    connection = connector()
    started_at = datetime.now(timezone.utc).isoformat()
    try:
        items = _validate_posts(connection, choices)
        before = _read_current(connection)
        result = {
            "mode": "apply" if apply else "dry-run",
            "batch_id": batch_id,
            "updated_by": updated_by,
            "items": items,
            "before": before,
        }
        if not apply:
            return result

        _ensure_tables(connection)
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE featured_posts SET enabled = 0, "
                "updated_at = %s, updated_by = %s",
                (started_at, updated_by),
            )
            for item in items:
                cursor.execute(
                    """
                    INSERT INTO featured_posts
                        (post_id, media_index, sort_order, enabled,
                         updated_at, updated_by)
                    VALUES (%s, %s, %s, 1, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        media_index = VALUES(media_index),
                        sort_order = VALUES(sort_order),
                        enabled = 1,
                        updated_at = VALUES(updated_at),
                        updated_by = VALUES(updated_by)
                    """,
                    (
                        item["post_id"],
                        item["media_index"],
                        item["sort_order"],
                        started_at,
                        updated_by,
                    ),
                )
        completed_at = datetime.now(timezone.utc).isoformat()
        _record_batch(
            connection,
            batch_id=batch_id,
            started_at=started_at,
            completed_at=completed_at,
            items=items,
            before=before,
            updated_by=updated_by,
        )
        connection.commit()
        result["completed_at"] = completed_at
        return result
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="维护生产 MySQL 的首页精选微博清单（默认只读预检）"
    )
    parser.add_argument("--db-env-file", default="")
    subparsers = parser.add_subparsers(dest="command", required=True)

    show = subparsers.add_parser("show", help="查看当前精选清单")
    show.add_argument("--json", action="store_true")

    replace = subparsers.add_parser(
        "replace",
        help="按给定顺序替换清单；每项可写 微博ID 或 微博ID:媒体序号",
    )
    replace.add_argument("items", nargs="*")
    replace.add_argument("--apply", action="store_true")
    replace.add_argument("--batch-id", default="")
    replace.add_argument("--updated-by", default="featured_cli")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.db_env_file:
            mysql_import.load_mysql_env_file(args.db_env_file)
        if args.command == "show":
            result = show_featured()
        else:
            result = replace_featured(
                args.items,
                apply=bool(args.apply),
                batch_id=args.batch_id,
                updated_by=args.updated_by,
            )
    except Exception as exc:
        print(f"操作失败：{exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
