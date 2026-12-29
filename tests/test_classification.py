from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import classify
import filters
import memes
import store


class ClassificationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.old_db_path = store.DB_PATH
        self.old_ledger_path = store.LEDGER_DB_PATH
        store.DB_PATH = Path(self.temp_dir.name) / "test.db"
        store.LEDGER_DB_PATH = Path(self.temp_dir.name) / "ledger.db"
        store.init_db()

    def tearDown(self) -> None:
        store.DB_PATH = self.old_db_path
        store.LEDGER_DB_PATH = self.old_ledger_path
        self.temp_dir.cleanup()

    @staticmethod
    def _post(post_id: str, text: str, retweeted_user: str = "") -> dict:
        return {
            "id": post_id,
            "text_plain": text,
            "retweeted_user": retweeted_user,
            "has_pics": 0,
            "is_video": 0,
            "is_live": 0,
            "reposts_count": 0,
            "comments_count": 0,
        }

    def test_entity_alias_is_indexed_without_becoming_a_meme(self) -> None:
        categories = classify.classify_post(
            self._post("1", "村长今天又去巡视村田了")
        )

        self.assertIn("qianqian_aliases", categories)
        self.assertNotIn("memes", categories)

        categories = classify.classify_post(
            self._post("2", "细看就会发现这是一头三色大花猪")
        )
        self.assertIn("qianqian_aliases", categories)

        categories = classify.classify_post(
            self._post("3", "公公请上车")
        )
        self.assertIn("qianqian_aliases", categories)

        categories = classify.classify_post(
            self._post("4", "杨钱钱今天穿了新衣服")
        )
        self.assertIn("qianqian_aliases", categories)

        categories = classify.classify_post(self._post("1", "今天天气不错"))
        self.assertNotIn("qianqian_aliases", categories)

    def test_run_daily_reclassifies_all_when_rule_fingerprint_changes(
        self,
    ) -> None:
        rules_root = Path(self.temp_dir.name) / "rules"
        rules_root.mkdir()
        for relative in classify.CLASSIFICATION_RULE_FILES:
            (rules_root / relative).write_text("v1", encoding="utf-8")

        with patch.object(
            classify,
            "run",
            return_value={"processed": 3},
        ) as run:
            first = classify.run_daily(root=rules_root)
            second = classify.run_daily(root=rules_root)

        self.assertTrue(first["full_reclassification"])
        self.assertTrue(run.call_args_list[0].kwargs["all_posts"])
        self.assertFalse(second["full_reclassification"])
        self.assertFalse(run.call_args_list[1].kwargs["all_posts"])

        (rules_root / "interaction_rules.py").write_text(
            "v2",
            encoding="utf-8",
        )
        with patch.object(
            classify,
            "run",
            return_value={"processed": 3},
        ) as changed_run:
            changed = classify.run_daily(root=rules_root)

        self.assertTrue(changed["full_reclassification"])
        self.assertTrue(changed_run.call_args.kwargs["all_posts"])

    def test_candidate_aliases_remain_auditable_but_are_not_publicly_classified(
        self,
    ) -> None:
        for post_id, text, expected_key in (
            ("5", "胖媳妇想喝奶茶了", "pang-xifu"),
            ("6", "钱妃娘娘吉祥", "qian-fei"),
            ("7", "浅钱哥来了", "qian-qian"),
            ("8", "浅浅哥上岸了", "qian-qian"),
        ):
            with self.subTest(text=text):
                self.assertNotIn(
                    "qianqian_aliases",
                    classify.classify_post(self._post(post_id, text)),
                )
                matches = filters.entity_alias_matches(
                    text, include_hidden=True
                )
                self.assertEqual([item["key"] for item in matches], [expected_key])
                self.assertEqual(filters.entity_alias_matches(text), [])

    def test_entity_aliases_are_indexed_per_name_and_cleared_on_reclassify(self) -> None:
        classify.classify_post(
            self._post("90", "村长带着杨钱钱一起巡视钱田村")
        )
        conn = store.connect()
        try:
            rows = conn.execute(
                "SELECT alias_key, matched_term FROM post_aliases "
                "WHERE post_id = ? ORDER BY alias_key",
                ("90",),
            ).fetchall()
        finally:
            conn.close()
        self.assertEqual(
            [(row["alias_key"], row["matched_term"]) for row in rows],
            [("cunzhang", "村长"), ("yang-qianqian", "杨钱钱")],
        )

        categories = classify.classify_post(self._post("90", "普通散步记录"))
        self.assertNotIn("qianqian_aliases", categories)
        conn = store.connect()
        try:
            count = conn.execute(
                "SELECT COUNT(*) FROM post_aliases WHERE post_id = ?",
                ("90",),
            ).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(count, 0)

    def test_entity_alias_matching_ignores_mentions_and_urls(self) -> None:
        cases = (
            "//@花猪厨:成功的猪手",
            "回复@宿命是爱上一只湘西小花猪:很有品味了",
            "看原图 https://example.com/花猪 和 t.cn/abc花猪",
            "没有称呼，只看用户名 @村长",
        )
        for text in cases:
            with self.subTest(text=text):
                self.assertEqual(filters.entity_alias_matches(text), [])

        matches = filters.entity_alias_matches(
            "@花猪厨:今天看到三色大花猪，村长快来"
        )
        self.assertEqual(
            [(item["key"], item["name"], item["terms"]) for item in matches],
            [("cunzhang", "村长", ["村长"]), ("hua-zhu", "花猪", ["花猪"])],
        )

    def test_alias_classification_and_shadow_storage_use_visible_body(self) -> None:
        categories = classify.classify_post(
            self._post("91", "//@花猪厨:成功的猪手")
        )
        self.assertNotIn("qianqian_aliases", categories)

        categories = classify.classify_post(
            self._post("92", "@花猪厨:今天看到三色大花猪")
        )
        self.assertIn("qianqian_aliases", categories)
        conn = store.connect()
        try:
            rows = conn.execute(
                "SELECT alias_key, matched_term FROM post_aliases WHERE post_id = ?",
                ("92",),
            ).fetchall()
        finally:
            conn.close()
        self.assertEqual(
            [(row["alias_key"], row["matched_term"]) for row in rows],
            [("hua-zhu", "花猪")],
        )

    def test_mengqian_cp_requires_interaction_match(self) -> None:
        categories = classify.classify_post(
            self._post("2", "今天钱钱和 @比格犬受害者联盟 高调示爱")
        )

        self.assertIn("interactions", categories)
        self.assertIn("interaction_mengqian_cp", categories)

    def test_interaction_account_mention_alone_is_not_published(self) -> None:
        categories = classify.classify_post(
            self._post("4", "@比格犬受害者联盟 端午安康")
        )

        self.assertNotIn("interactions", categories)
        self.assertNotIn("interaction_mengqian_cp", categories)

    def test_mengqian_cp_does_not_match_outside_interactions(self) -> None:
        categories = classify.classify_post(
            self._post("3", "今天看到一条普通官宣")
        )

        self.assertNotIn("interactions", categories)
        self.assertNotIn("interaction_mengqian_cp", categories)

    def test_curated_mengqian_cp_is_indexed_without_body_terms(self) -> None:
        categories = classify.classify_post(
            self._post("5284063264377508", "@比格犬受害者联盟 ​​​")
        )

        self.assertIn("interactions", categories)
        self.assertIn("interaction_mengqian_cp", categories)
        classify.classify_post(
            self._post("5284063264377508", "@比格犬受害者联盟 ​​​")
        )
        conn = store.connect()
        try:
            row = conn.execute(
                "SELECT matched_by FROM post_categories "
                "WHERE post_id = ? AND category = 'interaction_mengqian_cp'",
                ("5284063264377508",),
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(row["matched_by"], "curated")

    def test_confirmed_high_precision_phrases_are_indexed_as_memes(self) -> None:
        cases = (
            "今天钱钱又偷有屎的纸尿裤了",
            "早上好，小胖狗",
            "保安说是不是那只胖狗",
            "减肥失败",
            "全是钱钱的快递",
            "您的快递📦正在打包",
        )
        conn = store.connect()
        try:
            conn.executemany(
                "INSERT INTO posts (id, text_plain) VALUES (?, ?)",
                [(str(index), text) for index, text in enumerate(cases, start=10)],
            )
            conn.commit()
        finally:
            conn.close()
        seed = Path(self.temp_dir.name) / "high-precision.toml"
        seed.write_text(
            f"""
[[memes]]
slug = "high-precision"
name = "高精度测试"
match_mode = "mixed"
auto_publish_terms = [{", ".join(repr(text) for text in cases)}]
candidate_terms = []
search_queries = ["测试"]
exclude = ["排除"]
origin = "测试"
explanation = "测试"
boundary = "测试"
""",
            encoding="utf-8",
        )
        memes.sync(seed)
        for index, text in enumerate(cases, start=10):
            with self.subTest(text=text):
                categories = classify.classify_post(self._post(str(index), text))
                self.assertIn("memes", categories)

    def test_generic_diaper_and_bin_words_remain_reviewable(self) -> None:
        conn = store.connect()
        try:
            conn.executemany(
                "INSERT INTO posts (id, text_plain) VALUES (?, ?)",
                [("20", "纸尿裤放在桌上"), ("21", "垃圾桶放在地上")],
            )
            conn.commit()
        finally:
            conn.close()
        seed = Path(self.temp_dir.name) / "generic.toml"
        seed.write_text(
            """
[[memes]]
slug = "bin-test"
name = "垃圾桶测试"
match_mode = "mixed"
auto_publish_terms = ["垃圾桶"]
candidate_terms = ["纸尿裤"]
search_queries = ["垃圾桶"]
exclude = ["排除"]
origin = "测试"
explanation = "测试"
boundary = "测试"
""",
            encoding="utf-8",
        )
        memes.sync(seed)
        self.assertNotIn(
            "memes",
            classify.classify_post(self._post("20", "纸尿裤放在桌上")),
        )
        self.assertIn(
            "memes",
            classify.classify_post(self._post("21", "垃圾桶放在地上")),
        )

    def test_fan_fiction_links_use_separate_category(self) -> None:
        conn = store.connect()
        try:
            conn.execute(
                "INSERT INTO posts (id, text_plain) VALUES (?, ?)",
                ("30", "今天用胖爪爪打字"),
            )
            conn.execute(
                "INSERT INTO posts (id, text_plain) VALUES (?, ?)",
                ("31", "今天又偷吃了"),
            )
            conn.commit()
        finally:
            conn.close()
        seed = Path(self.temp_dir.name) / "fan-memes.toml"
        seed.write_text(
            """
[[memes]]
slug = "pangzhuazhua"
name = "胖爪爪"
kind = "fan_fiction"
match_mode = "mixed"
auto_publish_terms = ["胖爪爪"]

[[memes]]
slug = "touchi-test"
name = "偷吃测试"
kind = "behavior"
match_mode = "rule"
aliases = ["偷吃"]
""",
            encoding="utf-8",
        )
        memes.sync(seed)

        fan_categories = classify.classify_post(
            self._post("30", "今天用胖爪爪打字")
        )
        behavior_categories = classify.classify_post(
            self._post("31", "今天又偷吃了")
        )

        self.assertIn("fan_memes", fan_categories)
        self.assertNotIn("memes", fan_categories)
        self.assertIn("memes", behavior_categories)
        self.assertNotIn("fan_memes", behavior_categories)

    def test_family_interaction_is_not_aggregated_as_fan_fiction(self) -> None:
        conn = store.connect()
        try:
            conn.execute(
                "INSERT INTO posts (id, text_plain) VALUES (?, ?)",
                ("32", "小杨一家和钱钱的比格式合照"),
            )
            conn.commit()
        finally:
            conn.close()
        seed = Path(self.temp_dir.name) / "family.toml"
        seed.write_text(
            """
[[memes]]
slug = "chongni"
name = "比格之家"
kind = "family_interaction"
match_mode = "mixed"
auto_publish_terms = ["比格式合照"]
""",
            encoding="utf-8",
        )
        memes.sync(seed)

        categories = classify.classify_post(
            self._post("32", "小杨一家和钱钱的比格式合照")
        )

        self.assertNotIn("fan_memes", categories)
        self.assertNotIn("memes", categories)


if __name__ == "__main__":
    unittest.main()
