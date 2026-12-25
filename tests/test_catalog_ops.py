from __future__ import annotations

import copy
import json
import unittest

import catalog_ops
from app.miniapp_catalog import flatten_category_tree, resolve_category_layout


class FakeDatabase:
    def __init__(self):
        self.tables_ready = False
        self.revision = 0
        self.layout: dict[str, dict] = {}
        self.batches: dict[str, dict] = {}


class FakeCursor:
    def __init__(self, connection):
        self.connection = connection
        self.rows: list[dict] = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql, params=()):
        database = self.connection.database
        normalized = " ".join(sql.split())
        if "CREATE TABLE IF NOT EXISTS miniapp_category_layout" in normalized:
            database.tables_ready = True
            self.rows = []
            return
        if "INSERT IGNORE INTO miniapp_category_layout_state" in normalized:
            if not database.tables_ready:
                raise RuntimeError(1146, "table missing")
            self.rows = []
            return
        if normalized.startswith(
            "SELECT revision FROM miniapp_category_layout_state"
        ):
            if not database.tables_ready:
                raise RuntimeError(1146, "table missing")
            self.rows = [{"revision": int(database.revision)}]
            return
        if normalized.startswith(
            "SELECT node_id, parent_id, sort_order FROM miniapp_category_layout"
        ):
            if not database.tables_ready:
                raise RuntimeError(1146, "table missing")
            self.rows = sorted(
                copy.deepcopy(list(database.layout.values())),
                key=lambda row: (
                    str(row["parent_id"]),
                    int(row["sort_order"]),
                    str(row["node_id"]),
                ),
            )
            return
        if normalized == "DELETE FROM miniapp_category_layout":
            database.layout.clear()
            self.rows = []
            return
        if normalized.startswith("INSERT INTO miniapp_category_layout"):
            node_id, parent_id, sort_order, updated_at, updated_by = params
            database.layout[str(node_id)] = {
                "node_id": str(node_id),
                "parent_id": str(parent_id or ""),
                "sort_order": int(sort_order),
                "updated_at": str(updated_at),
                "updated_by": str(updated_by),
            }
            self.rows = []
            return
        if normalized.startswith("UPDATE miniapp_category_layout_state"):
            revision, updated_at, updated_by = params
            database.revision = int(revision)
            self.rows = []
            return
        if normalized.startswith("SELECT operation, changes_json"):
            if not database.tables_ready:
                raise RuntimeError(1146, "table missing")
            batch_id = str(params[0])
            row = database.batches.get(batch_id)
            self.rows = [copy.deepcopy(row)] if row else []
            return
        if normalized.startswith("INSERT INTO daily_ops_batches"):
            (
                batch_id,
                operation,
                started_at,
                completed_at,
                source_posts,
                changes_json,
            ) = params
            if batch_id in database.batches:
                raise RuntimeError("duplicate batch")
            database.batches[str(batch_id)] = {
                "batch_id": str(batch_id),
                "operation": str(operation),
                "started_at": str(started_at),
                "completed_at": str(completed_at),
                "source_posts": int(source_posts),
                "changes_json": str(changes_json),
            }
            self.rows = []
            return
        self.rows = []

    def fetchone(self):
        return dict(self.rows[0]) if self.rows else None

    def fetchall(self):
        return [dict(row) for row in self.rows]


class FakeConnection:
    def __init__(self, database: FakeDatabase):
        self.database = database
        self.original = self._snapshot()
        self.closed = False
        self.commits = 0
        self.rollbacks = 0

    def _snapshot(self):
        return (
            self.database.tables_ready,
            copy.deepcopy(self.database.revision),
            copy.deepcopy(self.database.layout),
            copy.deepcopy(self.database.batches),
        )

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.commits += 1
        self.original = self._snapshot()

    def rollback(self):
        self.rollbacks += 1
        ready, revision, layout, batches = self.original
        self.database.tables_ready = ready
        self.database.revision = revision
        self.database.layout = layout
        self.database.batches = batches

    def close(self):
        self.closed = True


class FakeRepository:
    def __init__(self, database: FakeDatabase | None = None):
        self.database = database

    def list_memes(self, kind: str) -> list[dict]:
        rows = {
            "behavior": [
                {
                    "slug": "chishi",
                    "name": "吃屎",
                    "kind": "behavior",
                    "sort_order": 10,
                    "post_count": 1,
                }
            ],
            "fan_fiction": [
                {
                    "slug": "pangzhuazhua",
                    "name": "胖爪爪",
                    "kind": "fan_fiction",
                    "sort_order": 0,
                    "post_count": 1,
                },
                {
                    "slug": "cunzhang",
                    "name": "村长",
                    "kind": "fan_fiction",
                    "sort_order": 6,
                    "post_count": 1,
                },
            ],
        }
        return rows.get(kind, [])

    def alias_post_counts(self) -> dict[str, int]:
        return {
            "cunzhang": 1,
            "yang-qianqian": 0,
            "lao-zhu": 1,
            "hua-zhu": 0,
            "gonggong": 0,
        }

    def scope_count(self, scope: str) -> int:
        return 0

    def get_category_layout(self) -> dict:
        if self.database is None or not self.database.tables_ready:
            return {"revision": 0, "nodes": []}
        return {
            "revision": self.database.revision,
            "nodes": copy.deepcopy(list(self.database.layout.values())),
        }


class CatalogOpsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.database = FakeDatabase()
        self.repository = FakeRepository(self.database)

    def _connect(self):
        return FakeConnection(self.database)

    def _order_values(self, result: dict, parent_id: str = "") -> list[str]:
        rows = [
            row
            for row in flatten_category_tree(result["after"])
            if str(row.get("parent_id") or "") == parent_id
        ]
        rows.sort(key=lambda row: int(row["order"]))
        return [str(row["id"]) for row in rows]

    def test_show_uses_baseline_without_creating_tables(self) -> None:
        result = catalog_ops.show_catalog(
            repository_factory=lambda: self.repository
        )

        self.assertEqual(result["revision"], 0)
        self.assertEqual(
            [row["id"] for row in result["tree"]],
            ["memes", "fan-memes", "meme:chongni", "mengqian-interactions"],
        )
        self.assertFalse(self.database.tables_ready)

    def test_order_dry_run_accepts_names_and_does_not_write(self) -> None:
        result = catalog_ops.order_categories(
            "i钱创作",
            ["钱田村故事", "胖爪爪", "村长", "杨钱钱", "老猪", "花猪", "公公"],
            repository_factory=lambda: self.repository,
            connect=self._connect,
        )

        self.assertEqual(result["mode"], "dry-run")
        self.assertEqual(result["revision"], 0)
        self.assertEqual(
            self._order_values(result, "fan-memes")[:2],
            ["meme:cunzhang", "meme:pangzhuazhua"],
        )
        self.assertFalse(self.database.tables_ready)
        self.assertEqual(self.database.layout, {})
        self.assertEqual(self.database.batches, {})

    def test_order_requires_complete_children_and_group_parent(self) -> None:
        with self.assertRaises(ValueError):
            catalog_ops.order_categories(
                "i钱创作",
                ["钱田村故事", "胖爪爪"],
                repository_factory=lambda: self.repository,
                connect=self._connect,
            )
        with self.assertRaises(ValueError):
            catalog_ops.order_categories(
                "萌钱互动",
                ["吃屎"],
                repository_factory=lambda: self.repository,
                connect=self._connect,
            )

    def test_apply_requires_preview_revision_and_rejects_stale_value(self) -> None:
        with self.assertRaises(ValueError):
            catalog_ops.move_category(
                "钱田村故事",
                1,
                apply=True,
                repository_factory=lambda: self.repository,
                connect=self._connect,
            )
        with self.assertRaises(ValueError):
            catalog_ops.move_category(
                "钱田村故事",
                1,
                apply=True,
                expect_revision=9,
                repository_factory=lambda: self.repository,
                connect=self._connect,
            )
        self.assertEqual(self.database.revision, 0)

    def test_move_reparent_apply_saves_snapshot_and_increments_revision(self) -> None:
        result = catalog_ops.move_category(
            "胖爪爪",
            1,
            parent_reference="N宗罪",
            apply=True,
            expect_revision=0,
            batch_id="catalog-move-1",
            updated_by="tester",
            repository_factory=lambda: self.repository,
            connect=self._connect,
        )

        self.assertEqual(result["mode"], "apply")
        self.assertEqual(result["new_revision"], 1)
        self.assertEqual(self.database.revision, 1)
        self.assertEqual(
            self.database.layout["meme:pangzhuazhua"]["parent_id"],
            "memes",
        )
        self.assertEqual(
            self.database.layout["meme:pangzhuazhua"]["sort_order"],
            10,
        )
        self.assertEqual(len(self.database.layout), 12)
        batch = self.database.batches["catalog-move-1"]
        self.assertEqual(batch["operation"], "catalog_move")
        changes = json.loads(batch["changes_json"])
        self.assertEqual(changes["previous_revision"], 0)
        self.assertEqual(changes["new_revision"], 1)
        self.assertEqual(changes["updated_by"], "tester")
        self.assertTrue(changes["before"])
        self.assertTrue(changes["after"])

        with self.assertRaises(ValueError):
            catalog_ops.move_category(
                "钱田村故事",
                1,
                apply=True,
                expect_revision=0,
                repository_factory=lambda: self.repository,
                connect=self._connect,
            )

    def test_group_node_cannot_move_and_content_node_can_promote(self) -> None:
        with self.assertRaises(ValueError):
            catalog_ops.move_category(
                "i钱创作",
                1,
                repository_factory=lambda: self.repository,
                connect=self._connect,
            )

        result = catalog_ops.move_category(
            "萌钱互动",
            1,
            to_root=True,
            repository_factory=lambda: self.repository,
            connect=self._connect,
        )
        self.assertEqual(
            self._order_values(result, "")[:2],
            ["mengqian-interactions", "memes"],
        )

    def test_rollback_restores_before_layout_and_records_new_batch(self) -> None:
        original = catalog_ops.order_categories(
            "i钱创作",
            ["钱田村故事", "胖爪爪", "村长", "杨钱钱", "老猪", "花猪", "公公"],
            apply=True,
            expect_revision=0,
            batch_id="catalog-order-1",
            repository_factory=lambda: self.repository,
            connect=self._connect,
        )
        self.assertEqual(original["new_revision"], 1)

        preview = catalog_ops.rollback_catalog(
            "catalog-order-1",
            repository_factory=lambda: self.repository,
            connect=self._connect,
        )
        self.assertEqual(preview["revision"], 1)
        self.assertEqual(
            self._order_values(preview, "fan-memes"),
            [
                "meme:pangzhuazhua",
                "meme:cunzhang",
                "alias:cunzhang",
                "alias:yang-qianqian",
                "alias:lao-zhu",
                "alias:hua-zhu",
                "alias:gonggong",
            ],
        )

        applied = catalog_ops.rollback_catalog(
            "catalog-order-1",
            apply=True,
            expect_revision=1,
            batch_id="catalog-rollback-1",
            repository_factory=lambda: self.repository,
            connect=self._connect,
        )
        self.assertEqual(applied["new_revision"], 2)
        self.assertEqual(self.database.revision, 2)
        self.assertEqual(
            self.database.layout["meme:pangzhuazhua"]["sort_order"],
            10,
        )
        rollback_batch = self.database.batches["catalog-rollback-1"]
        self.assertEqual(rollback_batch["operation"], "catalog_rollback")
        rollback_changes = json.loads(rollback_batch["changes_json"])
        self.assertEqual(
            rollback_changes["target_batch_id"],
            "catalog-order-1",
        )

    def test_non_catalog_batch_cannot_be_rolled_back(self) -> None:
        self.database.tables_ready = True
        self.database.batches["featured-1"] = {
            "batch_id": "featured-1",
            "operation": "featured_replace",
            "started_at": "",
            "completed_at": "",
            "source_posts": 1,
            "changes_json": json.dumps({"before": []}),
        }
        with self.assertRaises(ValueError):
            catalog_ops.rollback_catalog(
                "featured-1",
                repository_factory=lambda: self.repository,
                connect=self._connect,
            )

    def test_ambiguous_display_name_requires_stable_id(self) -> None:
        placements = {
            "meme:one": {"node_id": "meme:one", "name": "同名", "node_type": "content"},
            "alias:two": {"node_id": "alias:two", "name": "同名", "node_type": "content"},
        }
        with self.assertRaisesRegex(ValueError, "请改用 ID"):
            catalog_ops._resolve_node("同名", placements)
        self.assertEqual(
            catalog_ops._resolve_node("alias:two", placements)["node_id"],
            "alias:two",
        )

    def test_duplicate_batch_id_rolls_back_layout_and_revision(self) -> None:
        catalog_ops.order_categories(
            "i钱创作",
            ["钱田村故事", "胖爪爪", "村长", "杨钱钱", "老猪", "花猪", "公公"],
            apply=True,
            expect_revision=0,
            batch_id="same-batch",
            repository_factory=lambda: self.repository,
            connect=self._connect,
        )
        before_layout = copy.deepcopy(self.database.layout)
        before_revision = self.database.revision
        with self.assertRaises(RuntimeError):
            catalog_ops.order_categories(
                "i钱创作",
                ["胖爪爪", "钱田村故事", "村长", "杨钱钱", "老猪", "花猪", "公公"],
                apply=True,
                expect_revision=1,
                batch_id="same-batch",
                repository_factory=lambda: self.repository,
                connect=self._connect,
            )
        self.assertEqual(self.database.layout, before_layout)
        self.assertEqual(self.database.revision, before_revision)

    def test_new_baseline_node_appends_after_saved_layout(self) -> None:
        baseline = [
            {
                "id": "g",
                "name": "分组",
                "node_type": "group",
                "order": 10,
                "children": [
                    {"id": "a", "name": "A", "node_type": "content", "order": 10},
                    {"id": "b", "name": "B", "node_type": "content", "order": 20},
                    {"id": "c", "name": "C", "node_type": "content", "order": 30},
                ],
            },
            {
                "id": "x",
                "name": "X",
                "node_type": "content",
                "order": 20,
                "children": [],
            },
        ]
        layout = [
            {"node_id": "g", "parent_id": "", "sort_order": 10},
            {"node_id": "x", "parent_id": "", "sort_order": 20},
            {"node_id": "a", "parent_id": "g", "sort_order": 20},
            {"node_id": "b", "parent_id": "g", "sort_order": 10},
        ]

        resolved = resolve_category_layout(baseline, layout)

        self.assertEqual(
            [item["id"] for item in resolved[0]["children"]],
            ["b", "a", "c"],
        )


if __name__ == "__main__":
    unittest.main()
