from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import daily_ops


class DailyOpsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_default_fetch_budget_reserves_twenty_percent_of_daily_limit(self) -> None:
        args = daily_ops.build_parser().parse_args(["run"])

        self.assertEqual(args.fetch_mode, "auto")
        self.assertEqual(args.max_requests, 800)

    def test_capture_classification_counts(self) -> None:
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript(
            """
            CREATE TABLE post_categories (post_id TEXT, category TEXT);
            CREATE TABLE post_memes (post_id TEXT, meme_slug TEXT);
            CREATE TABLE post_aliases (post_id TEXT, alias_key TEXT);
            INSERT INTO post_categories VALUES
                ('100', 'hot'), ('200', 'hot'), ('200', 'interactions');
            INSERT INTO post_memes VALUES
                ('100', 'chishi'), ('100', 'touchi'), ('200', 'chishi');
            INSERT INTO post_aliases VALUES
                ('100', 'cunzhang'), ('200', 'cunzhang'), ('200', 'lao-zhu');
            """
        )

        counts = daily_ops.capture_classification_counts(connection)
        connection.close()

        self.assertEqual(
            counts["categories"],
            {
                "hot": {"associations": 2, "unique_posts": 2},
                "interactions": {"associations": 1, "unique_posts": 1},
            },
        )
        self.assertEqual(
            counts["memes"],
            {
                "chishi": {"associations": 2, "unique_posts": 2},
                "touchi": {"associations": 1, "unique_posts": 1},
            },
        )
        self.assertEqual(
            counts["aliases"],
            {
                "cunzhang": {"associations": 2, "unique_posts": 2},
                "lao-zhu": {"associations": 1, "unique_posts": 1},
            },
        )

    def test_classification_deltas_keep_positive_zero_and_negative_changes(
        self,
    ) -> None:
        result = daily_ops.classification_deltas(
            {
                "categories": {
                    "gone": {"associations": 2, "unique_posts": 2},
                    "hot": {"associations": 3, "unique_posts": 2},
                    "same": {"associations": 1, "unique_posts": 1},
                },
                "memes": {
                    "chishi": {"associations": 2, "unique_posts": 2}
                },
            },
            {
                "categories": {
                    "hot": {"associations": 5, "unique_posts": 4},
                    "new": {"associations": 1, "unique_posts": 1},
                    "same": {"associations": 1, "unique_posts": 1},
                },
                "memes": {
                    "chishi": {"associations": 1, "unique_posts": 1},
                    "touchi": {"associations": 3, "unique_posts": 2},
                },
            },
        )

        categories = {
            row["category"]: row for row in result["category_deltas"]
        }
        self.assertEqual(categories["hot"]["association_delta"], 2)
        self.assertEqual(categories["hot"]["unique_posts_delta"], 2)
        self.assertEqual(categories["same"]["association_delta"], 0)
        self.assertEqual(categories["gone"]["association_delta"], -2)
        self.assertEqual(categories["new"]["association_delta"], 1)

        memes = {row["meme_slug"]: row for row in result["meme_deltas"]}
        self.assertEqual(memes["chishi"]["association_delta"], -1)
        self.assertEqual(memes["touchi"]["association_delta"], 3)
        self.assertEqual(memes["touchi"]["unique_posts_delta"], 2)

    def test_classification_deltas_report_alias_changes(self) -> None:
        result = daily_ops.classification_deltas(
            {
                "categories": {},
                "memes": {},
                "aliases": {
                    "cunzhang": {"associations": 2, "unique_posts": 2},
                },
            },
            {
                "categories": {},
                "memes": {},
                "aliases": {
                    "cunzhang": {"associations": 3, "unique_posts": 2},
                    "lao-zhu": {"associations": 1, "unique_posts": 1},
                },
            },
        )

        aliases = {row["alias_key"]: row for row in result["alias_deltas"]}
        self.assertEqual(aliases["cunzhang"]["association_delta"], 1)
        self.assertEqual(aliases["cunzhang"]["unique_posts_delta"], 0)
        self.assertEqual(aliases["lao-zhu"]["association_delta"], 1)

    def test_success_manifest_records_mysql_target(self) -> None:
        result = daily_ops.write_run_manifest(
            self.root,
            {
                "stamp": "20261114T010000Z",
                "status": "success",
                "request_ledger": {
                    "used": 447,
                    "limit": 500,
                    "by_category": {"timeline": 33, "comments": 20},
                },
                "data": {
                    "target": "mysql",
                    "posts": 5005,
                    "comments": 791,
                },
                "baseline": {"version": "baseline-20261114T010000Z"},
            },
        )

        manifest = json.loads(Path(result["path"]).read_text(encoding="utf-8"))
        self.assertEqual(manifest["schema_version"], 2)
        self.assertEqual(manifest["status"], "success")
        self.assertEqual(manifest["request_ledger"]["remaining"], 53)
        self.assertEqual(manifest["data"]["target"], "mysql")
        self.assertEqual(manifest["data"]["posts"], 5005)
        self.assertEqual(manifest["category_deltas"], [])
        self.assertEqual(manifest["meme_deltas"], [])
        self.assertEqual(manifest["alias_deltas"], [])

    def test_manifest_records_classification_deltas_idempotently(self) -> None:
        state = {
            "stamp": "20261114T010000Z",
            "status": "success",
            "request_ledger": {"used": 447, "limit": 500},
            "data": {
                "target": "mysql",
                "posts": 5005,
                "comments": 0,
            },
            "baseline": {"version": "baseline-20261114T010000Z"},
            "classification_before": {
                "categories": {
                    "hot": {"associations": 2, "unique_posts": 2}
                },
                "memes": {
                    "chishi": {"associations": 1, "unique_posts": 1}
                },
            },
            "classification_after": {
                "categories": {
                    "hot": {"associations": 4, "unique_posts": 3},
                    "interactions": {
                        "associations": 1,
                        "unique_posts": 1,
                    },
                },
                "memes": {
                    "chishi": {"associations": 2, "unique_posts": 2},
                    "touchi": {"associations": 1, "unique_posts": 1},
                },
            },
        }

        first = daily_ops.write_run_manifest(self.root, state)
        first_payload = json.loads(
            Path(first["path"]).read_text(encoding="utf-8")
        )
        second = daily_ops.write_run_manifest(self.root, state)
        second_payload = json.loads(
            Path(second["path"]).read_text(encoding="utf-8")
        )

        self.assertEqual(first_payload, second_payload)
        categories = {
            row["category"]: row for row in first_payload["category_deltas"]
        }
        self.assertEqual(categories["hot"]["association_delta"], 2)
        self.assertEqual(categories["interactions"]["association_delta"], 1)
        memes = {
            row["meme_slug"]: row for row in first_payload["meme_deltas"]
        }
        self.assertEqual(memes["chishi"]["association_delta"], 1)
        self.assertEqual(memes["touchi"]["association_delta"], 1)

    def test_success_manifest_requires_both_classification_snapshots(self) -> None:
        with self.assertRaises(ValueError):
            daily_ops.write_run_manifest(
                self.root,
                {
                    "stamp": "20261114T010000Z",
                    "status": "success",
                    "request_ledger": {"used": 10, "limit": 500},
                    "data": {
                        "target": "mysql",
                        "posts": 5005,
                        "comments": 0,
                    },
                    "baseline": {"version": "baseline-20261114T010000Z"},
                    "classification_before": {
                        "categories": {
                            "hot": {
                                "associations": 2,
                                "unique_posts": 2,
                            }
                        },
                        "memes": {},
                    },
                },
            )

    def test_success_manifest_requires_mysql_target_and_counts(self) -> None:
        base = {
            "stamp": "20261114T010000Z",
            "status": "success",
            "request_ledger": {"used": 10, "limit": 500},
            "baseline": {"version": "baseline-20261114T010000Z"},
        }
        with self.assertRaises(ValueError):
            daily_ops.write_run_manifest(
                self.root,
                {
                    **base,
                    "data": {
                        "target": "github-release",
                        "posts": 5005,
                        "comments": 0,
                    },
                },
            )
        with self.assertRaises(ValueError):
            daily_ops.write_run_manifest(
                self.root,
                {
                    **base,
                    "data": {"target": "mysql", "posts": 5005},
                },
            )

    def test_failed_manifest_requires_failed_stage(self) -> None:
        with self.assertRaises(ValueError):
            daily_ops.write_run_manifest(
                self.root,
                {
                    "stamp": "20261114T010000Z",
                    "status": "failed",
                    "request_ledger": {"used": 10, "limit": 500},
                    "data": {},
                },
            )

    @staticmethod
    def _classification_counts(value: int) -> dict:
        return {
            "categories": {
                "hot": {
                    "associations": value,
                    "unique_posts": value,
                }
            },
            "memes": {},
            "aliases": {},
        }

    @patch("mysql_sync.sync_sqlite")
    @patch("comment_pilot.export")
    @patch("comment_pilot.select_posts", return_value=[])
    @patch("candidate_review.export_human_review")
    @patch("candidate_review.export_batches")
    @patch("classify.run_daily")
    @patch("baseline.build")
    @patch("daily_ops.store.weibo_request_stats")
    @patch("daily_ops.capture_classification_counts")
    @patch("daily_ops.store.init_db")
    def test_run_daily_pipeline_applies_mysql_and_writes_manifest(
        self,
        _init_db,
        capture_counts,
        request_stats,
        baseline_build,
        classify_daily,
        candidate_batches,
        candidate_human,
        select_posts,
        comment_export,
        sync_sqlite,
    ) -> None:
        before = self._classification_counts(10)
        after = self._classification_counts(11)
        capture_counts.side_effect = [before, after]
        request_stats.return_value = {
            "total": 12,
            "categories": {"timeline": 12},
        }
        classify_daily.return_value = {
            "processed": 2,
            "rules_fingerprint": "fingerprint-1",
            "full_reclassification": False,
        }
        candidate_batches.return_value = {
            "total_pending": 0,
            "batches": [],
        }
        candidate_human.return_value = {"pending": 0}
        comment_export.return_value = {"posts": 0}
        sync_sqlite.return_value = {
            "mode": "apply",
            "totals": {
                "insert": 1,
                "update": 0,
                "delete": 0,
                "unchanged": 10,
            },
            "target_counts": {"posts": 11, "comments": 3},
        }

        result = daily_ops.run_daily_pipeline(
            output_dir=self.root / "run",
            stamp="20261215T010000Z",
            apply_mysql=True,
        )

        self.assertEqual(result["status"], "success")
        manifest = json.loads(
            Path(result["manifest"]).read_text(encoding="utf-8")
        )
        self.assertEqual(manifest["status"], "success")
        self.assertEqual(manifest["data"]["posts"], 11)
        self.assertEqual(manifest["data"]["comments"], 3)
        self.assertEqual(manifest["classification"]["rules_fingerprint"], "fingerprint-1")
        self.assertEqual(manifest["alias_deltas"], [])
        self.assertEqual(manifest["request_ledger"]["used"], 12)
        sync_sqlite.assert_called_once()

    @patch("mysql_sync.sync_sqlite")
    @patch("comment_pilot.export")
    @patch("comment_pilot.select_posts", return_value=[])
    @patch("candidate_review.export_human_review")
    @patch("candidate_review.export_batches")
    @patch("classify.run_daily")
    @patch("baseline.build")
    @patch("daily_ops.store.weibo_request_stats")
    @patch("daily_ops.capture_classification_counts")
    @patch("daily_ops.store.init_db")
    def test_run_daily_pipeline_defaults_to_preview_without_mysql_write(
        self,
        _init_db,
        capture_counts,
        request_stats,
        baseline_build,
        classify_daily,
        candidate_batches,
        candidate_human,
        select_posts,
        comment_export,
        sync_sqlite,
    ) -> None:
        counts = self._classification_counts(10)
        capture_counts.side_effect = [counts, counts]
        request_stats.return_value = {"total": 0, "categories": {}}
        classify_daily.return_value = {
            "processed": 0,
            "rules_fingerprint": "fingerprint-1",
            "full_reclassification": False,
        }
        candidate_batches.return_value = {"total_pending": 0, "batches": []}
        candidate_human.return_value = {"pending": 0}
        comment_export.return_value = {"posts": 0}
        sync_sqlite.return_value = {
            "mode": "dry-run",
            "totals": {
                "insert": 0,
                "update": 0,
                "delete": 0,
                "unchanged": 10,
            },
            "target_counts": {"posts": 10, "comments": 0},
        }

        result = daily_ops.run_daily_pipeline(
            output_dir=self.root / "preview",
            stamp="20261215T010001Z",
            apply_mysql=False,
        )

        self.assertEqual(result["status"], "dry-run")
        self.assertTrue(Path(result["preview"]).is_file())
        self.assertFalse(
            (self.root / "preview" / "run-manifest.json").exists()
        )
        self.assertFalse(sync_sqlite.call_args.kwargs["apply"])

    @patch("mysql_sync.sync_sqlite")
    @patch("comment_pilot.export")
    @patch("comment_pilot.select_posts", return_value=[])
    @patch("candidate_review.export_human_review")
    @patch("candidate_review.export_batches")
    @patch("classify.run_daily", side_effect=RuntimeError("分类失败"))
    @patch("baseline.build")
    @patch("daily_ops.store.weibo_request_stats")
    @patch("daily_ops.capture_classification_counts")
    @patch("daily_ops.store.init_db")
    def test_run_daily_pipeline_writes_failed_manifest(
        self,
        _init_db,
        capture_counts,
        request_stats,
        baseline_build,
        classify_daily,
        candidate_batches,
        candidate_human,
        select_posts,
        comment_export,
        sync_sqlite,
    ) -> None:
        counts = self._classification_counts(10)
        capture_counts.return_value = counts
        request_stats.return_value = {"total": 0, "categories": {}}

        result = daily_ops.run_daily_pipeline(
            output_dir=self.root / "failed",
            stamp="20261215T010002Z",
            apply_mysql=True,
        )

        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["failed_stage"], "classification")
        manifest = json.loads(
            Path(result["manifest"]).read_text(encoding="utf-8")
        )
        self.assertEqual(manifest["status"], "failed")
        self.assertEqual(manifest["failed_stage"], "classification")
        sync_sqlite.assert_not_called()

    def test_semantic_proposal_validation_and_review_dossier(self) -> None:
        candidate_dir = self.root / "candidate"
        candidate_dir.mkdir()
        (candidate_dir / "human-review.json").write_text(
            json.dumps(
                {
                    "test-meme": [
                        {
                            "candidate_key": "candidate-1",
                            "post_id": "100",
                            "meme_slug": "test-meme",
                            "confidence": 0.6,
                            "reason": "需要确认主体",
                            "evidence": ["post.text"],
                        }
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        proposals = self.root / "proposals.json"
        proposals.write_text(
            json.dumps(
                {
                    "schema_version": "semantic-proposals-v1",
                    "proposals": [
                        {
                            "proposal_key": "alias-1",
                            "kind": "entity_alias",
                            "title": "增加测试别名",
                            "target": "钱钱实体别名",
                            "proposed_change": {"add": ["测试称呼"]},
                            "reason": "两个帖子重复出现",
                            "confidence": 0.9,
                            "evidence": [
                                {
                                    "post_id": "100",
                                    "comment_id": "c1",
                                    "quote": "测试称呼",
                                }
                            ],
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        result = daily_ops.build_review_dossier(
            candidate_dir,
            self.root / "review",
            "20261114T010000Z",
            proposals_path=proposals,
            post_lookup=lambda post_id: {
                "id": post_id,
                "uid": "42",
                "mid": f"m-{post_id}",
            },
        )

        self.assertEqual(result["human_candidates"], 1)
        self.assertEqual(result["semantic_proposals"], 1)
        markdown = Path(result["markdown"]).read_text(encoding="utf-8")
        self.assertIn("第一部分：待确认微博（1）", markdown)
        self.assertIn("第二部分：规则与内容建议（1）", markdown)
        self.assertIn(
            "[微博原文（100/c1）](https://weibo.com/42/m-100)",
            markdown,
        )
        self.assertIn(
            "[微博原文](https://weibo.com/42/m-100)（`100`）",
            markdown,
        )

    def test_empty_semantic_proposals_file_is_valid(self) -> None:
        path = self.root / "empty-proposals.json"
        path.write_text(
            json.dumps(
                {
                    "schema_version": "semantic-proposals-v1",
                    "proposals": [],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        self.assertEqual(daily_ops.load_semantic_proposals(path), [])

    def test_semantic_proposals_render_without_human_candidates(self) -> None:
        candidate_dir = self.root / "candidate-empty"
        candidate_dir.mkdir()
        (candidate_dir / "human-review.json").write_text("{}", encoding="utf-8")
        proposals = self.root / "proposals-no-human.json"
        proposals.write_text(
            json.dumps(
                {
                    "schema_version": "semantic-proposals-v1",
                    "proposals": [
                        {
                            "proposal_key": "semantic-doc-1",
                            "kind": "semantic_document",
                            "title": "补充测试语义叙事",
                            "target": "docs/semantics/test.md",
                            "proposed_change": {"add": ["测试叙事"]},
                            "reason": "评论中稳定出现同一解释",
                            "confidence": 0.91,
                            "evidence": [
                                {
                                    "post_id": "200",
                                    "comment_id": "c2",
                                    "quote": "测试引文",
                                }
                            ],
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        result = daily_ops.build_review_dossier(
            candidate_dir,
            self.root / "review-no-human",
            "20261224T010000Z",
            proposals_path=proposals,
            post_lookup=lambda post_id: {
                "id": post_id,
                "uid": "42",
                "mid": f"m-{post_id}",
            },
        )

        self.assertEqual(result["human_candidates"], 0)
        self.assertEqual(result["semantic_proposals"], 1)
        payload = json.loads(
            Path(result["json"]).read_text(encoding="utf-8")
        )
        self.assertEqual(payload["human_candidates"], [])
        self.assertEqual(
            payload["semantic_proposals"][0]["proposal_key"],
            "semantic-doc-1",
        )
        markdown = Path(result["markdown"]).read_text(encoding="utf-8")
        self.assertIn("第一部分：待确认微博（0）", markdown)
        self.assertIn("第二部分：规则与内容建议（1）", markdown)
        self.assertIn(
            "[微博原文（200/c2）](https://weibo.com/42/m-200)",
            markdown,
        )

    def test_invalid_semantic_proposal_kind_is_rejected(self) -> None:
        path = self.root / "bad.json"
        path.write_text(
            json.dumps(
                {
                    "proposals": [
                        {
                            "proposal_key": "bad-1",
                            "kind": "unknown",
                            "title": "无效",
                            "target": "测试",
                            "proposed_change": {"x": 1},
                            "confidence": 0.9,
                            "evidence": [{"post_id": "1"}],
                        }
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        with self.assertRaises(ValueError):
            daily_ops.load_semantic_proposals(path)


if __name__ == "__main__":
    unittest.main()
