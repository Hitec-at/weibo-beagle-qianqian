from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import baseline
import config
import memes
import store


class MemeSeedTest(unittest.TestCase):
    def test_pangshou_erxiangxing_is_curated(self) -> None:
        seed = memes.load_seed()
        item = next(m for m in seed if m["slug"] == "pangshou-erxiangxing")

        self.assertEqual(item["match_mode"], "mixed")
        self.assertEqual(len(item["curated_post_ids"]), 25)
        self.assertEqual(len(set(item["curated_post_ids"])), 25)
        self.assertEqual(
            item["representative_url"],
            "https://weibo.com/3866429224/5333186169013964",
        )

    def test_first_review_batch_is_recorded(self) -> None:
        seed = {item["slug"]: item for item in memes.load_seed()}

        self.assertEqual(
            set(seed["chishi"]["curated_post_ids"]),
            {"5341336321656934", "5358220445221881", "5278559430249600"},
        )
        self.assertEqual(
            set(seed["touchi"]["curated_post_ids"]),
            {"5305779676776585", "5302886017010419"},
        )
        self.assertEqual(
            set(seed["shouli"]["curated_post_ids"]),
            {
                "5338393051399605",
                "5271618083358631",
                "5327445222758150",
                "5304365923435602",
            },
        )
        self.assertNotIn("5296319899895967", seed["shouli"]["curated_post_ids"])

    def test_fanlaji_is_curated_with_ten_posts(self) -> None:
        seed = {item["slug"]: item for item in memes.load_seed()}
        item = seed["fanlaji"]

        self.assertNotIn("fanguoji", seed)
        self.assertEqual(item["name"], "翻垃圾")
        self.assertEqual(item["match_mode"], "curated")
        self.assertEqual(len(item["curated_post_ids"]), 10)
        self.assertIn("单纯提到收垃圾、卖纸箱、垃圾桶镜头不算", item["boundary"])
        self.assertEqual(memes.canonical_slug("fanguoji"), "fanlaji")

    def test_audited_false_positive_exclusions_are_registered(self) -> None:
        seed = {item["slug"]: item for item in memes.load_seed()}

        self.assertIn("猫咪领养", seed["chishi"]["exclude"])
        self.assertIn("我偷偷吃", seed["touchi"]["exclude"])
        self.assertIn("发小的狗", seed["pangshou-erxiangxing"]["exclude"])
        self.assertIn("11岁的边牧", seed["pangshou-erxiangxing"]["exclude"])
        self.assertNotIn("一箱", seed["shouli"]["exclude"])

    def test_confirmed_boundaries_are_registered_in_query_packs(self) -> None:
        seed = {item["slug"]: item for item in memes.load_seed()}

        self.assertIn(
            "有屎的纸尿裤", seed["chishi"]["auto_publish_terms"]
        )
        self.assertIn("垃圾桶", seed["chishi"]["candidate_terms"])
        self.assertIn("小胖狗", seed["pangshou-erxiangxing"]["auto_publish_terms"])
        self.assertIn("胖狗", seed["pangshou-erxiangxing"]["auto_publish_terms"])
        self.assertIn("减肥失败", seed["pangshou-erxiangxing"]["auto_publish_terms"])
        self.assertIn("钱钱的快递", seed["shouli"]["auto_publish_terms"])
        self.assertIn("只吃垃圾桶内容属于翻垃圾", seed["chishi"]["boundary"])
        self.assertIn(
            "不再要求同时出现体重变化和饮食控制两个环节",
            seed["pangshou-erxiangxing"]["boundary"],
        )

    def test_birthday_gift_terms_are_candidate_only(self) -> None:
        seed = {item["slug"]: item for item in memes.load_seed()}
        shouli = seed["shouli"]

        self.assertTrue({"寿礼", "十岁大寿"} <= set(shouli["candidate_terms"]))
        self.assertFalse(
            {"寿礼", "十岁大寿"} & set(shouli["auto_publish_terms"])
        )

    def test_comment_semantics_adoption_keeps_new_terms_candidate_only(self) -> None:
        seed = {item["slug"]: item for item in memes.load_seed()}
        shouli = seed["shouli"]
        chongni = seed["chongni"]

        self.assertTrue(
            {
                "店铺快递恢复",
                "淘宝店上新",
                "多久再上架",
                "商品补货",
                "粉丝晒单",
            }
            <= set(shouli["exclude"])
        )
        self.assertIn(
            "店铺公告、商品上新、补货、预售和买家晒单",
            shouli["boundary"],
        )
        self.assertIn("吉祥三比", chongni["candidate_terms"])
        self.assertNotIn("吉祥三比", chongni["auto_publish_terms"])
        self.assertNotIn("吉祥三比", chongni["search_queries"])

    def test_20261228_semantic_documents_and_hidden_alias_are_registered(self) -> None:
        root = Path(__file__).resolve().parents[1]
        index = (root / "docs/semantics/README.md").read_text(encoding="utf-8")
        professional = (
            root / "docs/semantics/professional-personas.md"
        ).read_text(encoding="utf-8")
        expected = {
            "xiaoyang-scolding-catchphrase.md": "与真实暴力或虐待判断的边界",
            "holy-light-and-ascension.md": "与宗教或现实身份判断的边界",
            "bicun-news-and-bad-hollywood.md": "与真实新闻、商业合作和代言关系的边界",
            "sleep-service-and-imperial-favor.md": "与真实亲密关系、性行为及粉丝服务的边界",
            "xiangxi-water-animal-nicknames.md": "与真实动物或品种判断的边界",
        }
        for filename, boundary in expected.items():
            with self.subTest(filename=filename):
                body = (root / "docs/semantics" / filename).read_text(encoding="utf-8")
                self.assertIn(filename, index)
                self.assertIn(boundary, body)
        self.assertIn("照护与村务的工资、津贴和鸡排结算", professional)
        self.assertIn("不证明钱钱真实受雇", professional)

        alias = next(
            item
            for item in config.ENTITY_ALIAS_DEFINITIONS
            if item["key"] == "qian-qian"
        )
        self.assertIn("浅浅哥", alias["terms"])
        self.assertFalse(alias["visible"])

    def test_20261118_semantic_terms_are_candidate_only(self) -> None:
        seed = {item["slug"]: item for item in memes.load_seed()}

        for slug, terms in {
            "touchi": {"鸡饭", "鸡食"},
            "cunzhang": {"钱村"},
        }.items():
            with self.subTest(slug=slug):
                rule = seed[slug]
                self.assertTrue(terms <= set(rule["candidate_terms"]))
                self.assertTrue(terms <= set(rule["search_queries"]))
                self.assertFalse(terms & set(rule["auto_publish_terms"]))

    def test_20261119_semantic_terms_are_candidate_only(self) -> None:
        seed = {item["slug"]: item for item in memes.load_seed()}
        rule = seed["cunzhang"]

        self.assertIn("鸡层群众", rule["candidate_terms"])
        self.assertIn("鸡层群众", rule["search_queries"])
        self.assertNotIn("鸡层群众", rule["auto_publish_terms"])

    def test_20261119_semantic_documents_are_registered(self) -> None:
        root = Path(__file__).resolve().parents[1]
        village = (root / "docs/semantics/qiantian-village-governance.md").read_text(
            encoding="utf-8"
        )
        weight = (root / "docs/semantics/weight-duality.md").read_text(
            encoding="utf-8"
        )
        index = (root / "docs/semantics/README.md").read_text(encoding="utf-8")

        self.assertIn("鸡层群众、咪民与福利审计", village)
        self.assertIn("文旅宣传与网红经济", village)
        self.assertIn("称重、胖瘦与庆祝性进食", weight)
        self.assertIn("不能自动归入本分类", weight)
        self.assertIn("weight-duality.md", index)

    def test_20261120_semantic_documents_are_registered(self) -> None:
        root = Path(__file__).resolve().parents[1]
        village = (root / "docs/semantics/qiantian-village-governance.md").read_text(
            encoding="utf-8"
        )
        weight = (root / "docs/semantics/weight-duality.md").read_text(
            encoding="utf-8"
        )

        self.assertIn("防汛抗洪与应急动员", village)
        self.assertIn("不代表钱钱现实中担任公职或参与救灾指挥", village)
        self.assertIn("5044483530691682", village)
        self.assertIn("“钱田村的秤”拟人叙事", weight)
        self.assertIn("不证明其他称重内容真实发生", weight)
        self.assertIn("5038352384133889", weight)

    def test_meme_kinds_are_registered(self) -> None:
        seed = {item["slug"]: item for item in memes.load_seed()}

        self.assertEqual(seed["pangzhuazhua"]["kind"], "fan_fiction")
        self.assertEqual(seed["cunzhang"]["kind"], "fan_fiction")
        self.assertEqual(seed["chongni"]["kind"], "family_interaction")
        self.assertNotIn("溺爱式喂养", {item["name"] for item in seed.values()})
        self.assertIn("胖爪爪文学", seed["pangzhuazhua"]["auto_publish_terms"])
        self.assertIn("钱田村", seed["cunzhang"]["auto_publish_terms"])
        self.assertIn("不表示钱钱真实担任村长", seed["cunzhang"]["boundary"])
        self.assertEqual(seed["chongni"]["name"], "比格之家")
        self.assertIn("溺爱式喂养", seed["chongni"]["aliases"])
        self.assertIn("小杨、儿子、女儿和钱钱", seed["chongni"]["boundary"])
        self.assertIn("家庭互动", seed["chongni"]["boundary"])
        self.assertNotIn("粉丝虚构", seed["chongni"]["boundary"])
        self.assertIn("普通喂食", seed["chongni"]["boundary"])
        self.assertEqual(
            set(seed["chongni"]["curated_post_ids"]),
            {
                "4944744780924736",
                "4938541493388799",
                "4934575672787700",
                "4941113683345592",
                "4803987008653744",
                "4817309384311808",
            },
        )
        self.assertEqual(seed["chishi"].get("kind", "behavior"), "behavior")

    def test_20261214_confirmed_boundaries_are_registered(self) -> None:
        seed = {item["slug"]: item for item in memes.load_seed()}

        self.assertIn("摔个狗吃屎", seed["chishi"]["exclude"])
        self.assertIn("跌个狗吃屎", seed["chishi"]["exclude"])
        self.assertIn("摔倒", seed["chishi"]["boundary"])
        self.assertIn("老黄", seed["pangshou-erxiangxing"]["exclude"])
        self.assertIn("小黄", seed["pangshou-erxiangxing"]["exclude"])
        self.assertIn("老黄、小黄", seed["pangshou-erxiangxing"]["boundary"])

    def test_20261214_semantic_documents_are_registered(self) -> None:
        root = Path(__file__).resolve().parents[1]
        village = (root / "docs/semantics/qiantian-village-governance.md").read_text(
            encoding="utf-8"
        )
        weight = (root / "docs/semantics/weight-duality.md").read_text(
            encoding="utf-8"
        )
        professional = (
            root / "docs/semantics/professional-personas.md"
        ).read_text(encoding="utf-8")
        classical = (
            root / "docs/semantics/classical-phrase-parody.md"
        ).read_text(encoding="utf-8")
        index = (root / "docs/semantics/README.md").read_text(encoding="utf-8")

        self.assertIn("酒桌应酬与基层监督", village)
        self.assertIn("舆情处置与平台限流", village)
        self.assertIn("致富节目与地方产业", village)
        self.assertIn("称重供应商与公平秤问责", weight)
        self.assertIn("体重数据与基层考核", weight)
        self.assertIn("与宠物服装类型的关系", professional)
        self.assertIn("胖瘦不能移", classical)
        self.assertIn("professional-personas.md", index)
        self.assertIn("classical-phrase-parody.md", index)

    def test_20261225_semantic_documents_are_registered(self) -> None:
        root = Path(__file__).resolve().parents[1]
        village = (root / "docs/semantics/qiantian-village-governance.md").read_text(
            encoding="utf-8"
        )
        weight = (root / "docs/semantics/weight-duality.md").read_text(
            encoding="utf-8"
        )
        professional = (
            root / "docs/semantics/professional-personas.md"
        ).read_text(encoding="utf-8")
        mock_unfollow = (root / "docs/semantics/mock-unfollow.md").read_text(
            encoding="utf-8"
        )
        index = (root / "docs/semantics/README.md").read_text(encoding="utf-8")

        self.assertIn("村长财产与侍奉", village)
        self.assertIn("假脱粉与暂时嫌弃", mock_unfollow)
        self.assertIn("家政清洁角色", professional)
        self.assertIn("照护角色", professional)
        self.assertIn("剃毛与脱衣显瘦、脱衣显肉", weight)
        self.assertIn("mock-unfollow.md", index)

    def test_20261227_categories_and_first_batch_are_registered(self) -> None:
        seed = {item["slug"]: item for item in memes.load_seed()}

        expected = {
            "yuer-shao": {
                "4698707021533088",
                "4671856832154673",
                "5053577408025052",
                "4676214767747735",
                "4678891837063190",
                "4776687683764581",
                "5014410647045338",
                "5372087871998105",
                "5280636770192150",
                "4619649251545140",
                "5289452865848316",
                "4619294837834829",
            },
            "fengliuzhai": {
                "4949910588753199",
                "4591419652572951",
                "4668568433594604",
                "5089059439379052",
                "5062970730881649",
                "4950922021832436",
                "4890875991688461",
                "4874430113385201",
                "4844369766778020",
                "4840143712161625",
                "4644319501484386",
            },
            "pangtouyu": {
                "4658459658162974",
                "4645062972278424",
                "4663281321252255",
            },
        }
        for slug, post_ids in expected.items():
            with self.subTest(slug=slug):
                item = seed[slug]
                self.assertEqual(item["kind"], "fan_fiction")
                self.assertEqual(item["match_mode"], "mixed")
                self.assertEqual(item["auto_publish_terms"], [])
                self.assertEqual(set(item["curated_post_ids"]), post_ids)

        self.assertIn("同源", seed["yuer-shao"]["boundary"])
        self.assertIn("不证明钱钱真实有过恋爱", seed["fengliuzhai"]["boundary"])
        self.assertIn("新外号", seed["pangtouyu"]["origin"])
        self.assertNotIn("孩子", seed["chongni"]["candidate_terms"])
        self.assertNotIn("子女", seed["chongni"]["candidate_terms"])

    def test_20261227_semantic_documents_are_registered(self) -> None:
        root = Path(__file__).resolve().parents[1]
        index = (root / "docs/semantics/README.md").read_text(encoding="utf-8")
        village = (
            root / "docs/semantics/qiantian-village-governance.md"
        ).read_text(encoding="utf-8")
        professional = (
            root / "docs/semantics/professional-personas.md"
        ).read_text(encoding="utf-8")

        for filename in (
            "qiantian-colonel-japan-tropes.md",
            "beagle-feng-shui-and-scapegoat.md",
            "fire-hero-and-20km-run.md",
            "fengliuzhai.md",
        ):
            self.assertTrue((root / "docs/semantics" / filename).exists())
            self.assertIn(filename, index)

        self.assertIn("吃苦在前与公厕履历", village)
        self.assertIn("不表示钱钱真实担任书记", village)
        self.assertIn("归入“i钱创作”下的“育儿嫂”条目", professional)
        self.assertIn(
            "不应当作为公开实体别名",
            (
                root / "docs/semantics/qiantian-colonel-japan-tropes.md"
            ).read_text(encoding="utf-8"),
        )
        self.assertIn(
            "不表示钱钱真实影响人的运势",
            (
                root / "docs/semantics/beagle-feng-shui-and-scapegoat.md"
            ).read_text(encoding="utf-8"),
        )
        self.assertIn(
            "没有原始记录可核验",
            (
                root / "docs/semantics/fire-hero-and-20km-run.md"
            ).read_text(encoding="utf-8"),
        )
        self.assertIn(
            "不证明恋爱、生育、风流经历",
            (
                root / "docs/semantics/fengliuzhai.md"
            ).read_text(encoding="utf-8"),
        )

    def test_pangtouyu_is_one_catalog_card_but_keeps_alias_index(self) -> None:
        public_keys = {
            item["key"] for item in config.PUBLIC_ENTITY_ALIAS_DEFINITIONS
        }
        catalog_keys = {
            item["key"] for item in config.CATALOG_ENTITY_ALIAS_DEFINITIONS
        }

        self.assertIn("pang-tou-yu", public_keys)
        self.assertNotIn("pang-tou-yu", catalog_keys)


class CuratedSyncTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.old_db_path = store.DB_PATH
        self.old_ledger_path = store.LEDGER_DB_PATH
        store.DB_PATH = Path(self.temp_dir.name) / "test.db"
        store.LEDGER_DB_PATH = Path(self.temp_dir.name) / "ledger.db"
        store.init_db()
        conn = store.connect()
        try:
            for post_id, text in (
                ("1", "今日体重管理记录46斤"),
                ("2", "刚吃了罐头又饿了"),
                ("3", "无关的胖瘦关键词"),
            ):
                conn.execute(
                    "INSERT INTO posts (id, text_plain) VALUES (?, ?)",
                    (post_id, text),
                )
            conn.commit()
        finally:
            conn.close()

    def tearDown(self) -> None:
        store.DB_PATH = self.old_db_path
        store.LEDGER_DB_PATH = self.old_ledger_path
        self.temp_dir.cleanup()

    def _seed(self, post_ids: list[str]) -> Path:
        path = Path(self.temp_dir.name) / "memes.toml"
        ids = ", ".join(f'"{post_id}"' for post_id in post_ids)
        path.write_text(
            f"""
[[memes]]
slug = "curated"
name = "人工条目"
match_mode = "curated"
curated_post_ids = [{ids}]
""",
            encoding="utf-8",
        )
        return path

    def test_curated_mode_links_only_approved_posts(self) -> None:
        summary = memes.sync(self._seed(["1", "2"]))
        rows = store.query_meme_posts("curated")

        self.assertEqual(summary[0]["matched_posts"], 2)
        self.assertEqual(summary[0]["kind"], "behavior")
        self.assertEqual(store.get_meme("curated")["kind"], "behavior")
        self.assertEqual({row["id"] for row in rows}, {"1", "2"})
        self.assertEqual({row["matched_by"] for row in rows}, {"curated"})

    def test_curated_mode_rejects_missing_post(self) -> None:
        with self.assertRaisesRegex(ValueError, "尚未入库：999"):
            memes.sync(self._seed(["1", "999"]))

    def test_legacy_slug_migration_preserves_links_and_baseline(self) -> None:
        conn = store.connect()
        try:
            conn.execute(
                "INSERT INTO memes (slug, name) VALUES ('fanguoji', '翻垃圾')"
            )
            conn.execute(
                """
                INSERT INTO post_memes (
                    post_id, meme_slug, matched_by, matched_term, confidence
                ) VALUES ('1', 'fanguoji', 'curated', '人工审定', 1.0)
                """
            )
            conn.execute(
                """
                INSERT INTO baseline_candidates (
                    baseline_version, post_id, meme_slug, source, query,
                    matched_term, status, observed_at
                ) VALUES (
                    'baseline-test', '1', 'fanguoji', 'local', '翻垃圾',
                    '翻垃圾', 'candidate', '2026-11-12T00:00:00Z'
                )
                """
            )
            conn.commit()
        finally:
            conn.close()

        self.assertTrue(store.rename_meme_slug("fanguoji", "fanlaji"))
        self.assertIsNone(store.get_meme("fanguoji"))
        self.assertEqual(store.get_meme("fanlaji")["name"], "翻垃圾")

        conn = store.connect()
        try:
            meme_slug = conn.execute(
                "SELECT meme_slug FROM post_memes WHERE post_id = '1'"
            ).fetchone()[0]
            baseline_slug = conn.execute(
                "SELECT meme_slug FROM baseline_candidates WHERE post_id = '1'"
            ).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(meme_slug, "fanlaji")
        self.assertEqual(baseline_slug, "fanlaji")


class ConfirmedBoundaryReplayTest(unittest.TestCase):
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

    def _set_post(self, post_id: str, text: str) -> None:
        conn = store.connect()
        try:
            conn.execute(
                "INSERT OR IGNORE INTO posts (id, text_plain) VALUES (?, ?)",
                (post_id, text),
            )
            conn.execute(
                "UPDATE posts SET text_plain = ? WHERE id = ?",
                (text, post_id),
            )
            conn.commit()
        finally:
            conn.close()

    def _statuses(self, post_id: str) -> dict[str, set[str]]:
        conn = store.connect()
        try:
            rows = conn.execute(
                """
                SELECT meme_slug, status
                FROM baseline_candidates
                WHERE baseline_version = 'baseline-rule65'
                  AND post_id = ?
                ORDER BY observed_at DESC
                """,
                (post_id,),
            ).fetchall()
        finally:
            conn.close()
        statuses: dict[str, set[str]] = {}
        for row in rows:
            statuses.setdefault(row["meme_slug"], set()).add(row["status"])
        return statuses

    def test_confirmed_human_boundaries_replay_through_rules(self) -> None:
        seed = memes.load_seed()
        for item in seed:
            for post_id in item.get("curated_post_ids") or []:
                self._set_post(str(post_id), "")

        cases = {
            "5234028678220391": (
                "一到家，奶奶和弟弟就和我说今天钱钱哥又偷妹妹有屎的纸尿裤了",
                "chishi",
            ),
            "5223004414149306": ("早上好🌞小胖狗～", "pangshou-erxiangxing"),
            "5219598859240577": (
                "保安大叔问是不是那只胖狗脖子是白色的",
                "pangshou-erxiangxing",
            ),
            "5232897495401918": ("减肥失败☹️", "pangshou-erxiangxing"),
            "5246370361640174": (
                "胖的还在吃，瘦的已经睡觉了",
                "pangshou-erxiangxing",
            ),
            "5231732026510004": ("您的快递📦正在打包～", "shouli"),
            "5235115999366135": ("全是钱钱的快递📦", "shouli"),
        }
        for post_id, (text, _) in cases.items():
            self._set_post(post_id, text)
        self._set_post("5219209567277286", "昨天偷吃太多了，饿他两天！")
        self._set_post("5313804204247818", "垃圾桶放在地上没一分钟！")

        self._set_post("human-1", "没有自动命中词的微博")
        store.link_post_meme(
            "human-1",
            "pangshou-erxiangxing",
            "人工审定",
            matched_by="human",
        )

        baseline.build("baseline-rule65")

        for post_id, (_, meme_slug) in cases.items():
            self.assertIn(
                "published",
                self._statuses(post_id).get(meme_slug, set()),
                post_id,
            )

        self.assertIn(
            "published",
            self._statuses("5219209567277286").get("touchi", set()),
        )
        self.assertNotIn(
            "published",
            self._statuses("5219209567277286").get(
                "pangshou-erxiangxing", set()
            ),
        )
        self.assertNotIn(
            "published",
            self._statuses("5313804204247818").get("chishi", set()),
        )
        self.assertIn(
            "published",
            self._statuses("5313804204247818").get("fanlaji", set()),
        )

        conn = store.connect()
        try:
            human_links = {
                row["meme_slug"]: row["matched_by"]
                for row in conn.execute(
                    "SELECT meme_slug, matched_by FROM post_memes WHERE post_id = ?",
                    ("human-1",),
                ).fetchall()
            }
        finally:
            conn.close()
        self.assertEqual(human_links.get("pangshou-erxiangxing"), "human")


if __name__ == "__main__":
    unittest.main()
