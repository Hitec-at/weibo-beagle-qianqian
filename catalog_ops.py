#!/usr/bin/env python3
"""维护生产 MySQL 中的小程序分类顺序与两级归属。

默认只做只读预检；只有显式传入 ``--apply`` 和预览版本号才写入。分类布局、
修订号和运营批次在同一事务中提交。数据库连接信息只从 ``MINIAPP_DB_*``
环境变量或私有环境文件读取。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from typing import Any, Callable, Sequence

import mysql_import
from app.miniapp_catalog import (
    GROUP_NODE_TYPE,
    apply_category_layout,
    baseline_category_structure,
    build_category_tree,
    flatten_category_tree,
    resolve_category_layout,
)
from app.miniapp_repository import MySQLRepository

CATEGORY_LAYOUT_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS miniapp_category_layout (
    node_id VARCHAR(120) PRIMARY KEY,
    parent_id VARCHAR(120) NOT NULL DEFAULT '',
    sort_order INT NOT NULL DEFAULT 0,
    updated_at VARCHAR(64) NOT NULL DEFAULT '',
    updated_by VARCHAR(64) NOT NULL DEFAULT '',
    INDEX idx_miniapp_category_layout_parent (parent_id, sort_order, node_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""

CATEGORY_LAYOUT_STATE_SQL = """
CREATE TABLE IF NOT EXISTS miniapp_category_layout_state (
    id TINYINT PRIMARY KEY,
    revision INT NOT NULL DEFAULT 0,
    updated_at VARCHAR(64) NOT NULL DEFAULT '',
    updated_by VARCHAR(64) NOT NULL DEFAULT ''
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


def _error_code(exc: Exception) -> Any:
    return exc.args[0] if getattr(exc, "args", None) else None


def _normalise_meta(batch_id: str, updated_by: str) -> tuple[str, str]:
    batch_id = str(batch_id or "").strip() or datetime.now(timezone.utc).strftime(
        "catalog-%Y%m%dT%H%M%S%fZ"
    )
    if any(char.isspace() for char in batch_id) or len(batch_id) > 128:
        raise ValueError("batch_id 必须是不含空白且不超过 128 字符的字符串")
    updated_by = str(updated_by or "").strip() or "catalog_cli"
    if len(updated_by) > 64:
        raise ValueError("updated_by 不能超过 64 字符")
    return batch_id, updated_by


def _ensure_tables(connection: Any) -> None:
    with connection.cursor() as cursor:
        cursor.execute(CATEGORY_LAYOUT_TABLE_SQL)
        cursor.execute(CATEGORY_LAYOUT_STATE_SQL)
        cursor.execute(BATCH_TABLE_SQL)
        cursor.execute(
            "INSERT IGNORE INTO miniapp_category_layout_state "
            "(id, revision, updated_at, updated_by) VALUES (1, 0, '', '')"
        )


def _read_layout(
    connection: Any,
    *,
    for_update: bool = False,
) -> tuple[int, list[dict[str, Any]]]:
    with connection.cursor() as cursor:
        try:
            sql = (
                "SELECT revision FROM miniapp_category_layout_state WHERE id = 1"
            )
            if for_update:
                sql += " FOR UPDATE"
            cursor.execute(sql)
            state = cursor.fetchone() or {}
            cursor.execute(
                "SELECT node_id, parent_id, sort_order "
                "FROM miniapp_category_layout "
                "ORDER BY parent_id, sort_order, node_id"
            )
            rows = cursor.fetchall()
        except Exception as exc:
            if _error_code(exc) == 1146:
                return 0, []
            raise
    return int(state.get("revision") or 0), [
        {
            "node_id": str(row["node_id"]),
            "parent_id": str(row["parent_id"] or ""),
            "sort_order": int(row["sort_order"] or 0),
        }
        for row in rows
    ]


def _snapshot_rows(tree: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "node_id": str(row["id"]),
            "parent_id": str(row["parent_id"] or ""),
            "sort_order": int(row["sort_order"]),
        }
        for row in flatten_category_tree(tree)
    ]


def _ordered_rows(rows: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        rows.values(),
        key=lambda row: (
            str(row.get("parent_id") or ""),
            int(row.get("sort_order") or 0),
            str(row.get("node_id") or ""),
        ),
    )


def _placement_map(tree: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        str(node["id"]): {
            "node_id": str(node["id"]),
            "parent_id": str(node.get("parent_id") or ""),
            "sort_order": int(node.get("sort_order") or 0),
            "position": int(node.get("position") or 0),
            "name": str(node.get("name") or ""),
            "node_type": str(node.get("node_type") or ""),
        }
        for node in flatten_category_tree(tree)
    }


def _resolve_node(
    reference: str,
    placements: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    text = str(reference or "").strip()
    if not text:
        raise ValueError("分类名称或 ID 不能为空")
    if text in placements:
        return placements[text]
    matches = [
        row for row in placements.values() if str(row.get("name") or "") == text
    ]
    if not matches:
        raise ValueError(f"分类不存在：{text}")
    if len(matches) > 1:
        ids = "、".join(sorted(str(item["node_id"]) for item in matches))
        raise ValueError(f"分类名称不唯一：{text}；请改用 ID：{ids}")
    return matches[0]


def _resolve_group(
    reference: str,
    placements: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    parent = _resolve_node(reference, placements)
    if parent.get("node_type") != GROUP_NODE_TYPE:
        raise ValueError(
            f"{parent['name']} 是内容节点，不能接收子分类"
        )
    return parent


def _describe_changes(
    before_tree: list[dict[str, Any]],
    after_tree: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    before = {
        str(node["id"]): node for node in flatten_category_tree(before_tree)
    }
    after = {
        str(node["id"]): node for node in flatten_category_tree(after_tree)
    }
    changes: list[dict[str, Any]] = []
    for node_id, node in after.items():
        previous = before.get(node_id) or {}
        before_key = (
            str(previous.get("parent_id") or ""),
            int(previous.get("position") or 0),
        )
        after_key = (
            str(node.get("parent_id") or ""),
            int(node.get("position") or 0),
        )
        if before_key == after_key:
            continue
        changes.append(
            {
                "node_id": node_id,
                "name": str(node.get("name") or ""),
                "before": {
                    "parent_id": before_key[0],
                    "position": before_key[1],
                },
                "after": {
                    "parent_id": after_key[0],
                    "position": after_key[1],
                },
            }
        )
    return changes


def _write_layout(
    connection: Any,
    rows: Sequence[dict[str, Any]],
    *,
    updated_at: str,
    updated_by: str,
) -> None:
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM miniapp_category_layout")
        for row in rows:
            cursor.execute(
                "INSERT INTO miniapp_category_layout "
                "(node_id, parent_id, sort_order, updated_at, updated_by) "
                "VALUES (%s, %s, %s, %s, %s)",
                (
                    str(row["node_id"]),
                    str(row.get("parent_id") or ""),
                    int(row["sort_order"]),
                    updated_at,
                    updated_by,
                ),
            )


def _record_batch(
    connection: Any,
    *,
    batch_id: str,
    operation: str,
    started_at: str,
    completed_at: str,
    changes: Sequence[dict[str, Any]],
    before_rows: Sequence[dict[str, Any]],
    after_rows: Sequence[dict[str, Any]],
    previous_revision: int,
    new_revision: int,
    updated_by: str,
    target_batch_id: str = "",
) -> None:
    changes_json = json.dumps(
        {
            "updated_by": updated_by,
            "previous_revision": previous_revision,
            "new_revision": new_revision,
            "before": list(before_rows),
            "after": list(after_rows),
            "target_batch_id": target_batch_id,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO daily_ops_batches "
            "(batch_id, operation, status, started_at, completed_at, "
            "source_posts, changes_json, error) "
            "VALUES (%s, %s, 'success', %s, %s, %s, %s, '')",
            (
                batch_id,
                operation,
                started_at,
                completed_at,
                len(changes),
                changes_json,
            ),
        )


def _run_mutation(
    *,
    operation: str,
    apply: bool,
    expect_revision: int | None,
    batch_id: str,
    updated_by: str,
    mutate: Callable[
        [list[dict[str, Any]], list[dict[str, Any]]],
        list[dict[str, Any]],
    ],
    repository_factory: Callable[[], Any] | None = None,
    connect: Callable[[], Any] | None = None,
    target_batch_id: str = "",
) -> dict[str, Any]:
    if apply and expect_revision is None:
        raise ValueError("正式写入必须传入 --expect-revision")
    batch_id, updated_by = _normalise_meta(batch_id, updated_by)
    repository = (
        repository_factory() if repository_factory is not None else MySQLRepository()
    )
    baseline = baseline_category_structure(repository)
    connector = connect or mysql_import.connect_mysql
    connection = connector()
    try:
        if apply:
            _ensure_tables(connection)
            connection.commit()
        current_revision, layout_rows = _read_layout(
            connection,
            for_update=apply,
        )
        if apply and int(expect_revision) != current_revision:
            raise ValueError(
                f"目录版本已变化：预览时为 {expect_revision}，"
                f"当前为 {current_revision}；请重新预览"
            )
        before_tree = apply_category_layout(baseline, layout_rows)
        after_tree = mutate(before_tree, baseline)
        before_rows = _snapshot_rows(before_tree)
        after_rows = _snapshot_rows(after_tree)
        changes = _describe_changes(before_tree, after_tree)
        result: dict[str, Any] = {
            "mode": "apply" if apply else "dry-run",
            "command": operation,
            "batch_id": batch_id,
            "updated_by": updated_by,
            "revision": current_revision,
            "expected_revision": current_revision,
            "before": before_tree,
            "after": after_tree,
            "changes": changes,
        }
        if target_batch_id:
            result["target_batch_id"] = target_batch_id
        if not apply:
            result["apply_hint"] = (
                "使用相同参数并追加 --apply --expect-revision "
                f"{current_revision}"
            )
            return result

        started_at = datetime.now(timezone.utc).isoformat()
        _write_layout(
            connection,
            after_rows,
            updated_at=started_at,
            updated_by=updated_by,
        )
        new_revision = current_revision + 1
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE miniapp_category_layout_state "
                "SET revision = %s, updated_at = %s, updated_by = %s "
                "WHERE id = 1",
                (new_revision, started_at, updated_by),
            )
        completed_at = datetime.now(timezone.utc).isoformat()
        _record_batch(
            connection,
            batch_id=batch_id,
            operation=f"catalog_{operation}",
            started_at=started_at,
            completed_at=completed_at,
            changes=changes,
            before_rows=before_rows,
            after_rows=after_rows,
            previous_revision=current_revision,
            new_revision=new_revision,
            updated_by=updated_by,
            target_batch_id=target_batch_id,
        )
        connection.commit()
        result["new_revision"] = new_revision
        result["completed_at"] = completed_at
        return result
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def show_catalog(
    *,
    repository_factory: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    repository = (
        repository_factory() if repository_factory is not None else MySQLRepository()
    )
    layout = repository.get_category_layout()
    tree = build_category_tree(repository)
    return {
        "mode": "show",
        "revision": int(layout.get("revision") or 0),
        "nodes": flatten_category_tree(tree),
        "tree": tree,
    }


def order_categories(
    parent_reference: str,
    node_references: Sequence[str],
    *,
    apply: bool = False,
    expect_revision: int | None = None,
    batch_id: str = "",
    updated_by: str = "catalog_cli",
    repository_factory: Callable[[], Any] | None = None,
    connect: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    def mutate(
        current_tree: list[dict[str, Any]],
        baseline: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        placements = _placement_map(current_tree)
        parent_text = str(parent_reference or "").strip()
        if parent_text == "root":
            parent_id = ""
        else:
            parent_id = str(_resolve_group(parent_text, placements)["node_id"])
        current_ids = [
            node_id
            for node_id, row in placements.items()
            if str(row["parent_id"]) == parent_id
        ]
        current_ids.sort(key=lambda node_id: int(placements[node_id]["sort_order"]))
        desired_ids: list[str] = []
        for reference in node_references:
            resolved = _resolve_node(reference, placements)
            desired_ids.append(str(resolved["node_id"]))
        if len(set(desired_ids)) != len(desired_ids):
            raise ValueError("整组排序中分类重复")
        if set(desired_ids) != set(current_ids):
            missing = [
                str(placements[node_id]["name"])
                for node_id in current_ids
                if node_id not in desired_ids
            ]
            extra = [
                str(placements[node_id]["name"])
                for node_id in desired_ids
                if node_id not in current_ids
            ]
            details: list[str] = []
            if missing:
                details.append("缺少：" + "、".join(missing))
            if extra:
                details.append("不属于该组：" + "、".join(extra))
            raise ValueError("order 必须完整列出目标组当前直属子项；" + "；".join(details))
        for position, node_id in enumerate(desired_ids, start=1):
            placements[node_id]["parent_id"] = parent_id
            placements[node_id]["sort_order"] = position * 10
        return resolve_category_layout(
            baseline,
            _ordered_rows(
                {
                    node_id: {
                        "node_id": node_id,
                        "parent_id": row["parent_id"],
                        "sort_order": row["sort_order"],
                    }
                    for node_id, row in placements.items()
                }
            ),
        )

    return _run_mutation(
        operation="order",
        apply=apply,
        expect_revision=expect_revision,
        batch_id=batch_id,
        updated_by=updated_by,
        mutate=mutate,
        repository_factory=repository_factory,
        connect=connect,
    )


def move_category(
    node_reference: str,
    position: int,
    *,
    parent_reference: str | None = None,
    to_root: bool = False,
    apply: bool = False,
    expect_revision: int | None = None,
    batch_id: str = "",
    updated_by: str = "catalog_cli",
    repository_factory: Callable[[], Any] | None = None,
    connect: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    if parent_reference is not None and to_root:
        raise ValueError("--parent 与 --root 不能同时使用")

    def mutate(
        current_tree: list[dict[str, Any]],
        baseline: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        placements = _placement_map(current_tree)
        target = _resolve_node(node_reference, placements)
        if target.get("node_type") == GROUP_NODE_TYPE:
            raise ValueError("分组节点固定在一级，不能移动或转换模式")
        node_id = str(target["node_id"])
        source_parent = str(target["parent_id"])
        if to_root:
            target_parent = ""
        elif parent_reference is not None:
            target_parent = str(
                _resolve_group(parent_reference, placements)["node_id"]
            )
        else:
            target_parent = source_parent

        target_siblings = [
            sibling_id
            for sibling_id, row in placements.items()
            if str(row["parent_id"]) == target_parent and sibling_id != node_id
        ]
        target_siblings.sort(
            key=lambda sibling_id: int(placements[sibling_id]["sort_order"])
        )
        position_value = int(position)
        if position_value < 1 or position_value > len(target_siblings) + 1:
            raise ValueError(
                f"目标位置必须在 1 到 {len(target_siblings) + 1} 之间"
            )
        if source_parent != target_parent:
            source_siblings = [
                sibling_id
                for sibling_id, row in placements.items()
                if str(row["parent_id"]) == source_parent and sibling_id != node_id
            ]
            source_siblings.sort(
                key=lambda sibling_id: int(placements[sibling_id]["sort_order"])
            )
            for index, sibling_id in enumerate(source_siblings, start=1):
                placements[sibling_id]["sort_order"] = index * 10
        target_siblings.insert(position_value - 1, node_id)
        placements[node_id]["parent_id"] = target_parent
        for index, sibling_id in enumerate(target_siblings, start=1):
            placements[sibling_id]["parent_id"] = target_parent
            placements[sibling_id]["sort_order"] = index * 10
        return resolve_category_layout(
            baseline,
            _ordered_rows(
                {
                    row_id: {
                        "node_id": row_id,
                        "parent_id": row["parent_id"],
                        "sort_order": row["sort_order"],
                    }
                    for row_id, row in placements.items()
                }
            ),
        )

    return _run_mutation(
        operation="move",
        apply=apply,
        expect_revision=expect_revision,
        batch_id=batch_id,
        updated_by=updated_by,
        mutate=mutate,
        repository_factory=repository_factory,
        connect=connect,
    )


def _read_batch_before_rows(
    connection: Any,
    batch_id: str,
) -> list[dict[str, Any]]:
    with connection.cursor() as cursor:
        try:
            cursor.execute(
                "SELECT operation, changes_json FROM daily_ops_batches "
                "WHERE batch_id = %s",
                (batch_id,),
            )
            row = cursor.fetchone()
        except Exception as exc:
            if _error_code(exc) == 1146:
                raise ValueError("尚无分类调整批次记录") from exc
            raise
    if not row:
        raise ValueError(f"批次不存在：{batch_id}")
    operation = str(row.get("operation") or "")
    if not operation.startswith("catalog_"):
        raise ValueError(f"批次不是分类调整：{batch_id}")
    try:
        changes = json.loads(str(row.get("changes_json") or "{}"))
        before = changes.get("before")
    except (TypeError, ValueError) as exc:
        raise ValueError(f"批次记录无法解析：{batch_id}") from exc
    if not isinstance(before, list):
        raise ValueError(f"批次缺少调整前布局：{batch_id}")
    return [
        {
            "node_id": str(item["node_id"]),
            "parent_id": str(item.get("parent_id") or ""),
            "sort_order": int(item.get("sort_order") or 0),
        }
        for item in before
    ]


def rollback_catalog(
    target_batch_id: str,
    *,
    apply: bool = False,
    expect_revision: int | None = None,
    batch_id: str = "",
    updated_by: str = "catalog_cli",
    repository_factory: Callable[[], Any] | None = None,
    connect: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    target_batch_id = str(target_batch_id or "").strip()
    if not target_batch_id:
        raise ValueError("rollback 必须提供 --batch")
    connector = connect or mysql_import.connect_mysql
    inspect_connection = connector()
    try:
        target_before = _read_batch_before_rows(
            inspect_connection,
            target_batch_id,
        )
    finally:
        inspect_connection.close()

    def mutate(
        current_tree: list[dict[str, Any]],
        baseline: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        try:
            return resolve_category_layout(baseline, target_before)
        except ValueError as exc:
            raise ValueError(f"目标批次与当前目录不兼容：{exc}") from exc

    return _run_mutation(
        operation="rollback",
        apply=apply,
        expect_revision=expect_revision,
        batch_id=batch_id,
        updated_by=updated_by,
        mutate=mutate,
        repository_factory=repository_factory,
        connect=connect,
        target_batch_id=target_batch_id,
    )


def _add_write_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--expect-revision", type=int, default=None)
    parser.add_argument("--batch-id", default="")
    parser.add_argument("--updated-by", default="catalog_cli")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "维护生产 MySQL 的小程序分类顺序与两级归属"
            "（默认只读预检；位置从 1 开始）"
        )
    )
    parser.add_argument("--db-env-file", default="")
    subparsers = parser.add_subparsers(dest="command", required=True)

    show = subparsers.add_parser("show", help="查看当前生效的分类目录和版本")
    show.add_argument("--json", action="store_true")

    order = subparsers.add_parser(
        "order",
        help="完整指定一级目录或某个分组内直属子项的顺序",
    )
    order.add_argument("parent", help="root 或可接收子项的分组名称/ID")
    order.add_argument("nodes", nargs="+", help="按目标顺序列出的完整节点列表")
    _add_write_options(order)

    move = subparsers.add_parser(
        "move",
        help="移动一个内容节点；省略 --parent/--root 表示留在原父级",
    )
    move.add_argument("node", help="中文显示名或稳定 ID")
    move.add_argument("--position", type=int, required=True, help="目标位置，从 1 开始")
    destination = move.add_mutually_exclusive_group()
    destination.add_argument("--parent", default=None, help="目标分组名称或 ID")
    destination.add_argument("--root", action="store_true", help="提为一级入口")
    _add_write_options(move)

    rollback = subparsers.add_parser(
        "rollback",
        help="恢复某个分类调整批次之前的完整目录",
    )
    rollback.add_argument("--batch", required=True, help="要回滚的分类批次号")
    _add_write_options(rollback)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.db_env_file:
            mysql_import.load_mysql_env_file(args.db_env_file)
        if args.command == "show":
            result = show_catalog()
        elif args.command == "order":
            result = order_categories(
                args.parent,
                args.nodes,
                apply=bool(args.apply),
                expect_revision=args.expect_revision,
                batch_id=args.batch_id,
                updated_by=args.updated_by,
            )
        elif args.command == "move":
            result = move_category(
                args.node,
                args.position,
                parent_reference=args.parent,
                to_root=bool(args.root),
                apply=bool(args.apply),
                expect_revision=args.expect_revision,
                batch_id=args.batch_id,
                updated_by=args.updated_by,
            )
        else:
            result = rollback_catalog(
                args.batch,
                apply=bool(args.apply),
                expect_revision=args.expect_revision,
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
