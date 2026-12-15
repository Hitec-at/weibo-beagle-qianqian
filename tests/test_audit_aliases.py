from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

import store

ROOT = Path(__file__).resolve().parents[1]


def _load_audit_module():
    path = ROOT / "scripts" / "audit_aliases.py"
    spec = importlib.util.spec_from_file_location("audit_aliases", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class AliasAuditTest(unittest.TestCase):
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

    def test_audit_compares_old_and_cleaned_body_matches(self) -> None:
        conn = store.connect()
        try:
            conn.executemany(
                "INSERT INTO posts (id, uid, mid, ts, text_plain) VALUES (?, ?, ?, ?, ?)",
                [
                    ("1", "42", "1001", 100, "普通正文里有花猪"),
                    ("2", "42", "1002", 200, "//@花猪厨:成功的猪手"),
                    ("3", "42", "1003", 300, "回复@村长:路过"),
                    ("4", "42", "1004", 400, "村长今天来巡视"),
                    ("5", "42", "1005", 500, "胖媳妇想喝奶茶了"),
                ],
            )
            conn.execute(
                "INSERT INTO comments "
                "(id, post_id, root_id, text_plain, like_count, fetched_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                ("c1", "2", "c1", "花猪真可爱", 9, "2026-12-15"),
            )
            conn.commit()
        finally:
            conn.close()

        rows = _load_audit_module()._audit(Path(store.DB_PATH))
        by_alias = {row["alias"]: row for row in rows}
        flower_pig = by_alias["花猪"]
        self.assertEqual(flower_pig["raw_body_post_count"], 2)
        self.assertEqual(flower_pig["body_post_count"], 1)
        self.assertEqual(
            [item["post_id"] for item in flower_pig["mention_only_matches"]],
            ["2"],
        )
        self.assertEqual(flower_pig["comment_count"], 1)

        village_head = by_alias["村长"]
        self.assertEqual(village_head["raw_body_post_count"], 2)
        self.assertEqual(village_head["body_post_count"], 1)
        self.assertEqual(
            [item["post_id"] for item in village_head["mention_only_matches"]],
            ["3"],
        )

        candidate = by_alias["胖媳妇"]
        self.assertEqual(candidate["body_post_count"], 1)


if __name__ == "__main__":
    unittest.main()
