"""维护生产 MySQL 中的首页精选微博清单。

默认只做只读预检；只有显式传入 ``--apply`` 才替换或修改清单并记录运营批次。
运营输入的位置和媒体序号均从 1 开始，数据库仍保存 0 起始的内部媒体索引。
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

MAX_MEDIA_POSITION = 50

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
    """解析 1 起始的运营输入，返回 0 起始的数据库媒体索引。"""
    choices: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in values:
        text = str(raw or "").strip()
        if not text:
            continue
        post_id, separator, raw_position = text.partition(":")
        post_id = post_id.strip()
        if not post_id or not post_id.isdigit():
            raise ValueError(f"微博 ID 不合法：{text}")
        media_position = 1
        if separator:
            raw_position = raw_position.strip()
            if not raw_position or not raw_position.isdigit():
                raise ValueError(f"媒体序号不合法：{text}")
            media_position = int(raw_position)
        if media_position < 1 or media_position > MAX_MEDIA_POSITION:
            raise ValueError(
                f"媒体序号必须在 1 到 {MAX_MEDIA_POSITION} 之间：{text}"
            )
        if post_id in seen:
            raise ValueError(f"微博重复：{post_id}")
        seen.add(post_id)
        choices.append(
            {"post_id": post_id, "media_index": media_position - 1}
        )
    if len(choices) > FEATURED_LIMIT:
        raise ValueError(f"精选微博最多 {FEATURED_LIMIT} 条")
    return choices


def _fetch_posts(connection: Any, post_ids: Sequence[str]) -> dict[str, dict]:
    unique_ids = list(dict.fromkeys(str(post_id) for post_id in post_ids))
    if not unique_ids:
        return {}
    placeholders = ", ".join(["%s"] * len(unique_ids))
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT {POST_COLUMNS} FROM posts "
            f"WHERE id IN ({placeholders})",
            tuple(unique_ids),
        )
        return {str(row["id"]): row for row in cursor.fetchall()}


def _validate_posts(connection: Any, choices: Sequence[dict[str, Any]]) -> list[dict]:
    if not choices:
        return []
    rows = _fetch_posts(connection, [item["post_id"] for item in choices])
    validated: list[dict] = []
    for order, choice in enumerate(choices, start=1):
        post_id = str(choice["post_id"])
        row = rows.get(post_id)
        if not row:
            raise ValueError(f"微博未收录：{post_id}")
        media = _ordered_media(row)
        media_index = int(choice["media_index"])
        media_position = media_index + 1
        if media_index < 0 or media_index >= len(media):
            raise ValueError(
                f"微博 {post_id} 只有 {len(media)} 个媒体，"
                f"不能选择第 {media_position} 个媒体"
            )
        selected = media[media_index]
        validated.append(
            {
                "position": int(choice.get("position", order)),
                "post_id": post_id,
                "media_index": media_index,
                "media_position": media_position,
                "media_type": str(selected.get("type") or ""),
                "media_count": len(media),
                "sort_order": int(choice.get("sort_order", order * 10)),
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


def _describe_rows(connection: Any, rows: Sequence[dict]) -> list[dict]:
    posts = _fetch_posts(connection, [row["post_id"] for row in rows])
    described: list[dict] = []
    for position, row in enumerate(rows, start=1):
        post_id = str(row["post_id"])
        media_index = int(row.get("media_index") or 0)
        media_position = media_index + 1
        item = {
            "position": position,
            "post_id": post_id,
            "media_position": media_position,
            "media_index": media_index,
            "media_type": "",
            "media_count": 0,
            "sort_order": int(row.get("sort_order") or 0),
            "enabled": int(row.get("enabled") or 0),
            "valid": False,
            "text": "",
            "updated_at": str(row.get("updated_at") or ""),
            "updated_by": str(row.get("updated_by") or ""),
        }
        post = posts.get(post_id)
        if not post:
            item["error"] = "微博未收录"
            described.append(item)
            continue
        media = _ordered_media(post)
        item["media_count"] = len(media)
        item["text"] = str(post.get("text_plain") or "")[:80]
        if media_index < 0 or media_index >= len(media):
            item["error"] = (
                f"媒体不存在：当前只有 {len(media)} 个媒体"
            )
        else:
            item["valid"] = True
            item["media_type"] = str(media[media_index].get("type") or "")
        described.append(item)
    return described


def _ensure_tables(connection: Any) -> None:
    with connection.cursor() as cursor:
        cursor.execute(FEATURED_TABLE_SQL)
        cursor.execute(BATCH_TABLE_SQL)


def _record_batch(
    connection: Any,
    *,
    batch_id: str,
    operation: str,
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
            VALUES (%s, %s, 'success', %s, %s, %s, %s, '')
            ON DUPLICATE KEY UPDATE
                operation = VALUES(operation),
                status = VALUES(status),
                completed_at = VALUES(completed_at),
                source_posts = VALUES(source_posts),
                changes_json = VALUES(changes_json),
                error = VALUES(error)
            """,
            (
                batch_id,
                operation,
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
        rows = [
            row
            for row in _read_current(connection)
            if int(row.get("enabled") or 0) == 1
        ]
        return {
            "mode": "show",
            "items": _describe_rows(connection, rows),
        }
    finally:
        connection.close()


def _normalise_meta(batch_id: str, updated_by: str) -> tuple[str, str]:
    batch_id = batch_id.strip() or datetime.now(timezone.utc).strftime(
        "featured-%Y%m%dT%H%M%SZ"
    )
    if any(char.isspace() for char in batch_id) or len(batch_id) > 128:
        raise ValueError("batch_id 必须是不含空白且不超过 128 字符的字符串")
    updated_by = updated_by.strip() or "featured_cli"
    if len(updated_by) > 64:
        raise ValueError("updated_by 不能超过 64 字符")
    return batch_id, updated_by


UPSERT_FEATURED_SQL = """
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
"""


def replace_featured(
    values: Sequence[str],
    *,
    apply: bool = False,
    batch_id: str = "",
    updated_by: str = "featured_cli",
    connect: Callable[[], Any] | None = None,
) -> dict:
    choices = parse_choices(values)
    batch_id, updated_by = _normalise_meta(batch_id, updated_by)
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
                    UPSERT_FEATURED_SQL,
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
            operation="featured_replace",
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


def set_featured(
    position: int,
    value: str,
    *,
    apply: bool = False,
    batch_id: str = "",
    updated_by: str = "featured_cli",
    connect: Callable[[], Any] | None = None,
) -> dict:
    position = int(position)
    if position < 1:
        raise ValueError("卡片位置必须从 1 开始")
    choices = parse_choices([value])
    if len(choices) != 1:
        raise ValueError("set 必须提供一张轮播卡片")
    batch_id, updated_by = _normalise_meta(batch_id, updated_by)
    connector = connect or mysql_import.connect_mysql
    connection = connector()
    started_at = datetime.now(timezone.utc).isoformat()
    try:
        before_rows = _read_current(connection)
        active_before = [
            dict(row)
            for row in before_rows
            if int(row.get("enabled") or 0) == 1
        ]
        if position > len(active_before):
            raise ValueError(
                f"当前只有 {len(active_before)} 张启用的轮播卡片，"
                f"不能设置第 {position} 位；新增或重排请使用 replace"
            )
        target = active_before[position - 1]
        choice = choices[0]
        for index, row in enumerate(active_before, start=1):
            if (
                index != position
                and str(row["post_id"]) == str(choice["post_id"])
            ):
                raise ValueError(
                    f"微博 {choice['post_id']} 已在第 {index} 位；"
                    "调整顺序请使用 replace"
                )
        selected = _validate_posts(
            connection,
            [
                {
                    **choice,
                    "position": position,
                    "sort_order": int(target.get("sort_order") or 0),
                }
            ],
        )[0]
        after_rows: list[dict] = []
        for index, row in enumerate(active_before, start=1):
            if index != position:
                after_rows.append(dict(row))
                continue
            after_rows.append(
                {
                    "post_id": selected["post_id"],
                    "media_index": selected["media_index"],
                    "sort_order": selected["sort_order"],
                    "enabled": 1,
                    "updated_at": (
                        started_at
                        if apply
                        else str(target.get("updated_at") or "")
                    ),
                    "updated_by": (
                        updated_by
                        if apply
                        else str(target.get("updated_by") or "")
                    ),
                }
            )
        after_items = _describe_rows(connection, after_rows)
        result = {
            "mode": "apply" if apply else "dry-run",
            "batch_id": batch_id,
            "updated_by": updated_by,
            "position": position,
            "selected": selected,
            "before": active_before,
            "items": after_items,
        }
        if not apply:
            return result

        _ensure_tables(connection)
        with connection.cursor() as cursor:
            if str(target["post_id"]) != selected["post_id"]:
                cursor.execute(
                    "UPDATE featured_posts SET enabled = 0, "
                    "updated_at = %s, updated_by = %s WHERE post_id = %s",
                    (started_at, updated_by, target["post_id"]),
                )
            cursor.execute(
                UPSERT_FEATURED_SQL,
                (
                    selected["post_id"],
                    selected["media_index"],
                    selected["sort_order"],
                    started_at,
                    updated_by,
                ),
            )
        completed_at = datetime.now(timezone.utc).isoformat()
        _record_batch(
            connection,
            batch_id=batch_id,
            operation="featured_set",
            started_at=started_at,
            completed_at=completed_at,
            items=after_items,
            before=before_rows,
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
        description=(
            "维护生产 MySQL 的首页精选微博清单（默认只读预检；"
            "卡片位置和媒体序号均从 1 开始）"
        )
    )
    parser.add_argument("--db-env-file", default="")
    subparsers = parser.add_subparsers(dest="command", required=True)

    show = subparsers.add_parser("show", help="查看当前生效的精选清单")
    show.add_argument("--json", action="store_true")

    replace = subparsers.add_parser(
        "replace",
        help="按顺序整体替换；每项可写 微博ID 或 微博ID:媒体序号",
    )
    replace.add_argument("items", nargs="*")
    replace.add_argument("--apply", action="store_true")
    replace.add_argument("--batch-id", default="")
    replace.add_argument("--updated-by", default="featured_cli")

    set_card = subparsers.add_parser(
        "set",
        help="修改一张轮播卡片，保留其他卡片和顺序",
    )
    set_card.add_argument("position", type=int, help="轮播位置，从 1 开始")
    set_card.add_argument(
        "item",
        help="微博ID 或 微博ID:媒体序号；媒体按原始顺序从 1 开始",
    )
    set_card.add_argument("--apply", action="store_true")
    set_card.add_argument("--batch-id", default="")
    set_card.add_argument("--updated-by", default="featured_cli")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.db_env_file:
            mysql_import.load_mysql_env_file(args.db_env_file)
        if args.command == "show":
            result = show_featured()
        elif args.command == "replace":
            result = replace_featured(
                args.items,
                apply=bool(args.apply),
                batch_id=args.batch_id,
                updated_by=args.updated_by,
            )
        else:
            result = set_featured(
                args.position,
                args.item,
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
