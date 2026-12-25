from __future__ import annotations

import json
import unittest

import featured_ops


class FakeCursor:
    def __init__(self, connection):
        self.connection = connection
        self.rows: list[dict] = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql, params=()):
        self.connection.executed.append((sql, params))
        normalized = " ".join(sql.split())
        if "FROM posts WHERE id IN" in normalized:
            requested = set(params)
            self.rows = [
                row for row in self.connection.posts if row["id"] in requested
            ]
            return
        if normalized.startswith("SELECT post_id, media_index"):
            if not self.connection.table_exists:
                raise RuntimeError(1146, "featured_posts does not exist")
            self.rows = sorted(
                self.connection.current,
                key=lambda row: (row["sort_order"], str(row["post_id"])),
            )
            return
        if "CREATE TABLE IF NOT EXISTS featured_posts" in normalized:
            self.connection.table_exists = True
            self.rows = []
            return
        if normalized.startswith("UPDATE featured_posts SET enabled = 0"):
            updated_at, updated_by = params[:2]
            if "WHERE post_id = %s" in normalized:
                post_id = str(params[2])
                targets = [
                    row
                    for row in self.connection.current
                    if str(row["post_id"]) == post_id
                ]
            else:
                targets = list(self.connection.current)
            for row in targets:
                row["enabled"] = 0
                row["updated_at"] = updated_at
                row["updated_by"] = updated_by
            self.rows = []
            return
        if normalized.startswith("INSERT INTO featured_posts"):
            post_id, media_index, sort_order, updated_at, updated_by = params
            existing = next(
                (
                    row
                    for row in self.connection.current
                    if str(row["post_id"]) == str(post_id)
                ),
                None,
            )
            if existing is None:
                self.connection.current.append(
                    {
                        "post_id": str(post_id),
                        "media_index": int(media_index),
                        "sort_order": int(sort_order),
                        "enabled": 1,
                        "updated_at": updated_at,
                        "updated_by": updated_by,
                    }
                )
            else:
                existing.update(
                    {
                        "media_index": int(media_index),
                        "sort_order": int(sort_order),
                        "enabled": 1,
                        "updated_at": updated_at,
                        "updated_by": updated_by,
                    }
                )
            self.rows = []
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
            self.connection.batches.append(
                {
                    "batch_id": batch_id,
                    "operation": operation,
                    "started_at": started_at,
                    "completed_at": completed_at,
                    "source_posts": source_posts,
                    "changes": json.loads(changes_json),
                }
            )
            self.rows = []
            return
        self.rows = []

    def fetchall(self):
        return list(self.rows)


class FakeConnection:
    def __init__(self):
        self.table_exists = False
        self.current: list[dict] = []
        self.executed: list[tuple[str, tuple]] = []
        self.batches: list[dict] = []
        self.posts = [
            {
                "id": "201",
                "text_plain": "视频微博",
                "raw_json": json.dumps(
                    {
                        "mix_media_info": {
                            "items": [
                                {
                                    "type": "video",
                                    "data": {
                                        "object_type": "video",
                                        "object_id": "1034:demo",
                                        "page_pic": "https://wx.example/poster.jpg",
                                        "media_info": {
                                            "stream_url": "https://f.video.example/v.mp4"
                                        },
                                    },
                                }
                            ]
                        }
                    },
                    ensure_ascii=False,
                ),
                "pics_json": "[]",
            },
            {
                "id": "202",
                "text_plain": "多图微博",
                "raw_json": "{}",
                "pics_json": json.dumps(
                    [
                        {"thumb": "https://wx.example/a-thumb.jpg", "url": "https://wx.example/a.jpg"},
                        {"thumb": "https://wx.example/b-thumb.jpg", "url": "https://wx.example/b.jpg"},
                    ]
                ),
            },
            {
                "id": "203",
                "text_plain": "混合媒体微博",
                "raw_json": json.dumps(
                    {
                        "mix_media_info": {
                            "items": [
                                {
                                    "type": "pic",
                                    "data": {
                                        "bmiddle": {
                                            "url": "https://wx.example/mix-thumb.jpg"
                                        },
                                        "large": {
                                            "url": "https://wx.example/mix.jpg"
                                        },
                                    },
                                },
                                {
                                    "type": "video",
                                    "data": {
                                        "object_type": "video",
                                        "object_id": "1034:mixvideo",
                                        "page_pic": "https://wx.example/mix-video.jpg",
                                        "media_info": {
                                            "stream_url": "https://f.video.example/mix.mp4"
                                        },
                                    },
                                },
                            ]
                        }
                    },
                    ensure_ascii=False,
                ),
                "pics_json": "[]",
            },
        ]
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


def featured_row(
    post_id: str,
    *,
    media_index: int = 0,
    sort_order: int = 10,
    enabled: int = 1,
) -> dict:
    return {
        "post_id": post_id,
        "media_index": media_index,
        "sort_order": sort_order,
        "enabled": enabled,
        "updated_at": "2026-12-25T00:00:00+00:00",
        "updated_by": "seed",
    }


class FeaturedOpsTest(unittest.TestCase):
    def test_parse_choices_converts_one_based_media_positions(self) -> None:
        result = featured_ops.parse_choices(
            ["4970565479960274", "5161924133912999:2", "202:50"]
        )

        self.assertEqual(
            result,
            [
                {"post_id": "4970565479960274", "media_index": 0},
                {"post_id": "5161924133912999", "media_index": 1},
                {"post_id": "202", "media_index": 49},
            ],
        )

    def test_parse_choices_rejects_duplicates_zero_position_and_overflow(self) -> None:
        cases = [
            ["201", "201:1"],
            ["201:abc"],
            ["201:0"],
            ["201:51"],
            ["1", "2", "3", "4", "5", "6"],
        ]
        for items in cases:
            with self.subTest(items=items):
                with self.assertRaises(ValueError):
                    featured_ops.parse_choices(items)

    def test_replace_dry_run_uses_mixed_media_order_without_writing(self) -> None:
        connection = FakeConnection()

        result = featured_ops.replace_featured(
            ["203:2", "202:1"],
            apply=False,
            connect=lambda: connection,
        )

        self.assertEqual(result["mode"], "dry-run")
        self.assertEqual(
            [
                (
                    item["position"],
                    item["post_id"],
                    item["media_position"],
                    item["media_index"],
                )
                for item in result["items"]
            ],
            [(1, "203", 2, 1), (2, "202", 1, 0)],
        )
        self.assertEqual(
            [item["media_type"] for item in result["items"]],
            ["video", "image"],
        )
        self.assertEqual(connection.commits, 0)
        self.assertFalse(
            any(
                sql.startswith(("UPDATE featured_posts", "INSERT INTO featured_posts"))
                for sql, _ in connection.executed
            )
        )
        self.assertTrue(connection.closed)

    def test_replace_apply_updates_order_and_records_batch(self) -> None:
        connection = FakeConnection()

        result = featured_ops.replace_featured(
            ["202:2", "201"],
            apply=True,
            batch_id="featured-test",
            updated_by="unit-test",
            connect=lambda: connection,
        )

        self.assertEqual(result["mode"], "apply")
        self.assertEqual(connection.commits, 1)
        self.assertEqual(connection.rollbacks, 0)
        active = sorted(
            (row for row in connection.current if row["enabled"] == 1),
            key=lambda row: (row["sort_order"], row["post_id"]),
        )
        self.assertEqual(
            [(row["post_id"], row["media_index"], row["sort_order"]) for row in active],
            [("202", 1, 10), ("201", 0, 20)],
        )
        self.assertEqual(len(connection.batches), 1)
        self.assertEqual(connection.batches[0]["operation"], "featured_replace")
        self.assertEqual(
            connection.batches[0]["changes"]["after"][0]["media_position"],
            2,
        )
        self.assertTrue(connection.closed)

    def test_replace_rejects_missing_post_and_missing_media(self) -> None:
        connection = FakeConnection()
        with self.assertRaisesRegex(ValueError, "微博未收录"):
            featured_ops.replace_featured(
                ["999"],
                connect=lambda: connection,
            )

        connection = FakeConnection()
        with self.assertRaisesRegex(ValueError, "只有 2 个媒体，不能选择第 8 个媒体"):
            featured_ops.replace_featured(
                ["202:8"],
                connect=lambda: connection,
            )

    def test_show_lists_active_cards_with_media_position_and_type(self) -> None:
        connection = FakeConnection()
        connection.table_exists = True
        connection.current = [
            featured_row("203", media_index=1, sort_order=10),
            featured_row("202", media_index=1, sort_order=20),
            featured_row("201", sort_order=5, enabled=0),
        ]

        result = featured_ops.show_featured(connect=lambda: connection)

        self.assertEqual(
            [
                (
                    item["position"],
                    item["post_id"],
                    item["media_position"],
                    item["media_type"],
                )
                for item in result["items"]
            ],
            [(1, "203", 2, "video"), (2, "202", 2, "image")],
        )
        self.assertTrue(all(item["valid"] for item in result["items"]))
        self.assertTrue(connection.closed)

    def test_set_dry_run_updates_only_target_and_preserves_other_slots(self) -> None:
        connection = FakeConnection()
        connection.table_exists = True
        connection.current = [
            featured_row("201", sort_order=10),
            featured_row("202", sort_order=20),
        ]

        result = featured_ops.set_featured(
            1,
            "203:2",
            apply=False,
            connect=lambda: connection,
        )

        self.assertEqual(result["mode"], "dry-run")
        self.assertEqual(result["selected"]["post_id"], "203")
        self.assertEqual(result["selected"]["media_position"], 2)
        self.assertEqual(result["selected"]["media_type"], "video")
        self.assertEqual(
            [
                (item["position"], item["post_id"], item["media_position"], item["sort_order"])
                for item in result["items"]
            ],
            [(1, "203", 2, 10), (2, "202", 1, 20)],
        )
        self.assertEqual(connection.commits, 0)
        self.assertFalse(
            any(
                " ".join(sql.split()).startswith(
                    ("UPDATE featured_posts", "INSERT INTO featured_posts")
                )
                for sql, _ in connection.executed
            )
        )

    def test_set_apply_replaces_one_card_and_records_batch(self) -> None:
        connection = FakeConnection()
        connection.table_exists = True
        connection.current = [
            featured_row("201", sort_order=10),
            featured_row("202", sort_order=20),
        ]

        result = featured_ops.set_featured(
            2,
            "203:2",
            apply=True,
            batch_id="featured-set-test",
            updated_by="unit-test",
            connect=lambda: connection,
        )

        self.assertEqual(result["mode"], "apply")
        self.assertEqual(connection.commits, 1)
        active = sorted(
            (row for row in connection.current if row["enabled"] == 1),
            key=lambda row: (row["sort_order"], row["post_id"]),
        )
        self.assertEqual(
            [(row["post_id"], row["media_index"], row["sort_order"]) for row in active],
            [("201", 0, 10), ("203", 1, 20)],
        )
        disabled = next(row for row in connection.current if row["post_id"] == "202")
        self.assertEqual(disabled["enabled"], 0)
        self.assertEqual(len(connection.batches), 1)
        self.assertEqual(connection.batches[0]["operation"], "featured_set")
        self.assertEqual(connection.batches[0]["source_posts"], 2)
        self.assertEqual(
            connection.batches[0]["changes"]["after"][1]["media_position"],
            2,
        )

    def test_set_same_post_changes_only_media_index(self) -> None:
        connection = FakeConnection()
        connection.table_exists = True
        connection.current = [featured_row("202", sort_order=10)]

        featured_ops.set_featured(
            1,
            "202:2",
            apply=True,
            connect=lambda: connection,
        )

        self.assertEqual(connection.current[0]["post_id"], "202")
        self.assertEqual(connection.current[0]["media_index"], 1)
        self.assertFalse(
            any(
                "UPDATE featured_posts" in " ".join(sql.split())
                for sql, _ in connection.executed
            )
        )
        self.assertEqual(connection.batches[0]["operation"], "featured_set")

    def test_set_rejects_invalid_position_duplicate_and_missing_media(self) -> None:
        connection = FakeConnection()
        connection.table_exists = True
        connection.current = [
            featured_row("201", sort_order=10),
            featured_row("202", sort_order=20),
        ]
        with self.assertRaisesRegex(ValueError, "只有 2 张启用的轮播卡片"):
            featured_ops.set_featured(
                3,
                "203",
                connect=lambda: connection,
            )
        with self.assertRaisesRegex(ValueError, "卡片位置必须从 1 开始"):
            featured_ops.set_featured(
                0,
                "203",
                connect=lambda: connection,
            )
        with self.assertRaisesRegex(ValueError, "已在第 2 位"):
            featured_ops.set_featured(
                1,
                "202",
                connect=lambda: connection,
            )
        with self.assertRaisesRegex(ValueError, "只有 1 个媒体，不能选择第 2 个媒体"):
            featured_ops.set_featured(
                1,
                "201:2",
                connect=lambda: connection,
            )

    def test_cli_parser_supports_one_based_set_input(self) -> None:
        args = featured_ops.build_parser().parse_args(
            ["set", "1", "4970565479960274:4", "--apply"]
        )

        self.assertEqual(args.command, "set")
        self.assertEqual(args.position, 1)
        self.assertEqual(args.item, "4970565479960274:4")
        self.assertTrue(args.apply)


if __name__ == "__main__":
    unittest.main()
