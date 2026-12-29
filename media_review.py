"""独立多模态取证 CLI。

默认不联网、不调用付费模型。真实媒体下载和 DeepSeek 调用必须分别显式开启；
本模块不读取本地身份库，也不构造任何本地身份匹配。
"""
from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
import json
import math
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Callable, Iterator
from urllib.parse import quote, urljoin, urlparse
from zoneinfo import ZoneInfo

import requests


EVIDENCE_SCHEMA = "multimodal-evidence-v1"
INSPECT_SCHEMA = "multimodal-review-inspect-v1"
BUDGET_LEDGER_SCHEMA = "media-review-budget-ledger-v1"
TASK_SCHEMA = "multimodal-review-task-v1"

DEFAULT_DAILY_BUDGET_CNY = Decimal("5.00")
VISION_MODEL = "deepseek-flash"
DEEPSEEK_BASE_URL = "https://api.deepseek.com"

MAX_IMAGES_PER_POST = 4
MAX_VIDEO_FRAMES = 6
MAX_ASR_SEGMENTS = 3
ASR_SEGMENT_MS = 110_000
ASR_OVERLAP_MS = 2_000
MAX_IMAGE_BYTES = 32 * 1024 * 1024
MAX_VIDEO_BYTES = 256 * 1024 * 1024
MAX_ASR_BYTES = 8 * 1024 * 1024
MAX_VISION_REQUEST_BYTES = 48 * 1024 * 1024
MAX_PROMPT_OUTPUT_TOKENS = 2_048
VIDEO_FRAME_END_MARGIN_MS = 500

# 峰值价格、缓存未命中、图片上限 1024 token 与实际提示词余量。
VISION_RESERVATION_CNY = Decimal("0.020000")
ASR_LIST_PRICE_PER_HOUR_CNY = Decimal("0.78")
SHANGHAI = ZoneInfo("Asia/Shanghai")
MICRO_CNY = Decimal("0.000001")

VISION_PROMPT = """你是媒体取证组件。只描述图片中可以直接观察到的内容，不判断真实身份，不根据画外信息补全，不决定内容分类。
只输出一个 json 对象，不要输出 Markdown 代码块或额外说明。输出格式示例：
{"visible_subjects":["可见的狗、人物及相对位置"],"visible_actions":["画面中正在发生的动作"],"ocr_text":["图片中可辨认的文字原文"],"identity_cues":["只写体型、毛色、大致年龄段等外观线索"],"uncertainty":["遮挡、裁切、模糊或无法确认的部分"]}
五个字段必须完整，值都必须是字符串数组。看不清或没有内容就返回空数组。ocr_text 不解释语气；identity_cues 不猜真实姓名或家庭关系。"""


def _micro(value: Decimal) -> Decimal:
    return value.quantize(MICRO_CNY, rounding=ROUND_HALF_UP)


def _decimal_text(value: Decimal) -> str:
    return format(_micro(value), "f")


class BudgetLimitReached(RuntimeError):
    """当日软上限不足以登记下一次调用。"""


class DownloadError(RuntimeError):
    """公开媒体无法安全下载。"""


class MediaToolError(RuntimeError):
    """本机媒体规范化、探测或抽取失败。"""


class ExternalServiceError(RuntimeError):
    """外部服务失败，不保存可能含敏感信息的响应正文。"""

    def __init__(
        self,
        error_type: str,
        *,
        status_code: int | None = None,
        request_id: str = "",
        retryable: bool = False,
        finish_reason: str = "",
        usage: dict | None = None,
    ) -> None:
        super().__init__(error_type)
        self.error_type = error_type
        self.status_code = status_code
        self.request_id = request_id
        self.retryable = retryable
        self.finish_reason = finish_reason
        self.usage = usage if isinstance(usage, dict) else None


class VisionBlocked(ExternalServiceError):
    """模型内容安全策略拒绝处理图片。"""


class BudgetLedger:
    """按日追加 JSONL 事件；未结算预留始终占用软上限。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser()

    def _ensure_parent(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self.path.parent.name == "private":
            os.chmod(self.path.parent, 0o700)

    @contextmanager
    def _lock(self, write: bool = False) -> Iterator[object | None]:
        if write:
            self._ensure_parent()
        if not self.path.exists() and not write:
            yield None
            return
        if write:
            descriptor = os.open(
                self.path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600
            )
            handle = os.fdopen(descriptor, "a+", encoding="utf-8")
        else:
            handle = self.path.open("r", encoding="utf-8")
        with handle:
            os.chmod(self.path, 0o600)
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX if write else fcntl.LOCK_SH)
            try:
                yield handle
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    @staticmethod
    def _events(handle: object | None) -> list[dict]:
        if handle is None:
            return []
        handle.seek(0)
        events: list[dict] = []
        for line in handle:
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except ValueError as exc:
                raise RuntimeError("预算账本包含无法解析的记录") from exc
            if event.get("schema_version") != BUDGET_LEDGER_SCHEMA:
                raise RuntimeError("预算账本版本不受支持")
            events.append(event)
        return events

    @staticmethod
    def _state(events: list[dict], day: str) -> dict:
        reservations: dict[str, dict] = {}
        for event in events:
            if event.get("day") != day:
                continue
            reservation_id = str(event.get("reservation_id") or "")
            if not reservation_id:
                continue
            if event.get("event") == "reserve":
                reservations[reservation_id] = {
                    "estimated_cny": Decimal(str(event.get("estimated_cny") or "0")),
                    "actual_cny": None,
                }
            elif event.get("event") == "settle" and reservation_id in reservations:
                reservations[reservation_id]["actual_cny"] = Decimal(
                    str(event.get("actual_cny") or "0")
                )
        settled = sum(
            (
                value["actual_cny"]
                for value in reservations.values()
                if value["actual_cny"] is not None
            ),
            Decimal("0"),
        )
        outstanding = sum(
            (
                value["estimated_cny"]
                for value in reservations.values()
                if value["actual_cny"] is None
            ),
            Decimal("0"),
        )
        return {
            "settled_cny": _micro(settled),
            "reserved_cny": _micro(outstanding),
            "committed_cny": _micro(settled + outstanding),
            "reservation_count": sum(
                1 for value in reservations.values() if value["actual_cny"] is not None
            ),
        }

    def state(self, day: str) -> dict:
        with self._lock() as handle:
            return self._state(self._events(handle), day)

    def reserve(
        self,
        day: str,
        kind: str,
        estimated_cny: Decimal,
        daily_limit_cny: Decimal,
    ) -> str:
        estimate = _micro(estimated_cny)
        if estimate <= 0:
            raise ValueError("调用预留金额必须大于零")
        with self._lock(write=True) as handle:
            events = self._events(handle)
            state = self._state(events, day)
            committed = state["committed_cny"]
            if (
                committed >= daily_limit_cny
                or committed + estimate > daily_limit_cny
            ):
                raise BudgetLimitReached("daily_budget_limit_reached")
            reservation_id = uuid.uuid4().hex
            event = {
                "schema_version": BUDGET_LEDGER_SCHEMA,
                "event": "reserve",
                "reservation_id": reservation_id,
                "day": day,
                "kind": kind,
                "estimated_cny": _decimal_text(estimate),
                "recorded_at": _utc_now(),
            }
            handle.seek(0, os.SEEK_END)
            handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
            return reservation_id

    def settle(self, reservation_id: str, actual_cny: Decimal) -> None:
        with self._lock(write=True) as handle:
            events = self._events(handle)
            reservation = next(
                (
                    event
                    for event in events
                    if event.get("event") == "reserve"
                    and event.get("reservation_id") == reservation_id
                ),
                None,
            )
            if reservation is None:
                raise RuntimeError("预算预留不存在")
            if any(
                event.get("event") == "settle"
                and event.get("reservation_id") == reservation_id
                for event in events
            ):
                raise RuntimeError("预算预留已经结算")
            actual = max(Decimal("0"), _micro(actual_cny))
            event = {
                "schema_version": BUDGET_LEDGER_SCHEMA,
                "event": "settle",
                "reservation_id": reservation_id,
                "day": reservation.get("day"),
                "kind": reservation.get("kind"),
                "actual_cny": _decimal_text(actual),
                "recorded_at": _utc_now(),
            }
            handle.seek(0, os.SEEK_END)
            handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _shanghai_now() -> datetime:
    return datetime.now(SHANGHAI)


def _day(clock: Callable[[], datetime]) -> str:
    return clock().astimezone(SHANGHAI).date().isoformat()


def _is_peak(at: datetime) -> bool:
    local = at.astimezone(SHANGHAI)
    if local.weekday() >= 5:
        return False
    return 9 <= local.hour < 12 or 14 <= local.hour < 18


def vision_cost_cny(usage: dict | None, at: datetime) -> Decimal:
    """按官方峰谷价保守估算；缺少 usage 时由调用方保留整笔预留。"""
    if not isinstance(usage, dict):
        return VISION_RESERVATION_CNY
    if usage.get("prompt_tokens") is None or usage.get("completion_tokens") is None:
        return VISION_RESERVATION_CNY
    try:
        input_tokens = int(usage["prompt_tokens"])
        output_tokens = int(usage["completion_tokens"])
    except (TypeError, ValueError):
        return VISION_RESERVATION_CNY
    if input_tokens < 0 or output_tokens < 0:
        return VISION_RESERVATION_CNY
    if input_tokens == 0 and output_tokens == 0:
        return VISION_RESERVATION_CNY
    peak = _is_peak(at)
    input_rate = Decimal("2") if peak else Decimal("1")
    output_rate = Decimal("8") if peak else Decimal("4")
    cost = (
        Decimal(input_tokens) * input_rate
        + Decimal(output_tokens) * output_rate
    ) / Decimal("1000000")
    return _micro(cost)


def asr_reservation_cny(duration_ms: int) -> Decimal:
    seconds = max(1, math.ceil(duration_ms / 1000))
    return _micro(
        Decimal(seconds) * ASR_LIST_PRICE_PER_HOUR_CNY / Decimal("3600")
    )


def _media_entry(index: int, kind: str, url: str) -> dict:
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest() if url else ""
    return {
        "index": index,
        "kind": kind,
        "source_url_sha256": digest,
        "source_url": url,
        "status": "not_processed",
    }


def _video_node(node: dict) -> tuple[str, str]:
    if not isinstance(node, dict):
        return "", ""
    raw_media_info = node.get("media_info")
    media_info = raw_media_info if isinstance(raw_media_info, dict) else {}
    stream = (
        media_info.get("stream_url_hd")
        or media_info.get("stream_url")
        or media_info.get("url")
        or ""
    )
    poster = node.get("page_pic") or media_info.get("page_pic") or ""
    if isinstance(poster, dict):
        poster = poster.get("url") or ""
    return str(stream), str(poster)


def task_from_post_row(row: dict) -> dict:
    urls: list[str] = []
    media: list[dict] = []

    def append(kind: str, url: str) -> None:
        value = str(url or "").strip()
        if value and value not in urls and value.startswith(("http://", "https://")):
            urls.append(value)
            media.append(_media_entry(len(media), kind, value))

    try:
        pics = json.loads(row.get("pics_json") or "[]")
    except ValueError:
        pics = []
    if isinstance(pics, list):
        for pic in pics:
            if isinstance(pic, dict):
                append("image", pic.get("url") or pic.get("large") or pic.get("thumb") or "")

    raw: dict = {}
    try:
        parsed_raw = json.loads(row.get("raw_json") or "{}")
        raw = parsed_raw if isinstance(parsed_raw, dict) else {}
    except ValueError:
        raw = {}
    page = raw.get("page_info") or {}
    if isinstance(page, dict):
        stream, _ = _video_node(page)
        append("video", stream)
    mix = raw.get("mix_media_info") or {}
    for item in (mix.get("items") or []) if isinstance(mix, dict) else []:
        if not isinstance(item, dict):
            continue
        data = item.get("data") or {}
        if not isinstance(data, dict):
            continue
        if item.get("type") == "video" or data.get("object_type") == "video":
            stream, _ = _video_node(data)
            append("video", stream)
        elif item.get("type") == "pic":
            large = (
                data.get("large")
                or data.get("mw2000")
                or data.get("original")
                or data.get("largest")
                or data.get("bmiddle")
                or {}
            )
            append("image", large.get("url") if isinstance(large, dict) else "")
    return {
        "schema_version": TASK_SCHEMA,
        "post_id": str(row.get("id") or ""),
        "candidate_keys": [],
        "media": media,
    }


def load_task_from_sqlite(db_path: str | Path, post_id: str) -> dict:
    """只读打开本地微博库，不读取 MySQL 或远程接口。"""
    path = Path(db_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError("本地微博数据库不存在")
    uri = f"file:{quote(str(path))}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute(
            "SELECT id, pics_json, raw_json FROM posts WHERE id = ?", (str(post_id),)
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise LookupError(f"本地微博库中找不到 {post_id}")
    return task_from_post_row(dict(row))


def load_task_file(path: str | Path) -> dict:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("无法读取本地取证任务 JSON") from exc
    if not isinstance(raw, dict) or not str(raw.get("post_id") or "").strip():
        raise ValueError("取证任务缺少 post_id")
    raw_media = raw.get("media")
    if not isinstance(raw_media, list):
        raise ValueError("取证任务缺少 media 数组")
    media: list[dict] = []
    for raw_item in raw_media:
        if not isinstance(raw_item, dict) or raw_item.get("kind") not in {"image", "video"}:
            raise ValueError("媒体类型只支持 image 或 video")
        media.append(
            _media_entry(len(media), str(raw_item["kind"]), str(raw_item.get("url") or ""))
        )
    keys = raw.get("candidate_keys") or []
    if not isinstance(keys, list):
        raise ValueError("candidate_keys 必须是数组")
    return {
        "schema_version": TASK_SCHEMA,
        "post_id": str(raw["post_id"]),
        "candidate_keys": [str(key) for key in keys],
        "media": media,
    }


def estimate_task_cny(task: dict) -> Decimal:
    images = sum(1 for item in task["media"] if item["kind"] == "image")
    videos = sum(1 for item in task["media"] if item["kind"] == "video")
    vision_calls = min(images, MAX_IMAGES_PER_POST) + videos * MAX_VIDEO_FRAMES
    asr_calls = videos * MAX_ASR_SEGMENTS
    total = Decimal(vision_calls) * VISION_RESERVATION_CNY
    total += Decimal(asr_calls) * asr_reservation_cny(ASR_SEGMENT_MS)
    return _micro(total)


def _without_source_urls(evidence: dict) -> dict:
    evidence["media"] = [
        {key: value for key, value in item.items() if key != "source_url"}
        for item in evidence["media"]
    ]
    return evidence


def _validate_public_media_url(url: str, allowed_suffixes: tuple[str, ...]) -> None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme != "https" or not host or parsed.username or parsed.password:
        raise DownloadError("media_url_not_allowed")
    if not any(host == suffix or host.endswith("." + suffix) for suffix in allowed_suffixes):
        raise DownloadError("media_host_not_allowed")


class UnavailableDownloader:
    def download(self, url: str, destination: Path, max_bytes: int) -> int:
        del url, destination, max_bytes
        raise DownloadError("media_download_not_enabled")


class PublicMediaDownloader:
    """只下载新浪图床和微博 CDN 的公开 HTTPS 媒体，不携带 Cookie。"""

    ALLOWED_SUFFIXES = ("sinaimg.cn", "weibocdn.com")

    def __init__(self, session: requests.Session | None = None) -> None:
        self.session = session or requests.Session()
        self.session.trust_env = False
        self.session.cookies.clear()

    def download(self, url: str, destination: Path, max_bytes: int) -> int:
        current = url
        for _ in range(4):
            _validate_public_media_url(current, self.ALLOWED_SUFFIXES)
            try:
                response = self.session.get(
                    current,
                    headers={"Accept": "*/*", "User-Agent": "media-review/1"},
                    stream=True,
                    timeout=(10, 60),
                    allow_redirects=False,
                )
            except requests.RequestException as exc:
                raise DownloadError("media_download_failed") from exc
            try:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("Location")
                    if not location:
                        raise DownloadError("media_redirect_invalid")
                    current = urljoin(current, location)
                    continue
                if response.status_code != 200:
                    raise DownloadError(f"media_http_{response.status_code}")
                written = 0
                destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with destination.open("wb") as handle:
                    for chunk in response.iter_content(chunk_size=64 * 1024):
                        if not chunk:
                            continue
                        written += len(chunk)
                        if written > max_bytes:
                            raise DownloadError("media_too_large")
                        handle.write(chunk)
                os.chmod(destination, 0o600)
                if written == 0:
                    raise DownloadError("media_empty")
                return written
            finally:
                response.close()
        raise DownloadError("media_too_many_redirects")


class MediaTools:
    """使用本机 ffmpeg/ffprobe，不调用外部转码服务。"""

    @staticmethod
    def _run(command: list[str], timeout: int = 120) -> None:
        try:
            result = subprocess.run(
                command,
                check=False,
                capture_output=True,
                timeout=timeout,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise MediaToolError("media_tool_failed") from exc
        if result.returncode != 0:
            raise MediaToolError("media_tool_failed")

    def normalize_image(self, source: Path, destination: Path) -> None:
        self._run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(source),
                "-frames:v",
                "1",
                "-vf",
                "scale=1024:1024:force_original_aspect_ratio=decrease",
                "-q:v",
                "3",
                str(destination),
            ],
            timeout=60,
        )

    def probe(self, video: Path) -> dict:
        try:
            result = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration:stream=codec_type",
                    "-of",
                    "json",
                    str(video),
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise MediaToolError("media_probe_failed") from exc
        if result.returncode != 0:
            raise MediaToolError("media_probe_failed")
        try:
            payload = json.loads(result.stdout)
            duration_ms = int(float(payload["format"]["duration"]) * 1000)
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            raise MediaToolError("media_probe_failed") from exc
        if duration_ms <= 0:
            raise MediaToolError("media_probe_failed")
        streams = payload.get("streams") or []
        return {
            "duration_ms": duration_ms,
            "has_audio": any(stream.get("codec_type") == "audio" for stream in streams),
        }

    def extract_frames(
        self, video: Path, timestamps_ms: list[int], output_dir: Path
    ) -> dict:
        frames: list[dict] = []
        errors: list[dict] = []
        output_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        for index, timestamp_ms in enumerate(timestamps_ms):
            destination = output_dir / f"frame-{index}.jpg"
            try:
                self._run(
                    [
                        "ffmpeg",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-y",
                        "-ss",
                        f"{timestamp_ms / 1000:.3f}",
                        "-i",
                        str(video),
                        "-frames:v",
                        "1",
                        "-vf",
                        "scale=1024:1024:force_original_aspect_ratio=decrease",
                        "-q:v",
                        "3",
                        str(destination),
                    ],
                    timeout=60,
                )
                if not destination.is_file() or destination.stat().st_size == 0:
                    raise MediaToolError("frame_empty")
                frames.append({"time_ms": timestamp_ms, "path": destination})
            except MediaToolError:
                errors.append({"time_ms": timestamp_ms, "reason": "frame_extract_failed"})
        return {"frames": frames, "errors": errors}

    def extract_audio_segments(
        self, video: Path, duration_ms: int, output_dir: Path
    ) -> dict:
        output_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        ranges, truncated = asr_segment_ranges(duration_ms)
        segments: list[dict] = []
        for index, (start_ms, end_ms) in enumerate(ranges):
            destination = output_dir / f"audio-{index}.wav"
            try:
                self._run(
                    [
                        "ffmpeg",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-y",
                        "-ss",
                        f"{start_ms / 1000:.3f}",
                        "-t",
                        f"{(end_ms - start_ms) / 1000:.3f}",
                        "-i",
                        str(video),
                        "-vn",
                        "-ac",
                        "1",
                        "-ar",
                        "16000",
                        "-c:a",
                        "pcm_s16le",
                        str(destination),
                    ],
                    timeout=120,
                )
                segments.append(
                    {
                        "start_ms": start_ms,
                        "end_ms": end_ms,
                        "path": destination,
                        "status": "extracted",
                    }
                )
            except MediaToolError:
                segments.append(
                    {
                        "start_ms": start_ms,
                        "end_ms": end_ms,
                        "status": "unavailable",
                        "reason": "audio_extract_failed",
                    }
                )
        return {"segments": segments, "truncated": truncated}


def asr_segment_ranges(duration_ms: int) -> tuple[list[tuple[int, int]], bool]:
    ranges: list[tuple[int, int]] = []
    start = 0
    while start < duration_ms and len(ranges) < MAX_ASR_SEGMENTS:
        end = min(start + ASR_SEGMENT_MS, duration_ms)
        ranges.append((start, end))
        if end >= duration_ms:
            break
        start = end - ASR_OVERLAP_MS
    truncated = bool(ranges and ranges[-1][1] < duration_ms)
    return ranges, truncated


def video_frame_timestamps(duration_ms: int) -> list[int]:
    last = max(0, duration_ms - VIDEO_FRAME_END_MARGIN_MS)
    if duration_ms <= 1_000:
        candidates = [0, max(0, duration_ms // 2), last]
    else:
        candidates = [0, last]
        for index in range(1, 5):
            candidates.append(round(duration_ms * index / 5))
    result: list[int] = []
    for value in candidates:
        bounded = min(max(0, int(value)), max(0, duration_ms - 1))
        if bounded not in result:
            result.append(bounded)
    return sorted(result)[:MAX_VIDEO_FRAMES]


def build_vision_payload(image_bytes: bytes, media_type: str = "image/jpeg") -> dict:
    """外部 Vision 请求只包含固定提示词和公开媒体的规范化图片。"""
    if media_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise ValueError("Vision 图片类型不受支持")
    encoded = base64.b64encode(image_bytes).decode("ascii")
    payload = {
        "model": VISION_MODEL,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": VISION_PROMPT},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{media_type};base64,{encoded}",
                            "detail": "low",
                        },
                    },
                ],
            }
        ],
        "response_format": {"type": "json_object"},
        "thinking": {"type": "disabled"},
        "max_tokens": MAX_PROMPT_OUTPUT_TOKENS,
        "temperature": 0,
        "stream": False,
    }
    if len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) > MAX_VISION_REQUEST_BYTES:
        raise ValueError("Vision 请求超过 48 MiB")
    return payload


VISION_FIELDS = (
    "visible_subjects",
    "visible_actions",
    "ocr_text",
    "identity_cues",
    "uncertainty",
)


def _string_list(value: object) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _parse_vision_content(
    content: object,
    *,
    request_id: str = "",
    finish_reason: str = "",
    usage: dict | None = None,
) -> dict:
    def failure(error_type: str) -> ExternalServiceError:
        return ExternalServiceError(
            error_type,
            request_id=request_id,
            finish_reason=finish_reason,
            usage=usage,
        )

    if isinstance(content, dict):
        raw = content
    elif isinstance(content, str):
        text = content.strip()
        if not text:
            raise failure("vision_empty_content")
        if text.startswith("```"):
            lines = text.splitlines()
            if len(lines) >= 2 and lines[-1].strip() == "```":
                text = "\n".join(lines[1:-1]).strip()
            if not text:
                raise failure("vision_empty_content")
        try:
            raw = json.loads(text)
        except ValueError as exc:
            raise failure("vision_invalid_json") from exc
    elif content is None:
        raise failure("vision_empty_content")
    else:
        raise failure("vision_invalid_response")
    if not isinstance(raw, dict):
        raise failure("vision_invalid_response")
    return {field: _string_list(raw.get(field)) for field in VISION_FIELDS}


class DeepSeekClient:
    """固定官方端点的最小客户端，不在请求中发送任务正文或本地身份信息。"""

    def __init__(
        self,
        api_key: str,
        session: requests.Session | None = None,
        base_url: str = DEEPSEEK_BASE_URL,
    ) -> None:
        if not api_key:
            raise ValueError("缺少 DeepSeek API 凭据")
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.session.trust_env = False
        self.session.cookies.clear()
        self.session.headers.update({"Authorization": f"Bearer {api_key}"})

    @staticmethod
    def _request_id(response: object) -> str:
        return str(getattr(response, "headers", {}).get("x-request-id") or "")

    def vision(self, image_bytes: bytes, media_type: str = "image/jpeg") -> dict:
        payload = build_vision_payload(image_bytes, media_type)
        try:
            response = self.session.post(
                f"{self.base_url}/chat/completions",
                json=payload,
                timeout=(10, 90),
            )
        except requests.RequestException as exc:
            raise ExternalServiceError("vision_network_error", retryable=True) from exc
        request_id = self._request_id(response)
        if response.status_code != 200:
            retryable = response.status_code in {408, 429, 503, 504}
            raise ExternalServiceError(
                f"vision_http_{response.status_code}",
                status_code=response.status_code,
                request_id=request_id,
                retryable=retryable,
            )
        try:
            body = response.json()
            choice = body["choices"][0]
            message = choice["message"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ExternalServiceError(
                "vision_invalid_response", request_id=request_id
            ) from exc
        response_id = str(body.get("id") or request_id)
        finish_reason = str(choice.get("finish_reason") or "")
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else None
        if finish_reason == "content_filter" or message.get("refusal"):
            raise VisionBlocked(
                "vision_content_blocked",
                request_id=response_id,
                finish_reason=finish_reason,
                usage=usage,
            )
        if finish_reason == "length":
            raise ExternalServiceError(
                "vision_output_truncated",
                request_id=response_id,
                finish_reason=finish_reason,
                usage=usage,
            )
        if finish_reason and finish_reason != "stop":
            raise ExternalServiceError(
                "vision_incomplete_response",
                request_id=response_id,
                retryable=finish_reason
                in {"insufficient_system_resource", "aborted"},
                finish_reason=finish_reason,
                usage=usage,
            )
        fields = _parse_vision_content(
            message.get("content"),
            request_id=response_id,
            finish_reason=finish_reason,
            usage=usage,
        )
        return {
            "fields": fields,
            "request_id": response_id,
            "usage": body.get("usage") or {},
        }

    def asr(self, audio_path: Path, duration_ms: int) -> dict:
        del duration_ms
        if not audio_path.is_file() or audio_path.stat().st_size > MAX_ASR_BYTES:
            raise ExternalServiceError("asr_file_limit_exceeded")
        try:
            with audio_path.open("rb") as handle:
                response = self.session.post(
                    f"{self.base_url}/v1/tools/asr",
                    files={"file": ("audio.wav", handle, "audio/wav")},
                    timeout=(10, 600),
                )
        except requests.RequestException as exc:
            raise ExternalServiceError("asr_network_error", retryable=True) from exc
        request_id = self._request_id(response)
        if response.status_code != 200:
            retryable = response.status_code in {408, 429, 503, 504}
            raise ExternalServiceError(
                f"asr_http_{response.status_code}",
                status_code=response.status_code,
                request_id=request_id,
                retryable=retryable,
            )
        try:
            body = response.json()
            duration = int(body["duration_ms"])
            text = str(body["text"])
        except (ValueError, KeyError, TypeError) as exc:
            raise ExternalServiceError(
                "asr_invalid_response", request_id=request_id
            ) from exc
        return {
            "request_id": str(body.get("request_id") or request_id),
            "text": text,
            "duration_ms": duration,
            "speaker": "unknown",
        }


class ReviewRunner:
    """协调临时下载、媒体工具、外部客户端与预算账本。"""

    def __init__(
        self,
        *,
        downloader: object,
        media_tools: object,
        api_client: object | None,
        ledger: BudgetLedger,
        daily_limit_cny: Decimal = DEFAULT_DAILY_BUDGET_CNY,
        clock: Callable[[], datetime] = _shanghai_now,
        temp_parent: str | Path | None = None,
    ) -> None:
        self.downloader = downloader
        self.media_tools = media_tools
        self.api_client = api_client
        self.ledger = ledger
        self.daily_limit_cny = daily_limit_cny
        self.clock = clock
        self.temp_parent = temp_parent
        self._spent = Decimal("0")
        self._calls = 0

    def _limitation(self, evidence: dict, value: str) -> None:
        if value not in evidence["limitations"]:
            evidence["limitations"].append(value)

    def _reserve(self, kind: str, estimate: Decimal) -> tuple[str | None, str]:
        day = _day(self.clock)
        try:
            return (
                self.ledger.reserve(day, kind, estimate, self.daily_limit_cny),
                "",
            )
        except BudgetLimitReached:
            return None, "daily_budget_limit_reached"

    def _settle(self, reservation_id: str, actual: Decimal) -> None:
        self.ledger.settle(reservation_id, actual)
        self._spent += _micro(actual)
        self._calls += 1

    def _vision(
        self,
        *,
        image_path: Path,
        modality: str,
        frame_ms: int,
        evidence: dict,
        observations: list[dict],
    ) -> dict:
        if self.api_client is None:
            self._limitation(evidence, "paid_api_not_enabled")
            return {"status": "unavailable", "reason": "paid_api_not_enabled"}
        try:
            image_bytes = image_path.read_bytes()
            if len(image_bytes) > MAX_IMAGE_BYTES:
                return {"status": "unavailable", "reason": "image_too_large"}
        except OSError:
            return {"status": "unavailable", "reason": "normalized_image_unavailable"}

        reservation_id, budget_error = self._reserve(
            "vision", VISION_RESERVATION_CNY
        )
        if reservation_id is None:
            self._limitation(evidence, budget_error)
            return {"status": "budget_limit_reached", "reason": budget_error}
        try:
            result = self.api_client.vision(image_bytes, "image/jpeg")
        except VisionBlocked as exc:
            self._settle(reservation_id, VISION_RESERVATION_CNY)
            self._limitation(evidence, "vision_content_blocked")
            return {
                "status": "blocked",
                "reason": exc.error_type,
                "request_id": exc.request_id,
            }
        except ExternalServiceError as exc:
            # 响应带回完整用量时按实际结算；否则保留整笔预留，避免低估。
            actual = (
                vision_cost_cny(exc.usage, self.clock())
                if exc.usage
                else VISION_RESERVATION_CNY
            )
            self._settle(reservation_id, actual)
            self._limitation(evidence, "vision_unavailable")
            failure = {
                "status": "unavailable",
                "reason": exc.error_type,
                "status_code": exc.status_code,
                "request_id": exc.request_id,
                "retryable": exc.retryable,
            }
            if exc.finish_reason:
                failure["finish_reason"] = exc.finish_reason
            return failure
        actual = vision_cost_cny(result.get("usage"), self.clock())
        self._settle(reservation_id, actual)
        fields = result["fields"]
        mapping = {
            "visible_subjects": "visible_subject",
            "visible_actions": "visible_action",
            "ocr_text": "ocr_text",
            "identity_cues": "identity_cue",
            "uncertainty": "uncertainty",
        }
        for field, kind in mapping.items():
            for value in fields.get(field, []):
                observations.append(
                    {
                        "kind": kind,
                        "value": value,
                        "source": "vision",
                        "modality": modality,
                        "frame_ms": frame_ms,
                        "confidence": None,
                    }
                )
        return {
            "status": "ok",
            "model": VISION_MODEL,
            "request_id": result["request_id"],
            "fields": fields,
        }

    def _image(
        self, item: dict, temp_dir: Path, evidence: dict, observations: list[dict]
    ) -> dict:
        result = dict(item)
        raw_path = temp_dir / f"image-{item['index']}.bin"
        normalized = temp_dir / f"image-{item['index']}.jpg"
        try:
            self.downloader.download(
                str(item.get("url") or item.get("source_url") or ""),
                raw_path,
                MAX_IMAGE_BYTES,
            )
            self.media_tools.normalize_image(raw_path, normalized)
            if not normalized.is_file() or normalized.stat().st_size == 0:
                raise MediaToolError("image_normalize_failed")
        except (DownloadError, MediaToolError) as exc:
            result.update({"status": "unavailable", "reason": str(exc)})
            self._limitation(evidence, f"image_{str(exc)}")
            return result
        vision = self._vision(
            image_path=normalized,
            modality="image",
            frame_ms=0,
            evidence=evidence,
            observations=observations,
        )
        result["vision"] = vision
        status = vision.get("status")
        result["status"] = {
            "ok": "processed",
            "blocked": "blocked",
            "budget_limit_reached": "budget_limit_reached",
        }.get(status, "unavailable")
        return result

    def _video_asr(
        self,
        video: dict,
        probed: dict,
        temp_dir: Path,
        evidence: dict,
        observations: list[dict],
    ) -> dict:
        if not probed["has_audio"]:
            return {"status": "not_applicable", "segments": []}
        if self.api_client is None:
            self._limitation(evidence, "paid_api_not_enabled")
            return {
                "status": "unavailable",
                "reason": "paid_api_not_enabled",
                "segments": [],
            }
        extracted = self.media_tools.extract_audio_segments(
            video["path"], probed["duration_ms"], temp_dir / "audio"
        )
        if extracted.get("truncated"):
            self._limitation(evidence, "asr_truncated_after_three_segments")
        segments: list[dict] = []
        statuses: list[str] = []
        for raw_segment in extracted["segments"]:
            segment = {
                "start_ms": raw_segment["start_ms"],
                "end_ms": raw_segment["end_ms"],
                "status": raw_segment["status"],
                "speaker": "unknown",
            }
            audio_path = raw_segment.get("path")
            if raw_segment["status"] != "extracted" or not isinstance(audio_path, Path):
                segment["reason"] = raw_segment.get("reason") or "audio_unavailable"
                segments.append(segment)
                statuses.append("unavailable")
                continue
            if not audio_path.is_file() or audio_path.stat().st_size > MAX_ASR_BYTES:
                segment.update(
                    {"status": "unavailable", "reason": "asr_file_limit_exceeded"}
                )
                segments.append(segment)
                statuses.append("unavailable")
                continue
            estimate = asr_reservation_cny(
                raw_segment["end_ms"] - raw_segment["start_ms"]
            )
            reservation_id, budget_error = self._reserve("asr", estimate)
            if reservation_id is None:
                segment.update(
                    {"status": "budget_limit_reached", "reason": budget_error}
                )
                segments.append(segment)
                statuses.append("budget_limit_reached")
                self._limitation(evidence, budget_error)
                continue
            try:
                response = self.api_client.asr(
                    audio_path,
                    raw_segment["end_ms"] - raw_segment["start_ms"],
                )
            except ExternalServiceError as exc:
                self._settle(reservation_id, estimate)
                segment.update(
                    {
                        "status": "unavailable",
                        "reason": exc.error_type,
                        "request_id": exc.request_id,
                        "retryable": exc.retryable,
                    }
                )
                segments.append(segment)
                statuses.append("unavailable")
                self._limitation(evidence, "asr_unavailable")
                continue
            actual = asr_reservation_cny(int(response.get("duration_ms") or 0))
            self._settle(reservation_id, actual)
            segment.update(
                {
                    "status": "ok",
                    "request_id": response["request_id"],
                    "text": response["text"],
                    "duration_ms": response["duration_ms"],
                    "speaker": "unknown",
                }
            )
            segments.append(segment)
            statuses.append("ok")
            if response["text"].strip():
                observations.append(
                    {
                        "kind": "anonymous_transcript",
                        "value": response["text"],
                        "source": "asr",
                        "modality": "audio",
                        "start_ms": raw_segment["start_ms"],
                        "end_ms": raw_segment["end_ms"],
                        "speaker": "unknown",
                        "confidence": None,
                    }
                )
        if statuses and all(status == "ok" for status in statuses):
            status = "ok"
        elif "ok" in statuses:
            status = "partial"
        elif "budget_limit_reached" in statuses:
            status = "budget_limit_reached"
        else:
            status = "unavailable"
        return {"status": status, "segments": segments}

    def _video(
        self, item: dict, temp_dir: Path, evidence: dict, observations: list[dict]
    ) -> dict:
        result = dict(item)
        result["frames"] = []
        result["asr"] = {"status": "not_processed", "segments": []}
        video_path = temp_dir / f"video-{item['index']}.bin"
        try:
            self.downloader.download(
                str(item.get("url") or item.get("source_url") or ""),
                video_path,
                MAX_VIDEO_BYTES,
            )
            probed = self.media_tools.probe(video_path)
        except (DownloadError, MediaToolError) as exc:
            result.update({"status": "unavailable", "reason": str(exc)})
            self._limitation(evidence, f"video_{str(exc)}")
            return result

        result["duration_ms"] = probed["duration_ms"]
        timestamps = video_frame_timestamps(probed["duration_ms"])
        if self.api_client is None:
            for timestamp in timestamps:
                result["frames"].append(
                    {
                        "time_ms": timestamp,
                        "vision": {
                            "status": "unavailable",
                            "reason": "paid_api_not_enabled",
                        },
                    }
                )
            self._limitation(evidence, "paid_api_not_enabled")
        else:
            extracted = self.media_tools.extract_frames(
                video_path, timestamps, temp_dir / "frames"
            )
            by_time = {frame["time_ms"]: frame["path"] for frame in extracted["frames"]}
            for error in extracted["errors"]:
                result["frames"].append(
                    {
                        "time_ms": error["time_ms"],
                        "vision": {
                            "status": "unavailable",
                            "reason": error["reason"],
                        },
                    }
                )
            for timestamp in timestamps:
                if timestamp not in by_time:
                    continue
                vision = self._vision(
                    image_path=by_time[timestamp],
                    modality="video",
                    frame_ms=timestamp,
                    evidence=evidence,
                    observations=observations,
                )
                result["frames"].append({"time_ms": timestamp, "vision": vision})
            result["frames"].sort(key=lambda frame: frame["time_ms"])

        result["asr"] = self._video_asr(
            {"path": video_path},
            probed,
            temp_dir,
            evidence,
            observations,
        )
        statuses = [frame["vision"].get("status") for frame in result["frames"]]
        asr_status = result["asr"].get("status")
        if asr_status != "not_applicable":
            statuses.append("ok" if asr_status == "ok" else asr_status)
        ok_count = sum(
            1
            for status in statuses
            if status == "ok" or status == "not_applicable"
        )
        if statuses and ok_count == len(statuses):
            result["status"] = "processed"
        elif any(status == "ok" for status in statuses):
            result["status"] = "partial"
        elif "budget_limit_reached" in statuses:
            result["status"] = "budget_limit_reached"
        elif "blocked" in statuses:
            result["status"] = "blocked"
        else:
            result["status"] = "unavailable"
        return result

    def run(self, task: dict, output_path: str | Path) -> dict:
        temporary = Path(tempfile.mkdtemp(prefix="media-review-", dir=self.temp_parent))
        evidence = {
            "schema_version": EVIDENCE_SCHEMA,
            "post_id": task["post_id"],
            "candidate_keys": list(task.get("candidate_keys") or []),
            "generated_at": _utc_now(),
            "media": [],
            "observations": [],
            "limitations": [
                "speaker_identity_not_available",
                "local_identity_matching_not_enabled",
            ],
            "budget": {},
            "cleanup": {},
        }
        observations = evidence["observations"]
        image_count = 0
        try:
            for item in task["media"]:
                normalized_item = dict(item)
                if item["kind"] == "image":
                    image_count += 1
                    if image_count > MAX_IMAGES_PER_POST:
                        normalized_item.update(
                            {"status": "not_processed", "reason": "image_limit_reached"}
                        )
                        evidence["media"].append(normalized_item)
                        continue
                    evidence["media"].append(
                        self._image(normalized_item, temporary, evidence, observations)
                    )
                else:
                    evidence["media"].append(
                        self._video(normalized_item, temporary, evidence, observations)
                    )
        except Exception as exc:
            self._limitation(evidence, f"review_aborted_{type(exc).__name__}")
        finally:
            try:
                shutil.rmtree(temporary)
                evidence["cleanup"] = {"status": "removed"}
            except OSError as exc:
                evidence["cleanup"] = {
                    "status": "failed",
                    "path": str(temporary),
                    "reason": type(exc).__name__,
                }
                self._limitation(evidence, "temporary_media_cleanup_failed")
        self._finish_budget(evidence)
        _without_source_urls(evidence)
        _write_json(Path(output_path), evidence)
        return evidence

    def _finish_budget(self, evidence: dict) -> None:
        day = _day(self.clock)
        state = self.ledger.state(day)
        limit_reached = (
            "daily_budget_limit_reached" in evidence["limitations"]
            or state["committed_cny"] >= self.daily_limit_cny
        )
        evidence["budget"] = {
            "limit_cny": _decimal_text(self.daily_limit_cny),
            "status": "limit_reached" if limit_reached else "ok",
            "estimated_cny": _decimal_text(self._spent),
            "calls": self._calls,
            "day": day,
        }


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="独立多模态取证；默认离线，不调用 DeepSeek，不接每日入口。"
    )
    commands = parser.add_subparsers(dest="command", required=True)

    inspect_parser = commands.add_parser("inspect", help="只读列出本地取证任务和费用预览")
    inspect_source = inspect_parser.add_mutually_exclusive_group(required=True)
    inspect_source.add_argument("--post-id")
    inspect_source.add_argument("--task-file")
    inspect_parser.add_argument("--db", default="data/weibo.db")
    inspect_parser.add_argument("--output")

    evidence_parser = commands.add_parser("evidence", help="生成文本证据 JSON")
    evidence_source = evidence_parser.add_mutually_exclusive_group(required=True)
    evidence_source.add_argument("--post-id")
    evidence_source.add_argument("--task-file")
    evidence_parser.add_argument("--db", default="data/weibo.db")
    evidence_parser.add_argument("--output", required=True)
    evidence_parser.add_argument(
        "--budget-ledger", default="private/media-review-budget.jsonl"
    )
    evidence_parser.add_argument(
        "--daily-budget-cny", default=str(DEFAULT_DAILY_BUDGET_CNY)
    )
    evidence_parser.add_argument(
        "--allow-media-download",
        action="store_true",
        help="允许从新浪图床或微博 CDN 下载公开媒体；默认关闭",
    )
    evidence_parser.add_argument(
        "--allow-paid-api",
        action="store_true",
        help="允许使用 DEEPSEEK_API_KEY 发起付费请求；默认关闭",
    )
    evidence_parser.add_argument(
        "--confirm-paid-calls",
        action="store_true",
        help="确认本次可能产生 DeepSeek 费用；必须与 --allow-paid-api 同时提供",
    )
    args = parser.parse_args(argv)

    if args.command == "inspect":
        try:
            task = (
                load_task_file(args.task_file)
                if args.task_file
                else load_task_from_sqlite(args.db, args.post_id)
            )
        except (OSError, ValueError, LookupError, sqlite3.Error) as exc:
            print(f"无法检查任务：{exc}", file=sys.stderr)
            return 2
        payload = {
            "schema_version": INSPECT_SCHEMA,
            "task": {
                "post_id": task["post_id"],
                "candidate_keys": task["candidate_keys"],
                "media": [
                    {
                        "index": item["index"],
                        "kind": item["kind"],
                        "source_url_sha256": item["source_url_sha256"],
                    }
                    for item in task["media"]
                ],
            },
            "limits": {
                "images_per_post": MAX_IMAGES_PER_POST,
                "video_frames": MAX_VIDEO_FRAMES,
                "asr_segments": MAX_ASR_SEGMENTS,
                "daily_budget_cny": _decimal_text(DEFAULT_DAILY_BUDGET_CNY),
            },
            "maximum_estimated_cny": _decimal_text(estimate_task_cny(task)),
            "network_used": False,
        }
        if args.output:
            _write_json(Path(args.output), payload)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.allow_paid_api != args.confirm_paid_calls:
        parser.error("--allow-paid-api 与 --confirm-paid-calls 必须同时提供")
    if args.confirm_paid_calls and not args.allow_media_download:
        parser.error("付费取图还须同时提供 --allow-media-download")
    try:
        daily_limit = Decimal(args.daily_budget_cny)
    except InvalidOperation:
        parser.error("--daily-budget-cny 必须是数字")
    if not daily_limit.is_finite() or daily_limit <= 0:
        parser.error("--daily-budget-cny 必须大于零")
    if daily_limit > DEFAULT_DAILY_BUDGET_CNY and not args.allow_paid_api:
        parser.error("未开启付费调用时不能覆盖默认软上限")

    api_client = None
    if args.allow_paid_api:
        api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        if not api_key:
            parser.error("缺少 DEEPSEEK_API_KEY；凭据只从当前进程环境读取")
        api_client = DeepSeekClient(api_key)
    try:
        task = (
            load_task_file(args.task_file)
            if args.task_file
            else load_task_from_sqlite(args.db, args.post_id)
        )
    except (OSError, ValueError, LookupError, sqlite3.Error) as exc:
        print(f"无法加载任务：{exc}", file=sys.stderr)
        return 2
    runner = ReviewRunner(
        downloader=(
            PublicMediaDownloader()
            if args.allow_media_download
            else UnavailableDownloader()
        ),
        media_tools=MediaTools(),
        api_client=api_client,
        ledger=BudgetLedger(args.budget_ledger),
        daily_limit_cny=daily_limit,
    )
    evidence = runner.run(task, args.output)
    print(
        json.dumps(
            {
                "output": str(Path(args.output)),
                "post_id": evidence["post_id"],
                "budget": evidence["budget"],
                "cleanup": evidence["cleanup"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
