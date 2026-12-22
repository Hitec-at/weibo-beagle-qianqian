from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from starlette.requests import Request

import store
from app import main
from app.miniapp_repository import MySQLRepository


def request_for(path: str, query: bytes = b"") -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "scheme": "https",
            "server": ("testserver", 443),
            "path": path,
            "query_string": query,
            "headers": [],
        }
    )


class FakeRepository:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.post = {
            "id": "5284063264377508",
            "mid": "m528",
            "uid": "42",
            "screen_name": "比格钱钱",
            "created_at": "2026-12-21 10:00",
            "ts": 1_795_000_000,
            "text": "钱钱在钱田村",
            "text_plain": "MySQL 生产的真实微博",
            "reposts_count": 2,
            "comments_count": 3,
            "attitudes_count": 10,
            "source": "微博网页版",
            "is_longtext": 0,
            "is_video": 0,
            "is_live": 0,
            "has_pics": 1,
            "pics_json": json.dumps(
                [
                    {
                        "thumb": "https://wx1.sinaimg.cn/thumb.jpg",
                        "url": "https://wx1.sinaimg.cn/large.jpg",
                    }
                ],
                ensure_ascii=False,
            ),
            "retweeted_user": "",
            "raw_json": "{}",
            "is_mengqian_cp": 0,
        }

    def count_posts(self) -> int:
        return 1

    def count_list_posts(self, **kwargs) -> int:
        self.calls.append(("count_list_posts", kwargs))
        return 1

    def count_search(self, query: str, category: str = "") -> int:
        self.calls.append(
            ("count_search", {"query": query, "category": category})
        )
        return 1

    def list_posts(self, **kwargs) -> dict:
        self.calls.append(("list_posts", kwargs))
        return {"items": [self.post], "total": 1}

    def search_posts(self, **kwargs) -> dict:
        self.calls.append(("search_posts", kwargs))
        return {"items": [self.post], "total": 1}

    def list_memes(self, kind: str) -> list[dict]:
        if kind == "behavior":
            return [
                {
                    "slug": "chishi",
                    "name": "吃屎",
                    "kind": "behavior",
                    "status": "active",
                }
            ]
        return [
            {
                "slug": "pangzhuazhua",
                "name": "胖爪爪",
                "kind": "fan_fiction",
                "status": "active",
            }
        ]

    def get_meme(self, slug: str) -> dict | None:
        if slug == "chishi":
            return {
                "slug": "chishi",
                "name": "吃屎",
                "kind": "behavior",
                "status": "active",
            }
        if slug == "pangzhuazhua":
            return {
                "slug": "pangzhuazhua",
                "name": "胖爪爪",
                "kind": "fan_fiction",
                "status": "active",
            }
        if slug == "chongni":
            return {
                "slug": "chongni",
                "name": "比格之家",
                "kind": "family_interaction",
                "status": "active",
            }
        return None

    def get_post(self, post_id: str) -> dict | None:
        self.calls.append(("get_post", {"post_id": post_id}))
        return self.post if post_id == self.post["id"] else None

    def time_range(self) -> dict:
        return {"min_ts": self.post["ts"], "max_ts": self.post["ts"]}


class RecordingMySQLRepository(MySQLRepository):
    def __init__(self) -> None:
        self.queries: list[tuple[str, tuple]] = []

    def _query_one(self, sql: str, params: tuple = ()) -> dict:
        self.queries.append((sql, params))
        return {"total": 2}


class WebRepositoryRoutesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.old_db_path = store.DB_PATH
        store.DB_PATH = Path(self.temp_dir.name) / "empty.sqlite"
        store.init_db()
        self.repository = FakeRepository()
        self.repository_patch = patch(
            "app.main.get_repository",
            return_value=self.repository,
        )
        self.repository_patch.start()

    def tearDown(self) -> None:
        self.repository_patch.stop()
        store.DB_PATH = self.old_db_path
        self.temp_dir.cleanup()

    def test_pages_render_when_local_sqlite_is_empty(self) -> None:
        responses = {
            "home": main.home(request_for("/"), page=1),
            "memes": main.meme_index(request_for("/memes")),
            "fan_memes": main.fan_meme_index(request_for("/fan-memes")),
            "memes_all": main.memes_all(request_for("/memes/all"), page=1),
            "fan_memes_all": main.fan_memes_all(
                request_for("/fan-memes/all"), page=1
            ),
            "meme_detail": main.meme_detail(
                request_for("/meme/chishi"), "chishi", page=1
            ),
            "interactions": main.interactions(
                request_for("/interactions"), page=1
            ),
            "mengqian_cp": main.interaction_mengqian_cp(
                request_for("/interactions/mengqian-cp"), page=1
            ),
            "photos": main.photos(request_for("/photos"), page=1),
            "search": main.search(
                request_for("/search", b"q=%E9%92%B1%E9%92%B1"),
                q="钱钱",
                page=1,
            ),
            "detail": main.post_detail(
                request_for("/post/5284063264377508"),
                "5284063264377508",
            ),
        }

        markers = {
            "home": "MySQL 生产的真实微博",
            "memes": "吃屎",
            "fan_memes": "胖爪爪",
            "memes_all": "MySQL 生产的真实微博",
            "fan_memes_all": "MySQL 生产的真实微博",
            "meme_detail": "MySQL 生产的真实微博",
            "interactions": "MySQL 生产的真实微博",
            "mengqian_cp": "MySQL 生产的真实微博",
            "photos": "转2 评3 赞10",
            "search": "MySQL 生产的真实微博",
            "detail": "MySQL 生产的真实微博",
        }
        for name, response in responses.items():
            with self.subTest(route=name):
                self.assertEqual(response.status_code, 200)
                body = response.body.decode("utf-8")
                self.assertIn(markers[name], body)

        feeds = [
            kwargs["feed"]
            for name, kwargs in self.repository.calls
            if name == "list_posts"
        ]
        self.assertEqual(
            feeds,
            [
                "home",
                "memes",
                "fan-memes",
                "home",
                "interactions",
                "mengqian-cp",
                "photos",
            ],
        )
        self.assertIn(
            (
                "search_posts",
                {
                    "query": "钱钱",
                    "page": 1,
                    "page_size": main.PAGE_SIZE,
                    "sort": "relevance",
                },
            ),
            self.repository.calls,
        )
        self.assertIn(
            ("get_post", {"post_id": "5284063264377508"}),
            self.repository.calls,
        )

    def test_template_time_range_uses_repository(self) -> None:
        self.assertEqual(
            main.post_time_range(),
            {"min_ts": 1_795_000_000, "max_ts": 1_795_000_000},
        )

    def test_bijie_detail_uses_independent_family_section(self) -> None:
        response = main.meme_detail(
            request_for("/meme/chongni"), "chongni", page=1
        )

        self.assertEqual(response.status_code, 200)
        body = response.body.decode("utf-8")
        self.assertIn("比格之家", body)
        self.assertIn('<a href="/">← 比格之家</a>', body)

    def test_video_route_loads_post_from_repository(self) -> None:
        class Upstream:
            status_code = 200
            headers = {
                "Content-Type": "video/mp4",
                "Content-Length": "5",
            }

            def iter_content(self, size: int):
                yield b"video"

            def close(self) -> None:
                pass

        with (
            patch(
                "app.main.resolve_video",
                return_value={"url": "https://f.video.weibocdn.com/a.mp4"},
            ),
            patch("app.main.requests.get", return_value=Upstream()),
        ):
            response = main.video(
                "5284063264377508",
                request_for("/video/5284063264377508"),
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            ("get_post", {"post_id": "5284063264377508"}),
            self.repository.calls,
        )

    def test_mysql_repository_count_queries_use_mysql_placeholders(self) -> None:
        repository = RecordingMySQLRepository()

        self.assertEqual(repository.count_list_posts(feed="memes"), 2)
        list_sql, list_params = repository.queries[-1]
        self.assertIn("%s", list_sql)
        self.assertNotIn("?", list_sql)
        self.assertEqual(list_params, ("memes",))

        self.assertEqual(repository.count_search("钱钱"), 2)
        search_sql, search_params = repository.queries[-1]
        self.assertIn("%s", search_sql)
        self.assertNotIn("?", search_sql)
        self.assertEqual(search_params, ("%钱钱%",))


class WebSQLiteCompatibilityTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.old_db_path = store.DB_PATH
        self.old_backend = os.environ.get("MINIAPP_DB_BACKEND")
        store.DB_PATH = Path(self.temp_dir.name) / "local.sqlite"
        os.environ["MINIAPP_DB_BACKEND"] = "sqlite"
        store.init_db()
        conn = store.connect()
        try:
            conn.execute(
                """
                INSERT INTO posts (
                    id, mid, uid, screen_name, created_at, ts, text, text_plain,
                    reposts_count, comments_count, attitudes_count, source,
                    is_longtext, is_video, is_live, has_pics, pics_json,
                    retweeted_user, raw_json, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "900",
                    "m900",
                    "42",
                    "比格钱钱",
                    "2026-12-21 10:00",
                    1_795_000_000,
                    "本地 SQLite 微博",
                    "本地 SQLite 微博",
                    0,
                    0,
                    1,
                    "微博网页版",
                    0,
                    0,
                    0,
                    0,
                    "[]",
                    "",
                    "{}",
                    "2026-12-21T10:00:00Z",
                ),
            )
            conn.execute(
                "INSERT INTO memes (slug, name, kind) VALUES (?, ?, ?)",
                ("chishi", "吃屎", "behavior"),
            )
            conn.execute(
                "INSERT INTO post_memes (post_id, meme_slug, matched_by) "
                "VALUES (?, ?, ?)",
                ("900", "chishi", "curated"),
            )
            conn.commit()
        finally:
            conn.close()

    def tearDown(self) -> None:
        store.DB_PATH = self.old_db_path
        if self.old_backend is None:
            os.environ.pop("MINIAPP_DB_BACKEND", None)
        else:
            os.environ["MINIAPP_DB_BACKEND"] = self.old_backend
        self.temp_dir.cleanup()

    def test_local_sqlite_routes_remain_compatible(self) -> None:
        home = main.home(request_for("/"), page=1)
        search = main.search(
            request_for("/search", b"q=%E6%9C%AC%E5%9C%B0"),
            q="本地",
            page=1,
        )
        detail = main.post_detail(request_for("/post/900"), "900")
        meme = main.meme_detail(request_for("/meme/chishi"), "chishi")

        for response in (home, search, detail, meme):
            self.assertEqual(response.status_code, 200)
            self.assertIn("本地 SQLite 微博", response.body.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
