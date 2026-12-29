from __future__ import annotations

import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

import media_identity


def _sample(digest: str, base: float) -> dict:
    return {
        "sample_sha256": digest,
        "embedding": [base, base + 0.5, base + 1.0],
    }


class MediaIdentityTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.vault_dir = self.root / "private" / "media-identity-vault"
        self.keys = media_identity.MemoryKeyStore()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _bundle(self, subject: str, samples: list[dict]) -> tuple[Path, object]:
        path = self.root / f"{subject}.json"
        path.write_text(
            json.dumps(
                {
                    "schema_version": media_identity.FEATURE_BUNDLE_SCHEMA,
                    "subject_id": subject,
                    "kind": media_identity.SUBJECTS[subject]["kind"],
                    "model": "synthetic-test-model",
                    "model_version": "1",
                    "samples": samples,
                }
            ),
            encoding="utf-8",
        )
        return path, media_identity.load_feature_bundle(path, subject)

    def test_minor_bundle_is_limited_to_one_sample(self) -> None:
        path, _ = self._bundle(
            "son",
            [_sample("a" * 64, 0.1)],
        )
        raw = json.loads(path.read_text(encoding="utf-8"))
        raw["samples"].append(_sample("b" * 64, 0.2))
        path.write_text(json.dumps(raw), encoding="utf-8")

        with self.assertRaises(media_identity.EnrollmentError):
            media_identity.load_feature_bundle(path, "son")

    def test_subject_confirmation_mismatch_changes_nothing(self) -> None:
        path, bundle = self._bundle("xiaoyang", [_sample("a" * 64, 0.1)])
        del path
        with self.assertRaises(media_identity.EnrollmentCancelled):
            media_identity.enroll_subject(
                self.vault_dir,
                bundle,
                self.keys,
                lambda summary: "wrong",
                lambda sample: True,
            )

        self.assertFalse(self.vault_dir.exists())

    def test_only_individually_confirmed_samples_are_encrypted(self) -> None:
        _, bundle = self._bundle(
            "xiaoyang",
            [_sample("a" * 64, 0.125), _sample("b" * 64, 0.5)],
        )
        answers = iter([True, False])
        result = media_identity.enroll_subject(
            self.vault_dir,
            bundle,
            self.keys,
            lambda summary: summary["subject_id"],
            lambda sample: next(answers),
            confirmed_by="local-owner",
        )

        self.assertEqual(result["subject_count"], 1)
        self.assertEqual(result["sample_count"], 1)
        metadata = media_identity.inspect_vault(self.vault_dir)
        self.assertEqual(metadata["sample_count"], 1)
        self.assertNotIn("小杨", json.dumps(metadata, ensure_ascii=False))
        self.assertNotIn("0.125", json.dumps(metadata))

        _, payload = media_identity._decrypt_payload(self.vault_dir, self.keys)
        subject = payload["subjects"][0]
        self.assertEqual(subject["subject_id"], "xiaoyang")
        self.assertEqual(subject["samples"][0]["sample_sha256"], "a" * 64)

        ciphertext = (self.vault_dir / "embeddings.enc").read_text(encoding="utf-8")
        self.assertNotIn("小杨", ciphertext)
        self.assertNotIn("0.125", ciphertext)
        self.assertNotIn("a" * 64, ciphertext)
        enrollment_log = (self.vault_dir / "enrollment-log.jsonl").read_text(
            encoding="utf-8"
        )
        self.assertIn("a" * 64, enrollment_log)
        self.assertNotIn("b" * 64, enrollment_log)
        self.assertNotIn("0.125", enrollment_log)
        self.assertNotIn("小杨", enrollment_log)
        self.assertEqual(
            stat.S_IMODE(os.stat(self.vault_dir).st_mode),
            0o700,
        )
        for filename in ("vault.json", "embeddings.enc", "enrollment-log.jsonl"):
            self.assertEqual(
                stat.S_IMODE(os.stat(self.vault_dir / filename).st_mode),
                0o600,
            )

    def test_repeated_enrollment_uses_same_local_key(self) -> None:
        _, first = self._bundle("qianqian", [_sample("c" * 64, 0.3)])
        media_identity.enroll_subject(
            self.vault_dir,
            first,
            self.keys,
            lambda summary: summary["subject_id"],
            lambda sample: True,
        )
        first_key_id = media_identity.inspect_vault(self.vault_dir)["key_id"]
        _, second = self._bundle("xiaoyang", [_sample("d" * 64, 0.4)])
        media_identity.enroll_subject(
            self.vault_dir,
            second,
            self.keys,
            lambda summary: summary["subject_id"],
            lambda sample: True,
        )

        metadata, payload = media_identity._decrypt_payload(self.vault_dir, self.keys)
        self.assertEqual(metadata["key_id"], first_key_id)
        self.assertEqual(metadata["subject_count"], 2)
        self.assertEqual(
            {item["subject_id"] for item in payload["subjects"]},
            {"qianqian", "xiaoyang"},
        )

    def test_unignored_directory_inside_git_worktree_is_rejected_before_write(self) -> None:
        repository = self.root / "repository"
        repository.mkdir()
        subprocess.run(["git", "-C", str(repository), "init", "-q"], check=True)
        _, bundle = self._bundle("xiaoyang", [_sample("e" * 64, 0.6)])
        target = repository / "not-ignored" / "vault"

        with self.assertRaises(media_identity.EnrollmentError):
            media_identity.enroll_subject(
                target,
                bundle,
                self.keys,
                lambda summary: summary["subject_id"],
                lambda sample: True,
            )

        self.assertFalse(target.exists())
        self.assertFalse(target.parent.exists())


if __name__ == "__main__":
    unittest.main()
