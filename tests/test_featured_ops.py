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
        if "FROM posts WHERE id IN" in sql:
            requested = set(params)
            self.rows = [
                row for row in self.connection.posts if row["id"] in requested
            ]
            return
        if "SELECT post_id, media_index" in sql:
            if not self.connection.table_exists:
                raise RuntimeError(1146, "featured_posts does not exist")
            self.rows = list(self.connection.current)
            return
        if "CREATE TABLE IF NOT EXISTS featured_posts" in sql:
            self.connection.table_exists = True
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


class FeaturedOpsTest(unittest.TestCase):
    def test_parse_choices_accepts_default_and_explicit_media_index(self) -> None:
        result = featured_ops.parse_choices(
            ["4970565479960274", "5161924133912999:2"]
        )

        self.assertEqual(
            result,
            [
                {"post_id": "4970565479960274", "media_index": 0},
                {"post_id": "5161924133912999", "media_index": 2},
            ],
        )

    def test_parse_choices_rejects_duplicates_bad_index_and_overflow(self) -> None:
        cases = [
            ["201", "201:1"],
            ["201:abc"],
            ["201:50"],
            ["1", "2", "3", "4", "5", "6"],
        ]
        for items in cases:
            with self.subTest(items=items):
                with self.assertRaises(ValueError):
                    featured_ops.parse_choices(items)

    def test_replace_dry_run_validates_media_without_writing(self) -> None:
        connection = FakeConnection()

        result = featured_ops.replace_featured(
            ["201", "202:1"],
            apply=False,
            connect=lambda: connection,
        )

        self.assertEqual(result["mode"], "dry-run")
        self.assertEqual(
            [(item["post_id"], item["media_index"]) for item in result["items"]],
            [("201", 0), ("202", 1)],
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
            ["202:1", "201"],
            apply=True,
            batch_id="featured-test",
            updated_by="unit-test",
            connect=lambda: connection,
        )

        self.assertEqual(result["mode"], "apply")
        self.assertEqual(connection.commits, 1)
        self.assertEqual(connection.rollbacks, 0)
        statements = [sql.strip() for sql, _ in connection.executed]
        self.assertTrue(any("CREATE TABLE IF NOT EXISTS featured_posts" in sql for sql in statements))
        self.assertTrue(any(sql.startswith("UPDATE featured_posts") for sql in statements))
        self.assertEqual(
            sum(sql.startswith("INSERT INTO featured_posts") for sql in statements),
            2,
        )
        self.assertTrue(
            any(sql.startswith("INSERT INTO daily_ops_batches") for sql in statements)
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
        with self.assertRaisesRegex(ValueError, "没有第 8 个媒体"):
            featured_ops.replace_featured(
                ["202:8"],
                connect=lambda: connection,
            )


if __name__ == "__main__":
    unittest.main()
