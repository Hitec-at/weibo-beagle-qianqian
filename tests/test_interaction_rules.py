from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import classify
import config
import filters
import interaction_rules
import store

ROOT = Path(__file__).resolve().parents[1]


def _load_audit_module():
    path = ROOT / "scripts" / "audit_interactions.py"
    spec = importlib.util.spec_from_file_location("audit_interactions", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class InteractionRulesTest(unittest.TestCase):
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
            "raw_json": "{}",
        }

    def test_reviewed_snapshot_counts_are_locked(self) -> None:
        self.assertEqual(len(interaction_rules.REVIEWED_CP_IDS), 7)
        self.assertEqual(len(interaction_rules.REVIEWED_B_INTERACTION_IDS), 169)
        self.assertEqual(len(interaction_rules.REVIEWED_UNRELATED_IDS), 42)
        self.assertEqual(len(interaction_rules.REVIEWED_UNSURE_IDS), 31)
        self.assertEqual(len(interaction_rules.REVIEWED_PUBLIC_IDS), 176)
        self.assertEqual(len(interaction_rules.REVIEWED_EXCLUDED_IDS), 73)

    def test_reviewed_ids_match_the_saved_review(self) -> None:
        review = json.loads(
            (ROOT / interaction_rules.REVIEW_SOURCE).read_text(encoding="utf-8")
        )
        expected = {
            group: {item["id"] for item in review if item["group"] == group}
            for group in "ABCD"
        }
        self.assertEqual(interaction_rules.REVIEWED_CP_IDS, expected["A"])
        self.assertEqual(
            interaction_rules.REVIEWED_B_INTERACTION_IDS,
            expected["B"],
        )
        self.assertEqual(
            interaction_rules.REVIEWED_UNRELATED_IDS,
            expected["C"],
        )
        self.assertEqual(interaction_rules.REVIEWED_UNSURE_IDS, expected["D"])

    def test_reviewed_decisions_override_broad_context(self) -> None:
        a_id = next(iter(interaction_rules.REVIEWED_CP_IDS))
        b_id = next(iter(interaction_rules.REVIEWED_B_INTERACTION_IDS))
        c_id = next(iter(interaction_rules.REVIEWED_UNRELATED_IDS))
        d_id = next(iter(interaction_rules.REVIEWED_UNSURE_IDS))

        a_categories = classify.classify_post(
            self._post(a_id, "@比格犬受害者联盟")
        )
        self.assertIn("interactions", a_categories)
        self.assertIn("interaction_mengqian_cp", a_categories)

        b_categories = classify.classify_post(
            self._post(b_id, "钱钱和@比格犬受害者联盟互动")
        )
        self.assertIn("interactions", b_categories)
        self.assertNotIn("interaction_mengqian_cp", b_categories)

        c_categories = classify.classify_post(
            self._post(c_id, "钱钱和@比格犬受害者联盟互动")
        )
        self.assertNotIn("interactions", c_categories)

        d_categories = classify.classify_post(
            self._post(d_id, "钱钱和@比格犬受害者联盟互动")
        )
        self.assertNotIn("interactions", d_categories)

    def test_new_posts_require_high_precision_context(self) -> None:
        cp = classify.classify_post(
            self._post(
                "9000000000000001",
                "@比格犬受害者联盟 今天官宣和钱钱炒CP",
            )
        )
        self.assertIn("interactions", cp)
        self.assertIn("interaction_mengqian_cp", cp)

        ordinary = classify.classify_post(
            self._post(
                "9000000000000002",
                "钱钱和@比格犬受害者联盟互相打趣",
            )
        )
        self.assertIn("interactions", ordinary)
        self.assertNotIn("interaction_mengqian_cp", ordinary)

        unrelated = classify.classify_post(
            self._post(
                "9000000000000003",
                "钱钱呼吁救助流浪狗 @比格犬受害者联盟",
            )
        )
        self.assertNotIn("interactions", unrelated)

        account_only = classify.classify_post(
            self._post("9000000000000004", "@比格犬受害者联盟 端午安康")
        )
        self.assertNotIn("interactions", account_only)

    def test_golden_bus_alias_and_c24_interaction(self) -> None:
        self.assertIn("金毛巴士", interaction_rules.config.INTERACT_KEYWORDS)

        c24 = classify.classify_post(
            self._post(
                "4618994008723773",
                "钱村新闻发言人在哪[疑问]",
                retweeted_user="金毛巴士",
            )
        )
        self.assertIn("interactions", c24)
        self.assertNotIn("interaction_mengqian_cp", c24)

        account_only = classify.classify_post(
            self._post(
                "9000000000000005",
                "@金毛巴士 端午安康",
                retweeted_user="金毛巴士",
            )
        )
        self.assertNotIn("interactions", account_only)

    def test_soft_spot_candidate_term_requires_relationship_context(self) -> None:
        self.assertIn("软肋", config.INTERACT_CONTEXT_CANDIDATE_TERMS)
        self.assertNotIn("软肋", config.INTERACT_KEYWORDS)

        plain = self._post("9000000000000006", "今天聊到一个软肋")
        self.assertIsNone(interaction_rules.evaluate_interaction(plain))
        self.assertNotIn("interactions", classify.classify_post(plain))

        contextual = self._post("9000000000000007", "钱钱是比盟的软肋")
        decision = interaction_rules.evaluate_interaction(contextual)
        self.assertIsNotNone(decision)
        self.assertEqual(decision.group, "D")
        self.assertFalse(decision.published)
        self.assertEqual(decision.matched_by, "candidate")
        self.assertNotIn("interactions", classify.classify_post(contextual))

    def test_audit_keeps_excluded_candidates_without_category_rows(self) -> None:
        conn = store.connect()
        try:
            conn.executemany(
                "INSERT INTO posts (id, text_plain, ts) VALUES (?, ?, ?)",
                [
                    ("7001", "@比格犬受害者联盟 端午安康", 1),
                    (
                        "7002",
                        "钱钱呼吁救助流浪狗 @比格犬受害者联盟",
                        2,
                    ),
                    ("7003", "钱钱和@比格犬受害者联盟互相打趣", 3),
                    (
                        "7004",
                        "@比格犬受害者联盟 今天官宣和钱钱炒CP",
                        4,
                    ),
                    ("7005", "钱钱是比盟的软肋", 5),
                    ("7006", "今天聊到一个软肋", 6),
                ],
            )
            conn.commit()
        finally:
            conn.close()

        rows = _load_audit_module()._rows(Path(store.DB_PATH))
        groups = {row["id"]: row["group"] for row in rows}
        self.assertEqual(groups["7001"], "D")
        self.assertEqual(groups["7002"], "C")
        self.assertEqual(groups["7003"], "B")
        self.assertEqual(groups["7004"], "A")
        self.assertEqual(groups["7005"], "D")
        self.assertNotIn("7006", groups)

    def test_search_expands_single_village_to_qiancun(self) -> None:
        self.assertEqual(filters.search_terms("村"), ["钱村"])
        self.assertEqual(filters.search_terms("钱村"), ["钱村"])
        self.assertEqual(filters.search_terms("村 偷吃"), ["钱村", "偷吃"])
        self.assertEqual(filters.search_terms("村长"), ["村长"])


if __name__ == "__main__":
    unittest.main()
