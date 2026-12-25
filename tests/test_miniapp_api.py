from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

import mysql_import
import store
from app import miniapp_api
from app.miniapp_catalog import (
    PUBLIC_MEME_DESCRIPTIONS,
    flatten_category_tree,
    public_meme_name,
    validate_scope,
)
from app.miniapp_repository import MySQLRepository, SQLiteRepository, get_repository


class MiniAppApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.old_db_path = store.DB_PATH
        self.old_ledger_path = store.LEDGER_DB_PATH
        self.old_backend = os.environ.get("MINIAPP_DB_BACKEND")
        store.DB_PATH = Path(self.temp_dir.name) / "miniapp.db"
        store.LEDGER_DB_PATH = Path(self.temp_dir.name) / "ledger.db"
        os.environ["MINIAPP_DB_BACKEND"] = "sqlite"
        store.init_db()
        self._seed()

    def tearDown(self) -> None:
        store.DB_PATH = self.old_db_path
        store.LEDGER_DB_PATH = self.old_ledger_path
        if self.old_backend is None:
            os.environ.pop("MINIAPP_DB_BACKEND", None)
        else:
            os.environ["MINIAPP_DB_BACKEND"] = self.old_backend
        self.temp_dir.cleanup()

    def _seed(self) -> None:
        conn = store.connect()
        try:
            posts = [
                (
                    "101",
                    "5001",
                    "42",
                    "比格钱钱",
                    "2026-11-18 10:00",
                    1_794_967_200,
                    "胖爪爪今天在钱田村值班",
                    "胖爪爪今天在钱田村值班",
                    2,
                    3,
                    10,
                    "微博网页版",
                    0,
                    0,
                    0,
                    1,
                    json.dumps(
                        [
                            {
                                "thumb": "https://wx1.sinaimg.cn/thumb.jpg",
                                "url": "https://wx1.sinaimg.cn/large.jpg",
                            }
                        ],
                        ensure_ascii=False,
                    ),
                    "",
                    "{}",
                    "2026-11-18T10:00:00Z",
                ),
                (
                    "102",
                    "5002",
                    "42",
                    "比格钱钱",
                    "2026-11-17 09:00",
                    1_794_877_200,
                    "普通散步记录",
                    "普通散步记录",
                    0,
                    1,
                    50,
                    "微博网页版",
                    0,
                    0,
                    0,
                    0,
                    "[]",
                    "",
                    "{}",
                    "2026-11-17T09:00:00Z",
                ),
                (
                    "103",
                    "5003",
                    "42",
                    "比格钱钱",
                    "2026-11-16 08:00",
                    1_794_787_200,
                    "翻垃圾现场",
                    "翻垃圾现场",
                    8,
                    5,
                    15,
                    "微博网页版",
                    0,
                    0,
                    0,
                    0,
                    "[]",
                    "",
                    "{}",
                    "2026-11-16T08:00:00Z",
                ),
                (
                    "104",
                    "5004",
                    "42",
                    "比格钱钱",
                    "2026-11-15 07:00",
                    1_794_700_800,
                    "村长和老猪等萌钱官宣",
                    "村长和老猪等萌钱官宣",
                    0,
                    0,
                    2,
                    "微博网页版",
                    0,
                    0,
                    0,
                    0,
                    "[]",
                    "比格犬受害者联盟",
                    "{}",
                    "2026-11-15T07:00:00Z",
                ),
            ]
            conn.executemany(
                """
                INSERT INTO posts (
                    id, mid, uid, screen_name, created_at, ts, text, text_plain,
                    reposts_count, comments_count, attitudes_count, source,
                    is_longtext, is_video, is_live, has_pics, pics_json,
                    retweeted_user, raw_json, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                posts,
            )
            conn.execute(
                "INSERT INTO post_categories (post_id, category, matched_by) "
                "VALUES (?, ?, ?)",
                ("101", "fan_memes", "curated"),
            )
            conn.execute(
                "INSERT INTO post_categories (post_id, category, matched_by) "
                "VALUES (?, ?, ?)",
                ("103", "memes", "rule"),
            )
            conn.executemany(
                "INSERT INTO post_categories (post_id, category, matched_by) "
                "VALUES (?, ?, ?)",
                [
                    ("104", "qianqian_aliases", "alias"),
                    ("104", "interactions", "rule"),
                    ("104", "interaction_mengqian_cp", "curated"),
                ],
            )
            conn.executemany(
                "INSERT INTO post_aliases (post_id, alias_key, matched_by, matched_term) "
                "VALUES (?, ?, ?, ?)",
                [
                    ("104", "cunzhang", "rule", "村长"),
                    ("104", "lao-zhu", "rule", "老猪"),
                ],
            )
            conn.execute(
                "INSERT INTO memes (slug, name, kind, aliases_json, origin, "
                "explanation, behavior_tags_json, exclude_json, "
                "search_queries_json, boundary, representative_url) "
                "VALUES (?, ?, ?, '[]', ?, ?, '[]', '[]', '[]', ?, '')",
                (
                    "pangzhuazhua",
                    "胖爪爪",
                    "fan_fiction",
                    "i钱创作",
                    "粉丝创作的胖爪爪形象",
                    "只表示二创叙事",
                ),
            )
            conn.execute(
                "INSERT INTO memes (slug, name, kind, aliases_json, origin, "
                "explanation, behavior_tags_json, exclude_json, "
                "search_queries_json, boundary, representative_url, sort_order) "
                "VALUES (?, ?, ?, '[]', ?, ?, '[]', '[]', '[]', ?, '', 6)",
                (
                    "cunzhang",
                    "村长",
                    "fan_fiction",
                    "i钱创作",
                    "粉丝创作的钱田村故事",
                    "只表示二创叙事",
                ),
            )
            conn.execute(
                "INSERT INTO memes (slug, name, kind, aliases_json, origin, "
                "explanation, behavior_tags_json, exclude_json, "
                "search_queries_json, boundary, representative_url) "
                "VALUES (?, ?, ?, '[]', ?, ?, '[]', '[]', '[]', ?, '')",
                (
                    "chongni",
                    "比格之家",
                    "family_interaction",
                    "i钱创作",
                    "小杨一家的日常",
                    "小杨、儿子、女儿和钱钱的比格式互动",
                ),
            )
            conn.execute(
                "INSERT INTO memes (slug, name, kind, aliases_json, origin, "
                "explanation, behavior_tags_json, exclude_json, "
                "search_queries_json, boundary, representative_url, sort_order) "
                "VALUES (?, ?, ?, '[]', ?, ?, '[]', '[]', '[]', ?, '', 2)",
                (
                    "chishi",
                    "吃屎",
                    "behavior",
                    "N宗罪",
                    "钱钱食用粪便的行为条目",
                    "只收录直接证据",
                ),
            )
            conn.execute(
                "INSERT INTO post_memes (post_id, meme_slug, matched_by) "
                "VALUES (?, ?, ?)",
                ("101", "pangzhuazhua", "curated"),
            )
            conn.execute(
                "INSERT INTO post_memes (post_id, meme_slug, matched_by) "
                "VALUES (?, ?, ?)",
                ("102", "chongni", "curated"),
            )
            conn.execute(
                "INSERT INTO post_memes (post_id, meme_slug, matched_by) "
                "VALUES (?, ?, ?)",
                ("103", "chishi", "curated"),
            )
            conn.commit()
        finally:
            conn.close()

    def _insert_featured_candidates(self) -> None:
        video_raw = {
            "mix_media_info": {
                "items": [
                    {
                        "type": "video",
                        "data": {
                            "object_type": "video",
                            "object_id": "1034:featuredvideo",
                            "page_pic": "https://wx3.sinaimg.cn/featured-video.jpg",
                            "media_info": {
                                "h5_url": "https://h5.video.weibo.com/tv/show/1034:featuredvideo",
                                "stream_url": "https://f.video.weibocdn.com/featured.mp4?Expires=1",
                            },
                        },
                    }
                ]
            }
        }
        pictures = json.dumps(
            [
                {
                    "thumb": "https://wx1.sinaimg.cn/a-thumb.jpg",
                    "url": "https://wx1.sinaimg.cn/a.jpg",
                },
                {
                    "thumb": "https://wx2.sinaimg.cn/b-thumb.jpg",
                    "url": "https://wx2.sinaimg.cn/b.jpg",
                },
            ],
            ensure_ascii=False,
        )
        conn = store.connect()
        try:
            conn.executemany(
                """
                INSERT INTO posts (
                    id, mid, uid, screen_name, created_at, ts, text, text_plain,
                    reposts_count, comments_count, attitudes_count, source,
                    is_longtext, is_video, is_live, has_pics, pics_json,
                    retweeted_user, raw_json, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        "201",
                        "6001",
                        "42",
                        "比格钱钱",
                        "2026-11-20 10:00",
                        1_795_140_000,
                        "会说话的猪猪",
                        "会说话的猪猪",
                        30,
                        20,
                        1000,
                        "微博网页版",
                        0,
                        1,
                        0,
                        0,
                        "[]",
                        "",
                        json.dumps(video_raw, ensure_ascii=False),
                        "2026-11-20T10:00:00Z",
                    ),
                    (
                        "202",
                        "6002",
                        "42",
                        "比格钱钱",
                        "2026-11-19 10:00",
                        1_795_053_600,
                        "精选图片",
                        "精选图片",
                        10,
                        5,
                        500,
                        "微博网页版",
                        0,
                        0,
                        0,
                        1,
                        pictures,
                        "",
                        "{}",
                        "2026-11-19T10:00:00Z",
                    ),
                ],
            )
            conn.commit()
        finally:
            conn.close()

    def _write_category_layout(
        self,
        rows: list[dict],
        *,
        revision: int = 1,
    ) -> None:
        conn = store.connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS miniapp_category_layout (
                    node_id TEXT PRIMARY KEY,
                    parent_id TEXT NOT NULL DEFAULT '',
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL DEFAULT '',
                    updated_by TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS miniapp_category_layout_state (
                    id INTEGER PRIMARY KEY,
                    revision INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL DEFAULT '',
                    updated_by TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.execute("DELETE FROM miniapp_category_layout")
            conn.execute("DELETE FROM miniapp_category_layout_state")
            conn.execute(
                "INSERT INTO miniapp_category_layout_state "
                "(id, revision, updated_at, updated_by) "
                "VALUES (1, ?, '2026-12-25T00:00:00Z', 'test')",
                (revision,),
            )
            conn.executemany(
                "INSERT INTO miniapp_category_layout "
                "(node_id, parent_id, sort_order, updated_at, updated_by) "
                "VALUES (?, ?, ?, '2026-12-25T00:00:00Z', 'test')",
                [
                    (
                        str(row["node_id"]),
                        str(row.get("parent_id") or ""),
                        int(row["sort_order"]),
                    )
                    for row in rows
                ],
            )
            conn.commit()
        finally:
            conn.close()

    def _current_placements(self) -> dict[str, dict]:
        tree = get_repository().effective_category_tree()
        return {
            str(row["id"]): {
                "node_id": str(row["id"]),
                "parent_id": str(row["parent_id"] or ""),
                "sort_order": int(row["sort_order"]),
            }
            for row in flatten_category_tree(tree)
        }

    def test_bootstrap_exposes_categories_and_range(self) -> None:
        result = miniapp_api.bootstrap()["data"]

        self.assertEqual(result["api_version"], "v1")
        self.assertEqual(result["default_sort"], "hot")
        self.assertEqual(
            result["notice"],
            "内容来自公开微博，版权归@比格钱钱 所有；"
            "页面引用的评论、截图、图片、视频及转发素材，版权归相应原作者所有。"
            "如涉侵权，请通过原微博联系删除。",
        )

        self.assertEqual(result["time_range"]["min_text"], "2026-11-15 08:00")
        self.assertEqual(result["time_range"]["max_text"], "2026-11-18 10:00")
        self.assertEqual(result["time_range"]["min_date"], "2026-11-15")
        self.assertEqual(result["time_range"]["max_date"], "2026-11-18")
        counts = {item["key"]: item["count"] for item in result["feeds"]}
        self.assertEqual(counts["home"], 4)
        self.assertEqual(counts["fan-memes"], 1)
        self.assertEqual(counts["memes"], 1)
        self.assertEqual(counts["entity-aliases"], 1)
        feed_titles = {item["key"]: item["title"] for item in result["feeds"]}
        self.assertEqual(feed_titles["fan-memes"], "i钱创作")
        category_names = [item["name"] for item in result["categories"]]
        self.assertEqual(
            category_names,
            ["N宗罪", "i钱创作", "比格之家", "萌钱互动"],
        )
        self.assertEqual(
            [item["description"] for item in result["categories"]],
            [
                "钱钱犯下的坏事，包括但不限于吃屎、翻垃圾。",
                "大家给钱钱起的爱称、外号，还有围绕这些称呼整的活。",
                "小杨一家的比格式互动",
                "钱钱和比格犬受害者联盟的互动、关系线和 CP 讨论。",
            ],
        )
        category_counts = {
            item["id"]: item["count"] for item in result["categories"]
        }
        self.assertEqual(category_counts["memes"], 1)
        self.assertEqual(category_counts["fan-memes"], 2)
        self.assertEqual(category_counts["meme:chongni"], 1)
        self.assertEqual(category_counts["mengqian-interactions"], 1)

        fan_memes = next(
            item for item in result["categories"] if item["id"] == "fan-memes"
        )
        self.assertEqual(
            [item["name"] for item in fan_memes["children"]],
            [
                "胖爪爪",
                "钱田村故事",
                "村长",
                "杨钱钱",
                "老猪",
                "花猪",
                "公公",
            ],
        )
        self.assertEqual(
            [item["id"] for item in fan_memes["children"]],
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
        self.assertNotIn(
            "qiancun-huaming",
            [item["id"] for item in fan_memes["children"]],
        )
        alias_children = [
            item for item in fan_memes["children"] if item["kind"] == "alias"
        ]
        self.assertEqual(
            [item["name"] for item in alias_children],
            ["村长", "杨钱钱", "老猪", "花猪", "公公"],
        )
        self.assertEqual(
            [item["description"] for item in alias_children],
            [
                "大家叫钱钱“村长”，钱田村梗的头号称呼。",
                "小杨和钱钱的合体称呼，自带家属感。",
                "听着像嫌弃，其实是粉丝对钱钱的亲昵称呼。",
                "形容钱钱三色毛和乡土气质的爱称。",
                "粉丝在互动评论里给钱钱起的戏称。",
            ],
        )
        self.assertEqual(
            [item["order"] for item in alias_children],
            [30, 40, 50, 60, 70],
        )
        alias_counts = {
            item["alias_key"]: item["count"] for item in alias_children
        }
        self.assertEqual(alias_counts["cunzhang"], 1)
        self.assertEqual(alias_counts["lao-zhu"], 1)
        self.assertEqual(alias_counts["yang-qianqian"], 0)
        self.assertNotIn("pang-xifu", alias_counts)
        self.assertNotIn("qian-fei", alias_counts)
        self.assertEqual(public_meme_name("cunzhang", "村长"), "钱田村故事")
        self.assertEqual(public_meme_name("pangzhuazhua", "胖爪爪"), "胖爪爪")
        bijie = next(
            item for item in result["categories"] if item["id"] == "meme:chongni"
        )
        self.assertEqual(bijie["name"], "比格之家")
        self.assertEqual(bijie["slug"], "chongni")
        self.assertEqual(bijie["children"], [])
        behavior = next(
            item for item in result["categories"] if item["id"] == "memes"
        )
        self.assertEqual(
            behavior["children"][0]["description"],
            "偷吃屎，连有屎的纸尿裤和鸡屎都不放过。",
        )
        self.assertNotEqual(
            behavior["children"][0]["description"],
            "钱钱食用粪便的行为条目",
        )

    def test_categories_endpoint_returns_the_same_four_groups(self) -> None:
        result = miniapp_api.categories()["data"]

        self.assertEqual(
            [item["id"] for item in result["categories"]],
            ["memes", "fan-memes", "meme:chongni", "mengqian-interactions"],
        )
        self.assertEqual(validate_scope("qiancun-huaming"), "qiancun-huaming")
        self.assertTrue(all(item["description"] for item in result["categories"]))

    def test_category_layout_reorders_moves_and_recomputes_group_scope(self) -> None:
        placements = self._current_placements()
        root_ids = [
            "fan-memes",
            "meme:pangzhuazhua",
            "memes",
            "meme:chongni",
            "mengqian-interactions",
        ]
        for position, node_id in enumerate(root_ids, start=1):
            placements[node_id]["parent_id"] = ""
            placements[node_id]["sort_order"] = position * 10
        fan_children = [
            "meme:cunzhang",
            "alias:cunzhang",
            "alias:yang-qianqian",
            "alias:lao-zhu",
            "alias:hua-zhu",
            "alias:gonggong",
        ]
        for position, node_id in enumerate(fan_children, start=1):
            placements[node_id]["parent_id"] = "fan-memes"
            placements[node_id]["sort_order"] = position * 10
        self._write_category_layout(list(placements.values()), revision=7)

        categories = miniapp_api.categories()["data"]["categories"]
        self.assertEqual(
            [item["id"] for item in categories],
            root_ids,
        )
        self.assertEqual(categories[0]["node_type"], "group")
        self.assertEqual(categories[1]["node_type"], "content")
        self.assertEqual(categories[-1]["node_type"], "content")
        fan = categories[0]
        self.assertEqual(
            [item["id"] for item in fan["children"]],
            fan_children,
        )
        self.assertEqual(fan["count"], 1)
        self.assertEqual(categories[1]["count"], 1)

        fan_posts = miniapp_api.list_posts(
            feed="home",
            meme="",
            category="fan-memes",
            page=1,
            page_size=20,
            sort="latest",
        )["data"]
        self.assertEqual([item["id"] for item in fan_posts["items"]], ["104"])
        fan_search = miniapp_api.search_posts(
            q="胖爪爪",
            category="fan-memes",
            page=1,
            page_size=20,
            sort="relevance",
        )["data"]
        self.assertEqual(fan_search["total"], 0)
        moved_posts = miniapp_api.list_posts(
            feed="home",
            meme="",
            category="meme:pangzhuazhua",
            page=1,
            page_size=20,
            sort="latest",
        )["data"]
        self.assertEqual([item["id"] for item in moved_posts["items"]], ["101"])

    def test_empty_group_remains_a_group_with_no_scope(self) -> None:
        placements = self._current_placements()
        fan_child_ids = [
            node_id
            for node_id, row in placements.items()
            if row["parent_id"] == "fan-memes"
        ]
        root_ids = [
            "memes",
            "fan-memes",
            "meme:chongni",
            "mengqian-interactions",
            *fan_child_ids,
        ]
        for position, node_id in enumerate(root_ids, start=1):
            placements[node_id]["parent_id"] = ""
            placements[node_id]["sort_order"] = position * 10
        self._write_category_layout(list(placements.values()), revision=2)

        categories = miniapp_api.categories()["data"]["categories"]
        fan = next(item for item in categories if item["id"] == "fan-memes")
        self.assertEqual(fan["node_type"], "group")
        self.assertEqual(fan["children"], [])
        self.assertEqual(fan["count"], 0)
        fan_posts = miniapp_api.list_posts(
            feed="home",
            meme="",
            category="fan-memes",
            page=1,
            page_size=20,
            sort="hot",
        )["data"]
        self.assertEqual(fan_posts["total"], 0)

    def test_group_scope_combines_child_types_and_deduplicates_results(self) -> None:
        conn = store.connect()
        try:
            conn.executemany(
                "INSERT INTO post_memes (post_id, meme_slug, matched_by) "
                "VALUES (?, ?, ?)",
                [
                    ("101", "cunzhang", "curated"),
                    ("104", "chongni", "curated"),
                ],
            )
            conn.commit()
        finally:
            conn.close()

        placements = self._current_placements()
        for position, node_id in enumerate(
            ("meme:chongni", "mengqian-interactions"),
            start=1,
        ):
            placements[node_id]["parent_id"] = "fan-memes"
            placements[node_id]["sort_order"] = 100 + position * 10
        self._write_category_layout(list(placements.values()), revision=3)

        repo = get_repository()
        where, params = repo._scope_where("fan-memes")
        self.assertEqual(where.count("FROM post_memes"), 1)
        self.assertEqual(where.count("FROM post_aliases"), 1)
        self.assertEqual(where.count("FROM post_categories"), 1)
        self.assertEqual(len(params), 9)

        categories = miniapp_api.categories()["data"]["categories"]
        fan = next(item for item in categories if item["id"] == "fan-memes")
        self.assertEqual(fan["count"], 3)

        listed = miniapp_api.list_posts(
            feed="home",
            meme="",
            category="fan-memes",
            page=1,
            page_size=20,
            sort="latest",
        )["data"]
        self.assertEqual(listed["total"], 3)
        self.assertEqual(
            [item["id"] for item in listed["items"]],
            ["101", "102", "104"],
        )

        searched = miniapp_api.search_posts(
            q="官宣",
            category="fan-memes",
            page=1,
            page_size=20,
            sort="relevance",
        )["data"]
        self.assertEqual(searched["total"], 1)
        self.assertEqual([item["id"] for item in searched["items"]], ["104"])

    def test_invalid_category_layout_falls_back_to_code_baseline(self) -> None:
        self._write_category_layout(
            [
                {
                    "node_id": "alias:lao-zhu",
                    "parent_id": "mengqian-interactions",
                    "sort_order": 10,
                }
            ],
            revision=4,
        )

        categories = miniapp_api.categories()["data"]["categories"]
        self.assertEqual(
            [item["id"] for item in categories],
            ["memes", "fan-memes", "meme:chongni", "mengqian-interactions"],
        )
        fan = next(item for item in categories if item["id"] == "fan-memes")
        self.assertEqual(
            [item["name"] for item in fan["children"]],
            [
                "胖爪爪",
                "钱田村故事",
                "村长",
                "杨钱钱",
                "老猪",
                "花猪",
                "公公",
            ],
        )

    def test_bijie_family_description_matches_real_family_interaction(self) -> None:
        description = PUBLIC_MEME_DESCRIPTIONS["chongni"]

        self.assertEqual(description, "小杨一家的比格式互动")
        self.assertNotIn("粉丝想象", description)

    def test_public_descriptions_do_not_expose_audit_boundaries(self) -> None:
        def walk(items):
            for item in items:
                yield str(item.get("description") or "")
                yield from walk(item.get("children") or [])

        descriptions = [
            description
            for description in walk(
                miniapp_api.categories()["data"]["categories"]
            )
            if description
        ]
        descriptions.extend(PUBLIC_MEME_DESCRIPTIONS.values())

        for text in descriptions:
            for phrase in ("不是", "不包括", "不算", "分开", "虚构", "粉丝想象"):
                self.assertNotIn(phrase, text)

    def test_list_posts_defaults_to_hot_and_returns_safe_summary(self) -> None:
        result = miniapp_api.list_posts(
            feed="home", meme="", page=1, page_size=20, sort="hot"
        )["data"]

        self.assertEqual(result["total"], 4)
        self.assertEqual(
            [item["id"] for item in result["items"]],
            ["103", "102", "101", "104"],
        )
        self.assertNotIn("raw_json", result["items"][0])
        self.assertEqual(result["items"][2]["original_url"], "https://weibo.com/42/5001")
        self.assertEqual(result["items"][2]["pics"][0]["thumb"], "https://wx1.sinaimg.cn/thumb.jpg")
        badges = {item["id"]: item["badges"] for item in result["items"]}
        self.assertEqual(
            badges["104"],
            [{"key": "mengqian_cp", "label": "萌钱CP"}],
        )

    def test_featured_uses_manual_order_and_does_not_fill_remaining_slots(self) -> None:
        self._insert_featured_candidates()
        conn = store.connect()
        try:
            conn.executemany(
                "INSERT INTO featured_posts "
                "(post_id, media_index, sort_order, enabled, updated_at, updated_by) "
                "VALUES (?, ?, ?, 1, '2026-12-25T00:00:00Z', 'test')",
                [("202", 1, 10), ("201", 0, 20)],
            )
            conn.commit()
        finally:
            conn.close()

        result = miniapp_api.featured()["data"]

        self.assertEqual(result["source"], "manual")
        self.assertEqual([item["id"] for item in result["items"]], ["202", "201"])
        self.assertEqual(result["items"][0]["media_index"], 1)
        self.assertEqual(
            result["items"][0]["featured_media"]["url"],
            "https://wx2.sinaimg.cn/b.jpg",
        )
        self.assertEqual(result["items"][1]["featured_media"]["type"], "video")
        self.assertEqual(
            result["items"][1]["featured_media"]["poster"],
            "https://wx3.sinaimg.cn/featured-video.jpg",
        )
        self.assertNotIn(
            "stream_url",
            json.dumps(result, ensure_ascii=False),
        )

    def test_featured_falls_back_to_hot_media_and_skips_missing_media(self) -> None:
        self._insert_featured_candidates()

        fallback = miniapp_api.featured()["data"]

        self.assertEqual(fallback["source"], "hot")
        self.assertEqual([item["id"] for item in fallback["items"]], ["201", "202", "101"])
        self.assertEqual(
            [item["featured_media"]["type"] for item in fallback["items"]],
            ["video", "image", "image"],
        )

        conn = store.connect()
        try:
            conn.execute(
                "INSERT INTO featured_posts "
                "(post_id, media_index, sort_order, enabled, updated_at, updated_by) "
                "VALUES ('202', 9, 10, 1, '2026-12-25T00:00:00Z', 'test')"
            )
            conn.commit()
        finally:
            conn.close()

        manual = miniapp_api.featured()["data"]
        self.assertEqual(manual["source"], "manual")
        self.assertEqual(manual["items"], [])

    def test_category_and_meme_filters_are_independent(self) -> None:
        category = miniapp_api.list_posts(
            feed="fan-memes", meme="", page=1, page_size=20, sort="latest"
        )["data"]
        meme = miniapp_api.list_posts(
            feed="home", meme="pangzhuazhua", page=1, page_size=20, sort="latest"
        )["data"]

        self.assertEqual([item["id"] for item in category["items"]], ["101"])
        self.assertEqual([item["id"] for item in meme["items"]], ["101"])

        aliases = miniapp_api.list_posts(
            feed="entity-aliases", meme="", page=1, page_size=20, sort="latest"
        )["data"]
        self.assertEqual(aliases["total"], 1)
        self.assertEqual([item["id"] for item in aliases["items"]], ["104"])

    def test_new_category_scope_filters_lists_without_leaking_siblings(self) -> None:
        nzongzui = miniapp_api.list_posts(
            feed="home",
            meme="",
            category="memes",
            page=1,
            page_size=20,
            sort="latest",
        )["data"]
        fan_memes = miniapp_api.list_posts(
            feed="home",
            meme="",
            category="fan-memes",
            page=1,
            page_size=20,
            sort="latest",
        )["data"]
        bijie = miniapp_api.list_posts(
            feed="home",
            meme="",
            category="meme:chongni",
            page=1,
            page_size=20,
            sort="latest",
        )["data"]
        alias = miniapp_api.list_posts(
            feed="home",
            meme="",
            category="alias:cunzhang",
            page=1,
            page_size=20,
            sort="latest",
        )["data"]
        interaction = miniapp_api.list_posts(
            feed="home",
            meme="",
            category="mengqian-interactions",
            page=1,
            page_size=20,
            sort="latest",
        )["data"]

        self.assertEqual([item["id"] for item in nzongzui["items"]], ["103"])
        self.assertEqual([item["id"] for item in fan_memes["items"]], ["101", "104"])
        self.assertEqual([item["id"] for item in bijie["items"]], ["102"])
        self.assertEqual([item["id"] for item in alias["items"]], ["104"])
        self.assertEqual([item["id"] for item in interaction["items"]], ["104"])
        self.assertEqual(interaction["items"][0]["badges"][0]["key"], "mengqian_cp")

    def test_hidden_alias_candidates_are_not_public_scopes_or_root_rows(self) -> None:
        conn = store.connect()
        try:
            conn.execute(
                "INSERT INTO post_aliases "
                "(post_id, alias_key, matched_by, matched_term) "
                "VALUES (?, ?, ?, ?)",
                ("102", "pang-xifu", "rule", "胖媳妇"),
            )
            conn.commit()
        finally:
            conn.close()

        qiancun = miniapp_api.list_posts(
            feed="home",
            meme="",
            category="qiancun-huaming",
            page=1,
            page_size=20,
            sort="latest",
        )["data"]
        self.assertEqual([item["id"] for item in qiancun["items"]], ["104"])

        for category in ("alias:pang-xifu", "alias:qian-fei"):
            with self.subTest(category=category):
                with self.assertRaises(HTTPException) as list_error:
                    miniapp_api.list_posts(
                        feed="home",
                        meme="",
                        category=category,
                        page=1,
                        page_size=20,
                        sort="hot",
                    )
                self.assertEqual(list_error.exception.status_code, 400)
                with self.assertRaises(HTTPException) as search_error:
                    miniapp_api.search_posts(
                        q="钱钱",
                        category=category,
                        page=1,
                        page_size=20,
                        sort="relevance",
                    )
                self.assertEqual(search_error.exception.status_code, 400)

    def test_search_supports_relevance_and_escaped_literal(self) -> None:
        result = miniapp_api.search_posts(
            q="胖爪爪", page=1, page_size=20, sort="relevance"
        )["data"]
        empty = miniapp_api.search_posts(
            q="100%_不存在", page=1, page_size=20, sort="relevance"
        )["data"]

        self.assertEqual([item["id"] for item in result["items"]], ["101"])
        self.assertEqual(empty["total"], 0)

    def test_search_treats_single_village_as_qiancun_in_global_and_scoped_search(
        self,
    ) -> None:
        conn = store.connect()
        try:
            conn.executemany(
                "INSERT INTO posts (id, text_plain, ts) VALUES (?, ?, ?)",
                [
                    ("108", "钱村今天开会", 1_795_000_000),
                    ("109", "村长今天开会", 1_795_000_100),
                ],
            )
            conn.execute(
                "INSERT INTO post_categories (post_id, category, matched_by) "
                "VALUES (?, ?, ?)",
                ("108", "interactions", "rule"),
            )
            conn.commit()
        finally:
            conn.close()

        for category in ("", "mengqian-interactions"):
            with self.subTest(category=category):
                short = miniapp_api.search_posts(
                    q="村",
                    category=category,
                    page=1,
                    page_size=20,
                    sort="relevance",
                )["data"]
                full = miniapp_api.search_posts(
                    q="钱村",
                    category=category,
                    page=1,
                    page_size=20,
                    sort="relevance",
                )["data"]
                self.assertEqual([item["id"] for item in short["items"]], ["108"])
                self.assertEqual(short["items"], full["items"])
                self.assertEqual(short["terms"], ["钱村"])

        village_head = miniapp_api.search_posts(
            q="村长", page=1, page_size=20, sort="relevance"
        )["data"]
        self.assertEqual(
            {item["id"] for item in village_head["items"]},
            {"104", "109"},
        )
        self.assertEqual(village_head["terms"], ["村长"])

    def test_search_is_global_or_limited_to_the_requested_scope(self) -> None:
        unclassified = miniapp_api.search_posts(
            q="普通", category="", page=1, page_size=20, sort="relevance"
        )["data"]
        in_alias = miniapp_api.search_posts(
            q="官宣",
            category="alias:lao-zhu",
            page=1,
            page_size=20,
            sort="relevance",
        )["data"]
        outside_scope = miniapp_api.search_posts(
            q="胖爪爪",
            category="mengqian-interactions",
            page=1,
            page_size=20,
            sort="relevance",
        )["data"]

        self.assertEqual([item["id"] for item in unclassified["items"]], ["102"])
        self.assertEqual([item["id"] for item in in_alias["items"]], ["104"])
        self.assertEqual(outside_scope["total"], 0)
        self.assertEqual(
            [item["value"] for item in in_alias["sorts"]],
            ["relevance", "hot", "latest", "earliest"],
        )

    def test_detail_contains_labels_source_shape_and_no_raw_json(self) -> None:
        item = miniapp_api.get_post_detail("101")["data"]

        self.assertEqual(item["categories"], ["fan_memes"])
        self.assertEqual(item["memes"][0]["slug"], "pangzhuazhua")
        self.assertIsNone(item["video"])
        self.assertEqual(item["media"][0]["type"], "image")
        self.assertEqual(item["text"], "胖爪爪今天在钱田村值班")
        self.assertFalse(item["is_long_text"])
        self.assertNotIn("raw_json", item)
        serialised = json.dumps(item, ensure_ascii=False).encode("utf-8")
        self.assertLess(len(serialised), 1000 * 1024)

    def test_ordered_media_preserves_mix_order_and_hides_raw_payload(self) -> None:
        long_text = "钱钱" + "在钱田村认真巡逻。" * 30
        raw = {
            "mix_media_info": {
                "items": [
                    {
                        "type": "pic",
                        "data": {
                            "pic_id": "p1",
                            "bmiddle": {"url": "//wx2.sinaimg.cn/a-thumb.jpg"},
                            "large": {"url": "http://wx2.sinaimg.cn/a.jpg"},
                        },
                    },
                    {
                        "type": "video",
                        "data": {
                            "object_type": "video",
                            "object_id": "1034:video1",
                            "page_pic": "https://wx3.sinaimg.cn/v1.jpg",
                            "media_info": {
                                "h5_url": "https://h5.video.weibo.com/tv/show/1034:video1",
                                "stream_url": "https://f.video.weibocdn.com/v1.mp4?Expires=1",
                            },
                        },
                    },
                    {
                        "type": "pic",
                        "data": {
                            "pic_id": "p2",
                            "bmiddle": {"url": "https://wx2.sinaimg.cn/b-thumb.jpg"},
                            "large": {"url": "https://wx2.sinaimg.cn/b.jpg"},
                        },
                    },
                    {
                        "type": "video",
                        "data": {
                            "object_type": "video",
                            "object_id": "1034:video2",
                            "page_pic": "https://wx3.sinaimg.cn/v2.jpg",
                            "media_info": {
                                "h5_url": "https://h5.video.weibo.com/tv/show/1034:video2",
                                "stream_url": "https://f.video.weibocdn.com/v2.mp4?Expires=1",
                            },
                        },
                    },
                ]
            }
        }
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
                    "105",
                    "5005",
                    "42",
                    "比格钱钱",
                    "2026-11-19 10:00",
                    1_795_053_600,
                    long_text,
                    long_text,
                    1,
                    2,
                    3,
                    "微博网页版",
                    0,
                    1,
                    0,
                    1,
                    json.dumps(
                        [
                            {
                                "thumb": "https://wx1.sinaimg.cn/a-thumb.jpg",
                                "url": "https://wx1.sinaimg.cn/a.jpg",
                            },
                            {
                                "thumb": "https://wx1.sinaimg.cn/b-thumb.jpg",
                                "url": "https://wx1.sinaimg.cn/b.jpg",
                            },
                        ],
                        ensure_ascii=False,
                    ),
                    "",
                    json.dumps(raw, ensure_ascii=False),
                    "2026-11-19T10:00:00Z",
                ),
            )
            conn.commit()
        finally:
            conn.close()

        item = next(
            row
            for row in miniapp_api.list_posts(
                feed="home",
                meme="",
                category="",
                page=1,
                page_size=20,
                sort="latest",
            )["data"]["items"]
            if row["id"] == "105"
        )

        self.assertEqual(
            [media["type"] for media in item["media"]],
            ["image", "video", "image", "video"],
        )
        self.assertEqual(
            [media.get("video_index") for media in item["media"] if media["type"] == "video"],
            [0, 1],
        )
        self.assertEqual(item["media"][0]["thumb"], "https://wx2.sinaimg.cn/a-thumb.jpg")
        self.assertEqual(item["media"][1]["poster"], "https://wx3.sinaimg.cn/v1.jpg")
        self.assertEqual(len(item["text"]), 140)
        self.assertEqual(len(item["text_preview"]), 140)
        self.assertTrue(item["truncated"])
        self.assertTrue(item["is_long_text"])
        self.assertNotIn("raw_json", item)
        self.assertNotIn("stream_url", json.dumps(item, ensure_ascii=False))

        detail = miniapp_api.get_post_detail("105")["data"]
        self.assertEqual(detail["text"], long_text)
        self.assertEqual(detail["text_preview"], long_text[:140])
        self.assertFalse(detail["truncated"])
        self.assertTrue(detail["is_long_text"])
        self.assertEqual(
            [media["type"] for media in detail["media"]],
            ["image", "video", "image", "video"],
        )

    def test_retweeted_source_media_is_ordered_after_self_media(self) -> None:
        raw = {
            "retweeted_status": {
                "mix_media_info": {
                    "items": [
                        {
                            "type": "video",
                            "data": {
                                "object_type": "video",
                                "object_id": "1034:sourcevideo",
                                "page_pic": "https://wx3.sinaimg.cn/source-video.jpg",
                                "media_info": {
                                    "h5_url": "https://h5.video.weibo.com/tv/show/1034:sourcevideo",
                                    "stream_url": "https://f.video.weibocdn.com/source.mp4?Expires=1",
                                },
                            },
                        },
                        {
                            "type": "pic",
                            "data": {
                                "bmiddle": {"url": "https://wx2.sinaimg.cn/source-thumb.jpg"},
                                "large": {"url": "https://wx2.sinaimg.cn/source.jpg"},
                            },
                        },
                    ]
                }
            }
        }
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
                    "106",
                    "5006",
                    "42",
                    "比格钱钱",
                    "2026-11-20 10:00",
                    1_795_140_000,
                    "转发原微博",
                    "转发原微博",
                    0,
                    0,
                    1,
                    "微博网页版",
                    0,
                    0,
                    0,
                    0,
                    "[]",
                    "比格犬受害者联盟",
                    json.dumps(raw, ensure_ascii=False),
                    "2026-11-20T10:00:00Z",
                ),
            )
            conn.commit()
        finally:
            conn.close()

        media = miniapp_api.get_post_detail("106")["data"]["media"]
        self.assertEqual([item["type"] for item in media], ["video", "image"])
        self.assertEqual([item["origin"] for item in media], ["source", "source"])
        self.assertEqual([item["source"] for item in media], [1, 1])
        self.assertEqual(media[0]["video_index"], 0)

    def test_ordered_media_keeps_one_copy_of_a_forwarded_video(self) -> None:
        page_info = {
            "type": "11",
            "media_info": {
                "media_id": "4731681987559471",
                "h5_url": "https://h5.video.weibo.com/tv/show/1034:4731681987559471",
                "stream_url": "https://f.video.weibocdn.com/forward.mp4?Expires=1",
            },
        }
        raw = {
            "page_info": page_info,
            "retweeted_status": {"page_info": page_info},
        }

        media = miniapp_api._ordered_media(
            {
                "id": "5355727770092328",
                "raw_json": json.dumps(raw, ensure_ascii=False),
                "pics_json": "[]",
            }
        )

        self.assertEqual(len(media), 1)
        self.assertEqual(media[0]["type"], "video")
        self.assertEqual(media[0]["origin"], "source")
        self.assertEqual(media[0]["source"], 1)
        self.assertEqual(media[0]["video_index"], 0)
        self.assertEqual(media[0]["key"], "source-video-0")
        self.assertNotIn("_identity", media[0])

    def test_ordered_media_keeps_distinct_self_and_source_videos(self) -> None:
        def page_info(media_id: str, filename: str) -> dict:
            return {
                "type": "11",
                "media_info": {
                    "media_id": media_id,
                    "h5_url": f"https://h5.video.weibo.com/tv/show/1034:{media_id}",
                    "stream_url": f"https://f.video.weibocdn.com/{filename}.mp4?Expires=1",
                },
            }

        raw = {
            "page_info": page_info("1111111111111111", "self"),
            "retweeted_status": {
                "page_info": page_info("2222222222222222", "source")
            },
        }

        media = miniapp_api._ordered_media(
            {
                "id": "106",
                "raw_json": json.dumps(raw, ensure_ascii=False),
                "pics_json": "[]",
            }
        )

        self.assertEqual(
            [(item["origin"], item["source"], item["video_index"]) for item in media],
            [("self", 0, 0), ("source", 1, 0)],
        )
        self.assertEqual(
            [item["key"] for item in media],
            ["self-video-0", "source-video-0"],
        )

    def test_ordered_media_deduplicates_a_forwarded_image_by_cdn_file(self) -> None:
        def pic_item(prefix: str) -> dict:
            return {
                "type": "pic",
                "data": {
                    "bmiddle": {
                        "url": f"https://wx1.sinaimg.cn/{prefix}/same-image.jpg"
                    },
                    "large": {
                        "url": f"https://wx1.sinaimg.cn/{prefix}/same-image.jpg"
                    },
                },
            }

        raw = {
            "mix_media_info": {"items": [pic_item("orj960")]},
            "retweeted_status": {
                "mix_media_info": {"items": [pic_item("large")]}
            },
        }

        media = miniapp_api._ordered_media(
            {
                "id": "107",
                "raw_json": json.dumps(raw, ensure_ascii=False),
                "pics_json": "[]",
            }
        )

        self.assertEqual(len(media), 1)
        self.assertEqual(media[0]["type"], "image")
        self.assertEqual(media[0]["origin"], "source")
        self.assertEqual(media[0]["source"], 1)
        self.assertEqual(media[0]["key"], "source-image-0")

    def test_video_endpoint_selects_the_requested_mix_video(self) -> None:
        raw = {
            "mix_media_info": {
                "items": [
                    {
                        "type": "video",
                        "data": {
                            "object_type": "video",
                            "object_id": "1034:first",
                            "media_info": {"stream_url": "https://f.video.weibocdn.com/first.mp4?Expires=1"},
                        },
                    },
                    {
                        "type": "video",
                        "data": {
                            "object_type": "video",
                            "object_id": "1034:second",
                            "media_info": {"stream_url": "https://f.video.weibocdn.com/second.mp4?Expires=1"},
                        },
                    },
                ]
            }
        }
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
                    "107",
                    "5007",
                    "42",
                    "比格钱钱",
                    "2026-11-21 10:00",
                    1_795_226_400,
                    "双视频",
                    "双视频",
                    0,
                    0,
                    1,
                    "微博网页版",
                    0,
                    1,
                    0,
                    0,
                    "[]",
                    "",
                    json.dumps(raw, ensure_ascii=False),
                    "2026-11-21T10:00:00Z",
                ),
            )
            conn.commit()
        finally:
            conn.close()

        with patch("app.main.resolve_video") as resolve:
            resolve.return_value = {
                "url": "https://f.video.weibocdn.com/second.mp4?Expires=2000000000",
                "poster": "//wx1.sinaimg.cn/second.jpg",
                "expires_at": 2_000_000_000,
            }
            result = miniapp_api.get_post_video(
                "107", source=0, video_index=1
            )["data"]

        self.assertEqual(
            result["url"],
            "https://f.video.weibocdn.com/second.mp4?Expires=2000000000",
        )
        self.assertEqual(resolve.call_args.kwargs["video_index"], 1)
        self.assertEqual(resolve.call_args.kwargs["prefer_720p"], True)
        self.assertEqual(result["poster"], "https://wx1.sinaimg.cn/second.jpg")

        with self.assertRaises(HTTPException) as context:
            miniapp_api.get_post_video("107", source=0, video_index=2)
        self.assertEqual(context.exception.status_code, 404)

    def test_unknown_feed_and_empty_search_are_rejected(self) -> None:
        with self.assertRaises(HTTPException):
            miniapp_api.list_posts(
                feed="not-a-feed", meme="", page=1, page_size=20, sort="hot"
            )
        with self.assertRaises(HTTPException):
            miniapp_api.search_posts(
                q="   ", page=1, page_size=20, sort="relevance"
            )
        with self.assertRaises(HTTPException):
            miniapp_api.list_posts(
                feed="home",
                meme="",
                category="not-a-category",
                page=1,
                page_size=20,
                sort="hot",
            )

    def test_page_size_is_capped_for_response_budget(self) -> None:
        result = miniapp_api.list_posts(
            feed="home", meme="", page=1, page_size=20, sort="latest"
        )["data"]

        self.assertEqual(result["page_size"], 20)
        self.assertLessEqual(len(result["items"]), 20)

    def test_mysql_importer_dry_run_reads_the_sqlite_snapshot(self) -> None:
        result = mysql_import.import_sqlite(
            store.DB_PATH,
            apply=False,
            batch_size=250,
            snapshot_label="test",
        )

        self.assertEqual(result["mode"], "dry-run")
        self.assertEqual(result["counts"]["posts"], 4)
        self.assertEqual(result["counts"]["post_categories"], 5)
        self.assertEqual(result["counts"]["post_aliases"], 2)

    def test_mysql_repository_uses_mysql_placeholders_without_connecting(self) -> None:
        sqlite_repo = get_repository()
        self.assertIsInstance(sqlite_repo, SQLiteRepository)

        os.environ["MINIAPP_DB_BACKEND"] = "mysql"
        mysql_repo = get_repository()
        sql, _ = mysql_repo._relevance_order(["胖爪爪"])

        self.assertIsInstance(mysql_repo, MySQLRepository)
        self.assertEqual(mysql_repo.backend_name, "mysql")
        self.assertIn("%s", sql)
        self.assertNotIn("?", sql)


if __name__ == "__main__":
    unittest.main()
