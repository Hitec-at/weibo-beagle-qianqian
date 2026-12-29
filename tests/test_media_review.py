from __future__ import annotations

import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import media_review


class FakeDownloader:
    def __init__(self, failures: set[str] | None = None) -> None:
        self.failures = failures or set()
        self.calls: list[str] = []

    def download(self, url: str, destination: Path, max_bytes: int) -> int:
        self.calls.append(url)
        if url in self.failures:
            raise media_review.DownloadError("media_http_404")
        data = b"public-media"
        destination.write_bytes(data)
        return len(data)


class FakeTools:
    def __init__(self, *, has_audio: bool = True, abort_frames: bool = False) -> None:
        self.has_audio = has_audio
        self.abort_frames = abort_frames

    def normalize_image(self, source: Path, destination: Path) -> None:
        self.assert_public_temp(source)
        destination.write_bytes(b"normalized-jpeg")

    def probe(self, video: Path) -> dict:
        self.assert_public_temp(video)
        return {"duration_ms": 14_300, "has_audio": self.has_audio}

    def extract_frames(
        self, video: Path, timestamps_ms: list[int], output_dir: Path
    ) -> dict:
        self.assert_public_temp(video)
        if self.abort_frames:
            raise RuntimeError("unexpected-frame-failure")
        output_dir.mkdir(parents=True, exist_ok=True)
        frames = []
        for index, timestamp in enumerate(timestamps_ms):
            path = output_dir / f"frame-{index}.jpg"
            path.write_bytes(b"frame-jpeg")
            frames.append({"time_ms": timestamp, "path": path})
        return {"frames": frames, "errors": []}

    def extract_audio_segments(
        self, video: Path, duration_ms: int, output_dir: Path
    ) -> dict:
        self.assert_public_temp(video)
        output_dir.mkdir(parents=True, exist_ok=True)
        ranges, truncated = media_review.asr_segment_ranges(duration_ms)
        segments = []
        for index, (start, end) in enumerate(ranges):
            path = output_dir / f"audio-{index}.wav"
            path.write_bytes(b"wav")
            segments.append(
                {
                    "start_ms": start,
                    "end_ms": end,
                    "path": path,
                    "status": "extracted",
                }
            )
        return {"segments": segments, "truncated": truncated}

    @staticmethod
    def assert_public_temp(path: Path) -> None:
        if "media-review-" not in str(path):
            raise AssertionError("媒体工具只应接触独立临时目录")


class FakeApi:
    def __init__(self, *, blocked: bool = False) -> None:
        self.blocked = blocked
        self.vision_calls: list[bytes] = []
        self.asr_calls: list[tuple[Path, int]] = []

    def vision(self, image_bytes: bytes, media_type: str) -> dict:
        self.vision_calls.append(image_bytes)
        if self.blocked:
            raise media_review.VisionBlocked(
                "vision_content_blocked", request_id="blocked-request"
            )
        return {
            "fields": {
                "visible_subjects": ["一只狗", "一个孩子"],
                "visible_actions": ["狗躺在床上"],
                "ocr_text": ["画面文字"],
                "identity_cues": ["三色短毛中型犬"],
                "uncertainty": ["右侧被裁切"],
            },
            "request_id": f"vision-{len(self.vision_calls)}",
            "usage": {"prompt_tokens": 100_000, "completion_tokens": 100_000},
        }

    def asr(self, audio_path: Path, duration_ms: int) -> dict:
        if not audio_path.is_file():
            raise AssertionError("ASR 调用时音频临时文件应存在")
        self.asr_calls.append((audio_path, duration_ms))
        return {
            "request_id": "asr-1",
            "text": "听到一句对白",
            "duration_ms": duration_ms,
            "speaker": "unknown",
        }


class FailingVisionApi(FakeApi):
    def vision(self, image_bytes: bytes, media_type: str) -> dict:
        self.vision_calls.append(image_bytes)
        raise media_review.ExternalServiceError(
            "vision_http_503",
            status_code=503,
            request_id="vision-busy",
            retryable=True,
        )


class TruncatedVisionApi(FakeApi):
    def vision(self, image_bytes: bytes, media_type: str) -> dict:
        self.vision_calls.append(image_bytes)
        raise media_review.ExternalServiceError(
            "vision_output_truncated",
            request_id="vision-truncated",
            finish_reason="length",
            usage={"prompt_tokens": 1200, "completion_tokens": 800},
        )


class FailingAsrApi(FakeApi):
    def asr(self, audio_path: Path, duration_ms: int) -> dict:
        self.asr_calls.append((audio_path, duration_ms))
        raise media_review.ExternalServiceError(
            "asr_http_429",
            status_code=429,
            request_id="asr-busy",
            retryable=True,
        )


def _task(*media: tuple[str, str]) -> dict:
    task = {"schema_version": media_review.TASK_SCHEMA, "post_id": "p1"}
    task["candidate_keys"] = ["candidate-1"]
    task["media"] = [
        media_review._media_entry(index, kind, url)
        for index, (kind, url) in enumerate(media)
    ]
    return task


class BudgetLedgerTest(unittest.TestCase):
    def test_default_daily_soft_limit_is_five_cny(self) -> None:
        self.assertEqual(media_review.DEFAULT_DAILY_BUDGET_CNY, Decimal("5.00"))

    def test_reservations_block_new_call_and_settlement_releases_difference(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            ledger = media_review.BudgetLedger(Path(temporary) / "ledger.jsonl")
            limit = Decimal("0.03")
            first = ledger.reserve(
                "2026-12-29", "vision", Decimal("0.02"), limit
            )
            second = ledger.reserve(
                "2026-12-29", "vision", Decimal("0.01"), limit
            )
            with self.assertRaises(media_review.BudgetLimitReached):
                ledger.reserve("2026-12-29", "vision", Decimal("0.01"), limit)

            ledger.settle(first, Decimal("0.005"))
            third = ledger.reserve(
                "2026-12-29", "vision", Decimal("0.01"), limit
            )
            self.assertTrue(second)
            self.assertTrue(third)
            state = ledger.state("2026-12-29")
            self.assertEqual(state["settled_cny"], Decimal("0.005000"))
            self.assertEqual(state["reserved_cny"], Decimal("0.020000"))

    def test_interrupted_reservation_stays_charged(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            ledger = media_review.BudgetLedger(Path(temporary) / "ledger.jsonl")
            ledger.reserve(
                "2026-12-29", "vision", Decimal("5.00"), Decimal("5.00")
            )
            state = ledger.state("2026-12-29")
            self.assertEqual(state["reserved_cny"], Decimal("5.000000"))
            with self.assertRaises(media_review.BudgetLimitReached):
                ledger.reserve(
                    "2026-12-29", "vision", Decimal("0.01"), Decimal("5.00")
                )


class TaskInputTest(unittest.TestCase):
    def test_reads_images_and_direct_video_from_local_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "local.db"
            connection = sqlite3.connect(database)
            connection.execute(
                "CREATE TABLE posts (id TEXT PRIMARY KEY, pics_json TEXT, raw_json TEXT)"
            )
            raw = {
                "page_info": {
                    "object_type": "video",
                    "media_info": {
                        "stream_url": "https://f.video.weibocdn.com/demo.mp4"
                    },
                }
            }
            connection.execute(
                "INSERT INTO posts VALUES (?, ?, ?)",
                (
                    "p1",
                    json.dumps(
                        [{"url": "https://wx1.sinaimg.cn/large/demo.jpg"}]
                    ),
                    json.dumps(raw),
                ),
            )
            connection.commit()
            connection.close()

            task = media_review.load_task_from_sqlite(database, "p1")

            self.assertEqual(
                [item["kind"] for item in task["media"]], ["image", "video"]
            )
            self.assertTrue(task["media"][1]["source_url"].endswith("demo.mp4"))

    def test_public_downloader_rejects_non_weibo_host_before_network(self) -> None:
        with self.assertRaises(media_review.DownloadError):
            media_review._validate_public_media_url(
                "https://example.com/private.jpg",
                media_review.PublicMediaDownloader.ALLOWED_SUFFIXES,
            )
        media_review._validate_public_media_url(
            "https://wx1.sinaimg.cn/large/demo.jpg",
            media_review.PublicMediaDownloader.ALLOWED_SUFFIXES,
        )


class ExternalRequestTest(unittest.TestCase):
    def test_vision_payload_contains_only_fixed_prompt_and_image(self) -> None:
        payload = media_review.build_vision_payload(b"public-image")
        serialized = json.dumps(payload, ensure_ascii=False)
        for forbidden in ("xiaoyang", "qianqian", "小杨", "儿子", "女儿", "钱钱"):
            self.assertNotIn(forbidden, serialized)
        self.assertEqual(payload["thinking"], {"type": "disabled"})
        self.assertEqual(payload["response_format"], {"type": "json_object"})
        self.assertEqual(payload["max_tokens"], 2_048)
        self.assertIn("json", media_review.VISION_PROMPT)
        self.assertIn('"visible_subjects"', media_review.VISION_PROMPT)
        content = payload["messages"][0]["content"]
        self.assertEqual(content[0]["text"], media_review.VISION_PROMPT)
        self.assertTrue(content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))

    def test_vision_cost_requires_complete_usage(self) -> None:
        peak = datetime.fromisoformat("2026-12-29T10:00:00+08:00")
        self.assertEqual(
            media_review.vision_cost_cny({}, peak),
            media_review.VISION_RESERVATION_CNY,
        )
        self.assertEqual(
            media_review.vision_cost_cny({"prompt_tokens": 1000}, peak),
            media_review.VISION_RESERVATION_CNY,
        )
        self.assertEqual(
            media_review.vision_cost_cny(
                {"prompt_tokens": 0, "completion_tokens": 0}, peak
            ),
            media_review.VISION_RESERVATION_CNY,
        )
        self.assertEqual(
            media_review.vision_cost_cny(
                {"prompt_tokens": 1000, "completion_tokens": 100}, peak
            ),
            Decimal("0.002800"),
        )

    def test_vision_client_uses_non_thinking_json_mode(self) -> None:
        class Cookies:
            def clear(self) -> None:
                return None

        class Response:
            status_code = 200
            headers = {"x-request-id": "header-request"}

            @staticmethod
            def json() -> dict:
                return {
                    "id": "vision-request-1",
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {
                                "content": json.dumps(
                                    {
                                        "visible_subjects": ["一只狗"],
                                        "visible_actions": ["狗站立"],
                                        "ocr_text": [],
                                        "identity_cues": ["垂耳"],
                                        "uncertainty": [],
                                    },
                                    ensure_ascii=False,
                                )
                            },
                        }
                    ],
                    "usage": {"prompt_tokens": 1100, "completion_tokens": 120},
                }

        class Session:
            def __init__(self) -> None:
                self.headers: dict[str, str] = {}
                self.cookies = Cookies()
                self.calls: list[tuple] = []

            def post(self, url: str, **kwargs) -> Response:
                self.calls.append((url, kwargs))
                return Response()

        session = Session()
        client = media_review.DeepSeekClient("test-key", session=session)
        result = client.vision(b"public-image")

        url, kwargs = session.calls[0]
        self.assertEqual(url, "https://api.deepseek.com/chat/completions")
        self.assertEqual(kwargs["json"]["thinking"], {"type": "disabled"})
        self.assertEqual(kwargs["json"]["max_tokens"], 2_048)
        self.assertEqual(result["request_id"], "vision-request-1")
        self.assertEqual(result["fields"]["visible_subjects"], ["一只狗"])

    def test_vision_client_classifies_truncated_empty_and_invalid_output(self) -> None:
        class Cookies:
            def clear(self) -> None:
                return None

        cases = (
            ("length", '{"visible_subjects":["截断', "vision_output_truncated"),
            ("stop", "   ", "vision_empty_content"),
            ("stop", "不是 json", "vision_invalid_json"),
        )
        for finish_reason, content, expected in cases:
            with self.subTest(expected=expected):
                body = {
                    "id": f"request-{expected}",
                    "choices": [
                        {
                            "finish_reason": finish_reason,
                            "message": {"content": content},
                        }
                    ],
                    "usage": {"prompt_tokens": 1100, "completion_tokens": 1200},
                }

                class Response:
                    status_code = 200
                    headers = {"x-request-id": "header-request"}

                    @staticmethod
                    def json() -> dict:
                        return body

                class Session:
                    def __init__(self) -> None:
                        self.headers: dict[str, str] = {}
                        self.cookies = Cookies()

                    def post(self, url: str, **kwargs) -> Response:
                        del url, kwargs
                        return Response()

                client = media_review.DeepSeekClient(
                    "test-key", session=Session()
                )
                with self.assertRaises(media_review.ExternalServiceError) as caught:
                    client.vision(b"public-image")
                error = caught.exception
                self.assertEqual(error.error_type, expected)
                self.assertEqual(error.request_id, body["id"])
                self.assertEqual(error.finish_reason, finish_reason)
                self.assertEqual(error.usage, body["usage"])

    def test_asr_client_posts_only_audio_file_to_fixed_endpoint(self) -> None:
        class Cookies:
            def clear(self) -> None:
                return None

        class Response:
            status_code = 200
            headers = {"x-request-id": "header-request"}

            @staticmethod
            def json() -> dict:
                return {
                    "request_id": "asr-request",
                    "text": "对白",
                    "duration_ms": 1200,
                }

        class Session:
            def __init__(self) -> None:
                self.headers: dict[str, str] = {}
                self.cookies = Cookies()
                self.calls: list[tuple] = []

            def post(self, url: str, **kwargs) -> Response:
                self.calls.append((url, kwargs))
                return Response()

        with tempfile.TemporaryDirectory() as temporary:
            audio = Path(temporary) / "segment.wav"
            audio.write_bytes(b"fake-wave")
            session = Session()
            client = media_review.DeepSeekClient("test-key", session=session)
            result = client.asr(audio, 1200)

        url, kwargs = session.calls[0]
        self.assertEqual(url, "https://api.deepseek.com/v1/tools/asr")
        self.assertEqual(set(kwargs), {"files", "timeout"})
        self.assertEqual(set(kwargs["files"]), {"file"})
        self.assertEqual(result["speaker"], "unknown")
        self.assertNotIn("data", kwargs)
        self.assertEqual(session.headers["Authorization"], "Bearer test-key")

    def test_frame_and_audio_plan_stay_inside_documented_limits(self) -> None:
        timestamps = media_review.video_frame_timestamps(14_300)
        self.assertEqual(len(timestamps), 6)
        self.assertEqual(timestamps[0], 0)
        self.assertEqual(timestamps[-1], 13_800)
        self.assertEqual(media_review.video_frame_timestamps(43_607)[-1], 43_107)
        ranges, truncated = media_review.asr_segment_ranges(500_000)
        self.assertEqual(
            ranges,
            [(0, 110_000), (108_000, 218_000), (216_000, 326_000)],
        )
        self.assertTrue(truncated)

    def test_local_media_tools_call_ffmpeg_without_network_client(self) -> None:
        def fake_run(command: list[str], **kwargs) -> object:
            del kwargs
            Path(command[-1]).write_bytes(b"local-output")
            return type("Result", (), {"returncode": 0})()

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "public.jpg"
            source.write_bytes(b"public-image")
            normalized = root / "normalized.jpg"
            tools = media_review.MediaTools()
            with patch.object(media_review.subprocess, "run", side_effect=fake_run) as run:
                tools.normalize_image(source, normalized)
                frames = tools.extract_frames(source, [0, 1000], root / "frames")
                self.assertTrue(normalized.exists())

        self.assertEqual(run.call_count, 3)
        self.assertTrue(all(call.args[0][0] == "ffmpeg" for call in run.call_args_list))
        self.assertEqual([item["time_ms"] for item in frames["frames"]], [0, 1000])


class ReviewRunnerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.ledger = media_review.BudgetLedger(self.root / "budget.jsonl")
        self.clock = lambda: datetime.fromisoformat(
            "2026-12-29T08:00:00+08:00"
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _runner(
        self,
        api: FakeApi | None,
        *,
        downloader: FakeDownloader | None = None,
        tools: FakeTools | None = None,
        limit: Decimal = Decimal("5.00"),
    ) -> media_review.ReviewRunner:
        temp_parent = self.root / "temp"
        temp_parent.mkdir(exist_ok=True)
        return media_review.ReviewRunner(
            downloader=downloader or FakeDownloader(),
            media_tools=tools or FakeTools(),
            api_client=api,
            ledger=self.ledger,
            daily_limit_cny=limit,
            clock=self.clock,
            temp_parent=temp_parent,
        )

    def test_mock_image_video_vision_and_anonymous_asr_with_cleanup(self) -> None:
        task = _task(
            ("image", "https://wx1.sinaimg.cn/large/one.jpg"),
            ("video", "https://f.video.weibocdn.com/one.mp4"),
        )
        api = FakeApi()
        output = self.root / "evidence.json"
        evidence = self._runner(api).run(task, output)

        self.assertEqual(evidence["schema_version"], "multimodal-evidence-v1")
        self.assertEqual(
            [item["status"] for item in evidence["media"]],
            ["processed", "processed"],
        )
        self.assertEqual(len(api.vision_calls), 7)
        self.assertEqual(len(api.asr_calls), 1)
        self.assertEqual(evidence["media"][1]["asr"]["segments"][0]["speaker"], "unknown")
        transcript = next(
            item
            for item in evidence["observations"]
            if item["kind"] == "anonymous_transcript"
        )
        self.assertEqual(transcript["speaker"], "unknown")
        self.assertIn("local_identity_matching_not_enabled", evidence["limitations"])
        serialized = output.read_text(encoding="utf-8")
        for forbidden in (
            "https://wx1.sinaimg.cn",
            "xiaoyang",
            "qianqian",
            "embedding",
        ):
            self.assertNotIn(forbidden, serialized)
        self.assertTrue(
            all("source_url" not in item for item in evidence["media"])
        )
        self.assertEqual(evidence["cleanup"]["status"], "removed")
        self.assertEqual(list((self.root / "temp").iterdir()), [])
        self.assertEqual(evidence["budget"]["calls"], 8)

    def test_budget_limit_preserves_completed_image_evidence(self) -> None:
        task = _task(
            ("image", "https://wx1.sinaimg.cn/large/one.jpg"),
            ("image", "https://wx2.sinaimg.cn/large/two.jpg"),
        )
        api = FakeApi()
        evidence = self._runner(api, limit=Decimal("0.03")).run(
            task, self.root / "limited.json"
        )

        self.assertEqual(evidence["media"][0]["status"], "processed")
        self.assertEqual(evidence["media"][1]["status"], "budget_limit_reached")
        self.assertEqual(len(api.vision_calls), 1)
        self.assertEqual(evidence["budget"]["status"], "limit_reached")
        self.assertIn("daily_budget_limit_reached", evidence["limitations"])

    def test_one_failed_download_does_not_block_other_media(self) -> None:
        bad = "https://wx2.sinaimg.cn/large/two.jpg"
        task = _task(
            ("image", "https://wx1.sinaimg.cn/large/one.jpg"),
            ("image", bad),
        )
        evidence = self._runner(
            FakeApi(), downloader=FakeDownloader({bad})
        ).run(task, self.root / "degraded.json")

        self.assertEqual(evidence["media"][0]["status"], "processed")
        self.assertEqual(evidence["media"][1]["status"], "unavailable")
        self.assertEqual(evidence["media"][1]["reason"], "media_http_404")

    def test_video_without_audio_marks_asr_not_applicable(self) -> None:
        task = _task(("video", "https://f.video.weibocdn.com/mute.mp4"))
        evidence = self._runner(
            FakeApi(), tools=FakeTools(has_audio=False)
        ).run(task, self.root / "mute.json")
        self.assertEqual(evidence["media"][0]["asr"]["status"], "not_applicable")
        self.assertEqual(evidence["media"][0]["status"], "processed")

    def test_vision_refusal_is_blocked_without_inferred_content(self) -> None:
        task = _task(("image", "https://wx1.sinaimg.cn/large/blocked.jpg"))
        evidence = self._runner(FakeApi(blocked=True)).run(
            task, self.root / "blocked.json"
        )
        self.assertEqual(evidence["media"][0]["status"], "blocked")
        self.assertEqual(evidence["observations"], [])
        self.assertIn("vision_content_blocked", evidence["limitations"])

    def test_retryable_vision_failure_degrades_without_retry(self) -> None:
        task = _task(("image", "https://wx1.sinaimg.cn/large/busy.jpg"))
        api = FailingVisionApi()
        evidence = self._runner(api).run(task, self.root / "vision-busy.json")

        vision = evidence["media"][0]["vision"]
        self.assertEqual(vision["status"], "unavailable")
        self.assertEqual(vision["status_code"], 503)
        self.assertTrue(vision["retryable"])
        self.assertEqual(len(api.vision_calls), 1)
        self.assertEqual(evidence["budget"]["calls"], 1)

    def test_truncated_vision_settles_actual_usage_and_keeps_diagnostics(self) -> None:
        task = _task(("image", "https://wx1.sinaimg.cn/large/truncated.jpg"))
        evidence = self._runner(TruncatedVisionApi()).run(
            task, self.root / "vision-truncated.json"
        )

        vision = evidence["media"][0]["vision"]
        self.assertEqual(vision["status"], "unavailable")
        self.assertEqual(vision["reason"], "vision_output_truncated")
        self.assertEqual(vision["request_id"], "vision-truncated")
        self.assertEqual(vision["finish_reason"], "length")
        self.assertEqual(evidence["budget"]["calls"], 1)
        self.assertEqual(evidence["budget"]["estimated_cny"], "0.004400")
        state = self.ledger.state("2026-12-29")
        self.assertEqual(state["settled_cny"], Decimal("0.004400"))
        self.assertEqual(state["reserved_cny"], Decimal("0.000000"))

    def test_retryable_asr_failure_keeps_completed_video_frames(self) -> None:
        task = _task(("video", "https://f.video.weibocdn.com/busy.mp4"))
        api = FailingAsrApi()
        evidence = self._runner(api).run(task, self.root / "asr-busy.json")

        self.assertEqual(evidence["media"][0]["status"], "partial")
        self.assertEqual(evidence["media"][0]["asr"]["status"], "unavailable")
        self.assertEqual(
            evidence["media"][0]["asr"]["segments"][0]["reason"], "asr_http_429"
        )
        self.assertEqual(len(api.asr_calls), 1)

    def test_unexpected_failure_still_cleans_temporary_media(self) -> None:
        task = _task(("video", "https://f.video.weibocdn.com/broken.mp4"))
        evidence = self._runner(
            FakeApi(), tools=FakeTools(abort_frames=True)
        ).run(task, self.root / "aborted.json")

        self.assertEqual(evidence["cleanup"]["status"], "removed")
        self.assertEqual(list((self.root / "temp").iterdir()), [])
        self.assertIn("review_aborted_RuntimeError", evidence["limitations"])

    def test_offline_runner_never_invokes_paid_client_or_network(self) -> None:
        task = _task(("image", "https://wx1.sinaimg.cn/large/offline.jpg"))
        runner = media_review.ReviewRunner(
            downloader=media_review.UnavailableDownloader(),
            media_tools=media_review.MediaTools(),
            api_client=None,
            ledger=self.ledger,
            clock=self.clock,
            temp_parent=self.root,
        )
        evidence = runner.run(task, self.root / "offline.json")

        self.assertEqual(evidence["media"][0]["status"], "unavailable")
        self.assertEqual(evidence["media"][0]["reason"], "media_download_not_enabled")
        self.assertEqual(evidence["budget"]["calls"], 0)
        self.assertEqual(evidence["cleanup"]["status"], "removed")

    def test_cli_default_writes_offline_evidence(self) -> None:
        task_path = self.root / "task.json"
        task_path.write_text(
            json.dumps(
                {
                    "post_id": "p-cli",
                    "media": [
                        {
                            "kind": "image",
                            "url": "https://wx1.sinaimg.cn/large/offline.jpg",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        output = self.root / "cli-evidence.json"
        with contextlib.redirect_stdout(io.StringIO()):
            code = media_review.main(
                [
                    "evidence",
                    "--task-file",
                    str(task_path),
                    "--output",
                    str(output),
                    "--budget-ledger",
                    str(self.root / "cli-budget.jsonl"),
                ]
            )
        evidence = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertEqual(evidence["media"][0]["status"], "unavailable")
        self.assertEqual(evidence["budget"]["calls"], 0)


if __name__ == "__main__":
    unittest.main()
