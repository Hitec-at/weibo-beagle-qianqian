from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

import requests

from weibo_cookie_refresh import (
    CookieRefreshError,
    _cookie_header_from_playwright,
    format_cookie_header,
    parse_cookie_header,
    probe_cookie,
    read_env_cookie,
    write_env_cookie,
)


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict:
        return self._payload


class _FakeSession:
    def __init__(self, response: _FakeResponse) -> None:
        self.response = response
        self.cookies = requests.cookies.RequestsCookieJar()
        self.cookies.set("SUB", "secret")
        self.cookies.set("SUBP", "passport-secret")

    def get(self, *_args, **_kwargs) -> _FakeResponse:
        return self.response


class WeiboCookieRefreshTest(unittest.TestCase):
    def test_parses_cookie_prefix_and_keeps_last_duplicate(self) -> None:
        cookies, header = parse_cookie_header(
            "Cookie: SUB=old; SUBP=passport; XSRF-TOKEN=token; SUB=new"
        )

        self.assertEqual(cookies["SUB"], "new")
        self.assertEqual(header, "SUB=new; SUBP=passport; XSRF-TOKEN=token")

    def test_rejects_missing_auth_cookie_without_echoing_values(self) -> None:
        with self.assertRaises(CookieRefreshError) as raised:
            parse_cookie_header("SUB=secret; XSRF-TOKEN=another-secret")

        message = str(raised.exception)
        self.assertIn("SUBP", message)
        self.assertNotIn("secret", message)

    def test_rejects_multiline_cookie(self) -> None:
        with self.assertRaises(CookieRefreshError):
            parse_cookie_header("SUB=a; SUBP=b\nX=1")

    def test_formats_auth_cookies_first(self) -> None:
        self.assertEqual(
            format_cookie_header(
                {"XSRF-TOKEN": "a", "SUBP": "b", "SUB": "c"}
            ),
            "SUB=c; SUBP=b; XSRF-TOKEN=a",
        )

    def test_atomically_updates_env_and_restricts_permissions(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            env_file = Path(temporary) / ".env"
            env_file.write_text(
                "# keep\nKEEP=1\nWEIBO_COOKIE=old\nTAIL=2\n",
                encoding="utf-8",
            )

            write_env_cookie(env_file, "Cookie: X=1; SUB=new; SUBP=passport")

            text = env_file.read_text(encoding="utf-8")
            self.assertEqual(
                text,
                "# keep\nKEEP=1\nWEIBO_COOKIE=SUB=new; SUBP=passport; X=1\nTAIL=2\n",
            )
            self.assertEqual(os.stat(env_file).st_mode & 0o777, 0o600)
            self.assertEqual(
                read_env_cookie(env_file),
                "SUB=new; SUBP=passport; X=1",
            )

    def test_adds_cookie_when_env_has_no_cookie_line(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            env_file = Path(temporary) / ".env"
            env_file.write_text("KEEP=1\n", encoding="utf-8")

            write_env_cookie(env_file, "SUB=a; SUBP=b")

            self.assertEqual(
                env_file.read_text(encoding="utf-8"),
                "KEEP=1\nWEIBO_COOKIE=SUB=a; SUBP=b\n",
            )

    def test_builds_header_from_playwright_http_only_cookies(self) -> None:
        self.assertEqual(
            _cookie_header_from_playwright(
                [
                    {"name": "SUB", "value": "a", "httpOnly": True},
                    {"name": "SUBP", "value": "b", "httpOnly": True},
                    {"name": "_T_WM", "value": "c"},
                ]
            ),
            "SUB=a; SUBP=b; _T_WM=c",
        )

    def test_probe_reports_auth_failure_without_secret_values(self) -> None:
        session = _FakeSession(_FakeResponse(200, {"ok": -100, "data": {}}))

        result = probe_cookie(
            "SUB=secret; SUBP=passport-secret",
            session_factory=lambda _cookie: session,
            record_request=False,
        )

        self.assertFalse(result.ok)
        self.assertIn("ok=-100", result.message)
        self.assertNotIn("secret", result.message)

    def test_probe_reports_valid_cookie_and_post_count(self) -> None:
        session = _FakeSession(
            _FakeResponse(
                200,
                {
                    "ok": 1,
                    "data": {"list": [{"id": "1"}, {"id": "2"}]},
                },
            )
        )

        result = probe_cookie(
            "SUB=secret; SUBP=passport-secret",
            session_factory=lambda _cookie: session,
            record_request=False,
        )

        self.assertTrue(result.ok)
        self.assertEqual(result.post_count, 2)


if __name__ == "__main__":
    unittest.main()
