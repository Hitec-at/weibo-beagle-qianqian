from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import mysql_import
import mysql_sync


class MysqlSyncCompareTest(unittest.TestCase):
    def test_compare_streams_tracks_insert_update_delete_and_ignores_timestamps(
        self,
    ) -> None:
        columns = mysql_import.TABLES["post_categories"]
        plan = mysql_sync.compare_streams(
            "post_categories",
            columns,
            [
                ("1", "hot", "rule", "同一", "2026-12-15T01:00:00Z"),
                ("2", "hot", "rule", "新词", "2026-12-15T01:00:00Z"),
                ("3", "hot", "rule", "", "2026-12-15T01:00:00Z"),
            ],
            [
                ("1", "hot", "rule", "同一", "2026-12-14T01:00:00Z"),
                ("2", "hot", "rule", "旧词", "2026-12-15T01:00:00Z"),
                ("4", "hot", "rule", "", "2026-12-15T01:00:00Z"),
            ],
        )

        self.assertEqual(plan.source_count, 3)
        self.assertEqual(plan.target_count, 3)
        self.assertEqual(plan.inserts, (("3", "hot"),))
        self.assertEqual(plan.updates, (("2", "hot"),))
        self.assertEqual(plan.deletes, (("4", "hot"),))
        self.assertEqual(plan.unchanged, 1)

    def test_non_ignored_columns_detect_changed_posts(self) -> None:
        columns = mysql_import.TABLES["posts"]

        def row(fetched_at: str) -> tuple:
            return (
                "1",
                "m1",
                "42",
                "比格钱钱",
                "2026-12-15",
                1,
                "正文",
                "正文",
                1,
                2,
                3,
                "weibo",
                0,
                0,
                0,
                0,
                "[]",
                "",
                "{}",
                fetched_at,
            )

        plan = mysql_sync.compare_streams(
            "posts",
            columns,
            [row("2026-12-15T01:00:00Z")],
            [row("2026-12-14T01:00:00Z")],
        )

        self.assertEqual(plan.updates, (("1",),))
        self.assertEqual(plan.inserts, ())
        self.assertEqual(plan.deletes, ())

    def test_meme_sync_timestamp_alone_is_not_written(self) -> None:
        columns = mysql_import.TABLES["memes"]

        def row(updated_at: str) -> tuple:
            return (
                "chishi",
                "吃屎",
                "behavior",
                "active",
                "[]",
                "来源",
                "解释",
                "[]",
                "[]",
                "[]",
                "边界",
                "",
                None,
                1,
                updated_at,
            )

        plan = mysql_sync.compare_streams(
            "memes",
            columns,
            [row("2026-12-15T01:00:00Z")],
            [row("2026-12-14T01:00:00Z")],
        )

        self.assertEqual(plan.updates, ())
        self.assertEqual(plan.unchanged, 1)

    def test_validate_plans_rejects_older_local_corpus(self) -> None:
        columns = mysql_import.TABLES["posts"]

        def row(post_id: str) -> tuple:
            return (
                post_id,
                post_id,
                "42",
                "比格钱钱",
                "2026-12-15",
                1,
                "正文",
                "正文",
                0,
                0,
                0,
                "weibo",
                0,
                0,
                0,
                0,
                "[]",
                "",
                "{}",
                "2026-12-15T01:00:00Z",
            )

        plan = mysql_sync.compare_streams(
            "posts",
            columns,
            [row("1")],
            [row("1"), row("2")],
        )
        with self.assertRaises(mysql_sync.SyncSafetyError):
            mysql_sync.validate_plans([plan])

    def test_validate_plans_requires_explicit_approval_for_large_deletes(
        self,
    ) -> None:
        columns = mysql_import.TABLES["post_categories"]
        target = [
            (str(index), "hot", "rule", "", "2026-12-15T01:00:00Z")
            for index in range(101)
        ]
        plan = mysql_sync.compare_streams(
            "post_categories",
            columns,
            [],
            target,
        )

        with self.assertRaises(mysql_sync.SyncSafetyError):
            mysql_sync.validate_plans([plan])
        mysql_sync.validate_plans([plan], allow_large_delete=True)

    def test_upsert_and_delete_sql_use_safe_identifiers(self) -> None:
        columns = mysql_import.TABLES["post_categories"]
        upsert = mysql_sync._upsert_sql("post_categories", columns)
        self.assertIn("INSERT INTO `post_categories`", upsert)
        self.assertIn("ON DUPLICATE KEY UPDATE", upsert)
        self.assertNotIn("`post_id` = VALUES(`post_id`)", upsert)

        delete, _ = mysql_sync._delete_sql("post_categories", 2)
        self.assertIn("WHERE (`post_id`, `category`) IN", delete)
        self.assertEqual(delete.count("%s"), 4)


class MysqlEnvFileTest(unittest.TestCase):
    def test_load_mysql_env_file_only_loads_allowed_missing_keys(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "db.env"
            path.write_text(
                "\n".join(
                    [
                        "MINIAPP_DB_HOST=db.example.test",
                        "MINIAPP_DB_PASSWORD=dummy-local-value",
                        "UNRELATED_SECRET=must-not-load",
                    ]
                ),
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"MINIAPP_DB_HOST": "kept"}, clear=True):
                loaded = mysql_import.load_mysql_env_file(path)

                self.assertEqual(os.environ["MINIAPP_DB_HOST"], "kept")
                self.assertEqual(
                    os.environ["MINIAPP_DB_PASSWORD"],
                    "dummy-local-value",
                )
                self.assertNotIn("UNRELATED_SECRET", os.environ)
                self.assertEqual(
                    loaded,
                    ["MINIAPP_DB_PASSWORD"],
                )


if __name__ == "__main__":
    unittest.main()
