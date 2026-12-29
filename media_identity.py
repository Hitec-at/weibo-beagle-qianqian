"""本地家庭指纹库的离线建档骨架。

本模块只接收已经计算好的特征清单，不读取图片、音频或摄像头。身份向量使用
本机密钥库中的随机密钥加密；密钥不写入仓库、环境文件或账本。
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import math
import os
import secrets
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Protocol

from cryptography.fernet import Fernet, InvalidToken


VAULT_SCHEMA = "local-family-fingerprint-vault-v1"
FEATURE_BUNDLE_SCHEMA = "offline-feature-bundle-v1"
ENROLLMENT_LOG_SCHEMA = "local-family-enrollment-log-v1"
KEYCHAIN_SERVICE = "weibo-beagle-qianqian.media-identity.v1"

SUBJECTS = {
    "xiaoyang": {"label": "小杨", "kind": "face", "minor": False, "max_samples": 5},
    "son": {"label": "儿子", "kind": "face", "minor": True, "max_samples": 1},
    "daughter": {
        "label": "女儿",
        "kind": "face",
        "minor": True,
        "max_samples": 1,
    },
    "qianqian": {
        "label": "钱钱",
        "kind": "dog_appearance",
        "minor": False,
        "max_samples": 5,
    },
}


class EnrollmentError(ValueError):
    """特征清单或身份库状态不符合格式。"""


class EnrollmentCancelled(EnrollmentError):
    """人工没有确认主体或任何样本。"""


class KeyStore(Protocol):
    def create_key(self) -> tuple[str, bytes]:
        """创建随机密钥并返回 key_id 与 Fernet 密钥。"""

    def load_key(self, key_id: str) -> bytes:
        """按 key_id 读取本机密钥。"""


class MacOSKeychain:
    """把 Fernet 密钥存入 macOS 钥匙串，不落盘、不读环境变量。"""

    def __init__(self, service: str = KEYCHAIN_SERVICE) -> None:
        self.service = service

    @staticmethod
    def _require_macos() -> None:
        if sys.platform != "darwin":
            raise EnrollmentError("当前仅支持 macOS 钥匙串；测试须注入内存密钥库")

    @staticmethod
    def _key_id(key: bytes) -> str:
        return hashlib.sha256(key).hexdigest()[:24]

    def create_key(self) -> tuple[str, bytes]:
        self._require_macos()
        key = Fernet.generate_key()
        key_id = self._key_id(key)
        command = [
            "/usr/bin/security",
            "add-generic-password",
            "-U",
            "-a",
            key_id,
            "-s",
            self.service,
            "-w",
            key.decode("ascii"),
        ]
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            raise EnrollmentError("无法把身份库密钥写入 macOS 钥匙串")
        return key_id, key

    def load_key(self, key_id: str) -> bytes:
        self._require_macos()
        result = subprocess.run(
            [
                "/usr/bin/security",
                "find-generic-password",
                "-a",
                key_id,
                "-s",
                self.service,
                "-w",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            raise EnrollmentError("macOS 钥匙串中找不到身份库密钥")
        key = result.stdout.strip().encode("ascii")
        if self._key_id(key) != key_id:
            raise EnrollmentError("身份库密钥与记录不匹配")
        try:
            Fernet(key)
        except (ValueError, TypeError) as exc:
            raise EnrollmentError("钥匙串中的身份库密钥格式无效") from exc
        return key


class MemoryKeyStore:
    """只用于测试的进程内密钥库。"""

    def __init__(self) -> None:
        self._keys: dict[str, bytes] = {}

    def create_key(self) -> tuple[str, bytes]:
        key = Fernet.generate_key()
        key_id = hashlib.sha256(key).hexdigest()[:24]
        self._keys[key_id] = key
        return key_id, key

    def load_key(self, key_id: str) -> bytes:
        try:
            return self._keys[key_id]
        except KeyError as exc:
            raise EnrollmentError("测试密钥库中找不到身份库密钥") from exc


@dataclass(frozen=True)
class FeatureSample:
    sha256: str
    embedding: tuple[float, ...]


@dataclass(frozen=True)
class FeatureBundle:
    subject_id: str
    model: str
    model_version: str
    samples: tuple[FeatureSample, ...]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_feature_bundle(path: str | Path, subject_id: str) -> FeatureBundle:
    """读取不含原始媒体的离线特征清单，并验证主体用途。"""
    if subject_id not in SUBJECTS:
        raise EnrollmentError(f"不支持的身份主体：{subject_id}")
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EnrollmentError("无法读取特征清单") from exc
    if not isinstance(raw, dict) or raw.get("schema_version") != FEATURE_BUNDLE_SCHEMA:
        raise EnrollmentError("特征清单版本不受支持")
    subject = SUBJECTS[subject_id]
    if raw.get("subject_id") != subject_id:
        raise EnrollmentError("特征清单主体与命令行主体不一致")
    if raw.get("kind") != subject["kind"]:
        raise EnrollmentError("特征清单类型与已确认范围不一致")
    model = str(raw.get("model") or "").strip()
    model_version = str(raw.get("model_version") or "").strip()
    if not model or len(model) > 128 or not model_version or len(model_version) > 64:
        raise EnrollmentError("特征模型名称或版本无效")
    raw_samples = raw.get("samples")
    if not isinstance(raw_samples, list) or not raw_samples:
        raise EnrollmentError("特征清单至少需要一个样本")
    if len(raw_samples) > subject["max_samples"]:
        raise EnrollmentError(
            f"{subject_id} 最多允许 {subject['max_samples']} 个样本"
        )

    samples: list[FeatureSample] = []
    dimension: int | None = None
    seen_hashes: set[str] = set()
    for raw_sample in raw_samples:
        if not isinstance(raw_sample, dict):
            raise EnrollmentError("样本特征格式无效")
        digest = str(raw_sample.get("sample_sha256") or "").lower()
        if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
            raise EnrollmentError("样本哈希必须是 SHA-256 十六进制字符串")
        if digest in seen_hashes:
            raise EnrollmentError("同一特征清单不能重复包含相同样本")
        seen_hashes.add(digest)
        vector = raw_sample.get("embedding")
        if not isinstance(vector, list) or not vector or len(vector) > 4096:
            raise EnrollmentError("特征向量长度无效")
        try:
            numeric = tuple(float(value) for value in vector)
        except (TypeError, ValueError) as exc:
            raise EnrollmentError("特征向量必须是数字") from exc
        if not all(math.isfinite(value) for value in numeric):
            raise EnrollmentError("特征向量不能包含无穷值或空值")
        if dimension is None:
            dimension = len(numeric)
        elif len(numeric) != dimension:
            raise EnrollmentError("同一主体的特征向量维度必须一致")
        samples.append(FeatureSample(digest, numeric))
    return FeatureBundle(subject_id, model, model_version, tuple(samples))


def _ensure_private_directory(directory: Path) -> None:
    probe_dir = directory
    while not probe_dir.exists() and probe_dir != probe_dir.parent:
        probe_dir = probe_dir.parent
    probe = subprocess.run(
        ["git", "-C", str(probe_dir), "rev-parse", "--show-toplevel"],
        check=False,
        capture_output=True,
        text=True,
    )
    if probe.returncode == 0:
        ignored = subprocess.run(
            ["git", "-C", probe.stdout.strip(), "check-ignore", "-q", str(directory)],
            check=False,
        )
        if ignored.returncode != 0:
            raise EnrollmentError("身份库目录位于 Git 工作树中且没有被忽略")

    parent = directory.parent
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if parent == Path(".").resolve() or parent.name == "private":
        os.chmod(parent, 0o700)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(directory, 0o700)


def _atomic_write(path: Path, data: bytes) -> None:
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        temporary.replace(path)
        os.chmod(path, 0o600)
    finally:
        if temporary.exists():
            temporary.unlink()


def _write_json(path: Path, payload: dict) -> None:
    encoded = (
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    _atomic_write(path, encoded)


def _read_metadata(directory: Path) -> dict | None:
    path = directory / "vault.json"
    if not path.exists():
        return None
    try:
        metadata = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EnrollmentError("vault.json 无法读取") from exc
    if metadata.get("schema_version") != VAULT_SCHEMA:
        raise EnrollmentError("身份库格式版本不受支持")
    if metadata.get("encryption") != "fernet-aes128-cbc-hmac-sha256":
        raise EnrollmentError("身份库加密算法不受支持")
    return metadata


def _decrypt_payload(directory: Path, key_store: KeyStore) -> tuple[dict, dict]:
    metadata = _read_metadata(directory)
    if metadata is None:
        raise EnrollmentError("身份库尚未建立")
    key = key_store.load_key(str(metadata.get("key_id") or ""))
    encrypted_path = directory / "embeddings.enc"
    try:
        decrypted = Fernet(key).decrypt(encrypted_path.read_bytes())
        payload = json.loads(decrypted.decode("utf-8"))
    except (OSError, InvalidToken, ValueError, UnicodeDecodeError) as exc:
        raise EnrollmentError("身份库无法解密或内容已损坏") from exc
    if payload.get("schema_version") != VAULT_SCHEMA:
        raise EnrollmentError("加密身份库格式版本不受支持")
    return metadata, payload


def inspect_vault(directory: str | Path) -> dict:
    """只返回非敏感元数据，不需要读取钥匙串。"""
    metadata = _read_metadata(Path(directory))
    if metadata is None:
        return {
            "schema_version": VAULT_SCHEMA,
            "initialized": False,
        }
    return {"schema_version": VAULT_SCHEMA, "initialized": True, **metadata}


def enroll_subject(
    directory: str | Path,
    bundle: FeatureBundle,
    key_store: KeyStore,
    confirm_subject: Callable[[dict], str],
    confirm_sample: Callable[[dict], bool],
    confirmed_by: str | None = None,
) -> dict:
    """逐人、逐样本确认后写入加密身份库。"""
    if bundle.subject_id not in SUBJECTS:
        raise EnrollmentError(f"不支持的身份主体：{bundle.subject_id}")
    subject = SUBJECTS[bundle.subject_id]
    summary = {
        "subject_id": bundle.subject_id,
        "label": subject["label"],
        "kind": subject["kind"],
        "minor": subject["minor"],
        "model": bundle.model,
        "model_version": bundle.model_version,
        "sample_count": len(bundle.samples),
        "sample_hashes": [sample.sha256 for sample in bundle.samples],
        "scope": "仅保存到本机加密身份库；首期不启用声纹或外部身份匹配",
    }
    if confirm_subject(summary).strip() != bundle.subject_id:
        raise EnrollmentCancelled("主体确认未通过，身份库没有改动")
    accepted = tuple(
        sample
        for sample in bundle.samples
        if confirm_sample({"subject_id": bundle.subject_id, "sha256": sample.sha256})
    )
    if not accepted:
        raise EnrollmentCancelled("没有确认任何样本，身份库没有改动")

    vault_dir = Path(directory).expanduser().resolve()
    _ensure_private_directory(vault_dir)
    metadata = _read_metadata(vault_dir)
    if metadata is None:
        key_id, key = key_store.create_key()
        vault_id = secrets.token_hex(16)
        created_at = _now()
        payload = {"schema_version": VAULT_SCHEMA, "vault_id": vault_id, "subjects": []}
    else:
        metadata, payload = _decrypt_payload(vault_dir, key_store)
        key_id = str(metadata["key_id"])
        key = key_store.load_key(key_id)
        vault_id = str(payload["vault_id"])
        created_at = str(metadata["created_at"])

    subject_key = hashlib.sha256(
        f"{vault_id}\0{bundle.subject_id}".encode("utf-8")
    ).hexdigest()[:24]
    record = {
        "subject_key": subject_key,
        "subject_id": bundle.subject_id,
        "label": subject["label"],
        "kind": subject["kind"],
        "minor": subject["minor"],
        "model": bundle.model,
        "model_version": bundle.model_version,
        "samples": [
            {
                "sample_sha256": sample.sha256,
                "embedding": list(sample.embedding),
            }
            for sample in accepted
        ],
        "confirmed_at": _now(),
        "confirmed_by": confirmed_by or getpass.getuser(),
    }
    subjects = [
        item for item in payload["subjects"] if item.get("subject_id") != bundle.subject_id
    ]
    subjects.append(record)
    subjects.sort(key=lambda item: str(item.get("subject_id") or ""))
    payload["subjects"] = subjects

    encrypted = Fernet(key).encrypt(
        (json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    )
    _atomic_write(vault_dir / "embeddings.enc", encrypted)
    new_metadata = {
        "schema_version": VAULT_SCHEMA,
        "vault_id": vault_id,
        "key_id": key_id,
        "encryption": "fernet-aes128-cbc-hmac-sha256",
        "created_at": created_at,
        "updated_at": _now(),
        "subject_count": len(subjects),
        "sample_count": sum(len(item.get("samples") or []) for item in subjects),
        "thresholds": {},
        "model_binding_required": True,
    }
    _write_json(vault_dir / "vault.json", new_metadata)

    log_event = {
        "schema_version": ENROLLMENT_LOG_SCHEMA,
        "event": "enrolled",
        "at": _now(),
        "subject_key": subject_key,
        "kind": subject["kind"],
        "model": bundle.model,
        "model_version": bundle.model_version,
        "sample_hashes": [sample.sha256 for sample in accepted],
        "sample_count": len(accepted),
        "confirmed_by": record["confirmed_by"],
    }
    log_path = vault_dir / "enrollment-log.jsonl"
    descriptor = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(descriptor, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(log_event, ensure_ascii=False, sort_keys=True) + "\n")
    return {
        "subject_key": subject_key,
        "subject_count": new_metadata["subject_count"],
        "sample_count": new_metadata["sample_count"],
        "vault": str(vault_dir),
    }


def _interactive_subject(summary: dict) -> str:
    print("主体：", summary["label"], f"（{summary['kind']}）")
    print("样本数量：", summary["sample_count"])
    print("样本哈希：", *summary["sample_hashes"], sep="\n  ")
    print("范围：", summary["scope"])
    return input(f"确认请完整输入 {summary['subject_id']}，其他输入取消：")


def _interactive_sample(sample: dict) -> bool:
    answer = input(f"确认纳入样本 {sample['sha256']}？[y/N] ")
    return answer.strip().lower() == "y"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="本地家庭指纹库离线建档工具；不读取图片、音频，不启用身份匹配。"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    inspect_parser = commands.add_parser("inspect", help="查看非敏感库元数据")
    inspect_parser.add_argument(
        "--vault-dir", default="private/media-identity-vault"
    )
    enroll_parser = commands.add_parser("enroll", help="逐人、逐样本确认后加密入库")
    enroll_parser.add_argument("--subject", choices=sorted(SUBJECTS), required=True)
    enroll_parser.add_argument("--feature-file", required=True)
    enroll_parser.add_argument(
        "--vault-dir", default="private/media-identity-vault"
    )
    args = parser.parse_args(argv)

    if args.command == "inspect":
        print(json.dumps(inspect_vault(args.vault_dir), ensure_ascii=False, indent=2))
        return 0
    try:
        bundle = load_feature_bundle(args.feature_file, args.subject)
        result = enroll_subject(
            args.vault_dir,
            bundle,
            MacOSKeychain(),
            _interactive_subject,
            _interactive_sample,
        )
    except (EnrollmentError, KeyboardInterrupt) as exc:
        print(f"未建档：{exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
