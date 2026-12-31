from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests

import config
import fetch_weibo
import store
import weibo_cookie_refresh as cookie_refresh
from weibo_cookie_refresh import (
    CookieRefreshError,
    CookieProbe,
    LoginCredentials,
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


class _Completed:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class _FakeSecurity:
    def __init__(self) -> None:
        self.token = ""
        self.calls: list[tuple[list[str], str | None]] = []

    def __call__(self, args, *, input=None, **_kwargs):
        self.calls.append((list(args), input))
        if args == ["security", "-i"]:
            line = (input or "").strip()
            self.token = line.rsplit(" ", 1)[-1]
            return _Completed()
        if args[:2] == ["security", "find-generic-password"]:
            return _Completed(0, self.token) if self.token else _Completed(44)
        if args[:2] == ["security", "delete-generic-password"]:
            if not self.token:
                return _Completed(44)
            self.token = ""
            return _Completed()
        return _Completed(1)


class _FakeLocator:
    def __init__(self, page, name: str) -> None:
        self.page = page
        self.name = name

    def click(self, **_kwargs) -> None:
        self.page.events.append(("click", self.name))

    def fill(self, value: str, **_kwargs) -> None:
        self.page.events.append(("fill", self.name, value))


class _FakePage:
    def __init__(self) -> None:
        self.events: list[tuple] = []
        self.closed = False
        self.page_text = ""
        self.waits = 0

    def goto(self, url: str, **_kwargs) -> None:
        self.events.append(("goto", url))

    def wait_for_timeout(self, _milliseconds: int) -> None:
        self.waits += 1

    def is_closed(self) -> bool:
        return self.closed

    def text_content(self, _selector: str, **_kwargs) -> str:
        return self.page_text

    def get_by_text(self, text: str, *, exact: bool = False):
        self.events.append(("text", text, exact))
        return _FakeLocator(self, text)

    def get_by_placeholder(self, text: str):
        self.events.append(("placeholder", text))
        return _FakeLocator(self, text)

    def get_by_role(self, role: str, *, name: str, exact: bool = False):
        self.events.append(("role", role, name, exact))
        return _FakeLocator(self, name)


class _FakeContext:
    def __init__(self, cookies: list[dict] | None = None) -> None:
        self.page = _FakePage()
        self.pages = [self.page]
        self.current_cookies = cookies or []
        self.cleared = 0

    def cookies(self, _urls: list[str]) -> list[dict]:
        return list(self.current_cookies)

    def clear_cookies(self) -> None:
        self.cleared += 1
        self.current_cookies = []

    def close(self) -> None:
        return None


class _FakeSyncPlaywright:
    def __enter__(self):
        return self

    def __exit__(self, _exc_type, _exc, _tb) -> bool:
        return False

    def launch(self, _profile_dir: str, **kwargs):
        self.launch_kwargs = kwargs
        return self.context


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

    def test_probe_initializes_missing_request_ledger(self) -> None:
        session = _FakeSession(
            _FakeResponse(
                200,
                {"ok": 1, "data": {"list": [{"id": "1"}]}},
            )
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(store, "DB_PATH", root / "weibo.db"), patch.object(
                store, "LEDGER_DB_PATH", root / "ledger.db"
            ), patch.object(fetch_weibo.time, "sleep"), patch.object(
                config, "RATE_MIN_SEC", 0.0
            ), patch.object(config, "RATE_MAX_SEC", 0.0):
                result = probe_cookie(
                    "SUB=secret; SUBP=passport-secret",
                    session_factory=lambda _cookie: session,
                )
                conn = store.connect_ledger()
                try:
                    count = conn.execute(
                        "SELECT COUNT(*) FROM weibo_request_ledger"
                    ).fetchone()[0]
                finally:
                    conn.close()

            self.assertTrue(result.ok)
            self.assertEqual(count, 1)


    def test_keychain_roundtrip_does_not_expose_password_in_process_args(self) -> None:
        fake_security = _FakeSecurity()
        password = "secret-pass-123"

        with patch.object(cookie_refresh, "_keychain_available", return_value=True), patch.object(
            cookie_refresh.subprocess, "run", side_effect=fake_security
        ):
            cookie_refresh.save_keychain_credentials("user@example.com", password)
            loaded = cookie_refresh.load_keychain_credentials()
            deleted = cookie_refresh.delete_keychain_credentials()

        self.assertEqual(
            loaded,
            LoginCredentials(
                mode="password",
                username="user@example.com",
                password=password,
            ),
        )
        self.assertTrue(deleted)
        save_args, save_input = fake_security.calls[0]
        self.assertEqual(save_args, ["security", "-i"])
        self.assertNotIn(password, " ".join(save_args))
        self.assertNotIn(password, save_input or "")


    def test_keychain_roundtrips_sms_phone_without_password(self) -> None:
        fake_security = _FakeSecurity()

        with patch.object(
            cookie_refresh, "_keychain_available", return_value=True
        ), patch.object(
            cookie_refresh.subprocess, "run", side_effect=fake_security
        ):
            cookie_refresh.save_keychain_credentials(
                "+86 138-0013-8000",
                mode="sms",
            )
            loaded = cookie_refresh.load_keychain_credentials()

        self.assertEqual(
            loaded,
            LoginCredentials(mode="sms", username="13800138000"),
        )
        save_args, save_input = fake_security.calls[0]
        self.assertEqual(save_args, ["security", "-i"])
        self.assertNotIn("13800138000", " ".join(save_args))
        self.assertNotIn("13800138000", save_input or "")


    def test_loads_legacy_password_keychain_payload(self) -> None:
        fake_security = _FakeSecurity()
        legacy = json.dumps(
            {"username": "user@example.com", "password": "legacy-pass"}
        ).encode("utf-8")
        fake_security.token = base64.b64encode(legacy).decode("ascii")

        with patch.object(
            cookie_refresh, "_keychain_available", return_value=True
        ), patch.object(
            cookie_refresh.subprocess, "run", side_effect=fake_security
        ):
            loaded = cookie_refresh.load_keychain_credentials()

        self.assertEqual(
            loaded,
            LoginCredentials(
                mode="password",
                username="user@example.com",
                password="legacy-pass",
            ),
        )


    def test_sms_phone_normalization_rejects_invalid_without_echoing(self) -> None:
        with self.assertRaises(CookieRefreshError) as raised:
            cookie_refresh._normalize_sms_phone("not-a-phone")

        self.assertIn("手机号格式错误", str(raised.exception))
        self.assertNotIn("not-a-phone", str(raised.exception))


    def test_keychain_invalid_payload_returns_safe_error(self) -> None:
        fake_security = _FakeSecurity()
        fake_security.token = "not-valid-base64"

        with patch.object(cookie_refresh, "_keychain_available", return_value=True), patch.object(
            cookie_refresh.subprocess, "run", side_effect=fake_security
        ):
            with self.assertRaises(CookieRefreshError) as raised:
                cookie_refresh.load_keychain_credentials()

        self.assertNotIn("not-valid-base64", str(raised.exception))


    def test_fill_login_form_uses_official_account_controls(self) -> None:
        page = _FakePage()

        cookie_refresh._fill_login_form(page, "user@example.com", "secret-pass")

        self.assertEqual(
            page.events,
            [
                ("goto", cookie_refresh.LOGIN_URL),
                ("text", "账号登录", True),
                ("click", "账号登录"),
                ("placeholder", "手机号或邮箱"),
                ("fill", "手机号或邮箱", "user@example.com"),
                ("placeholder", "密码"),
                ("fill", "密码", "secret-pass"),
                ("role", "button", "登录", True),
                ("click", "登录"),
            ],
        )


    def test_sms_login_form_requests_code_and_submits_it(self) -> None:
        page = _FakePage()

        cookie_refresh._request_sms_login_code(page, "13800138000")
        cookie_refresh._fill_sms_login_code(page, "123456")

        self.assertEqual(
            page.events,
            [
                ("goto", cookie_refresh.LOGIN_URL),
                ("text", "验证码登录", True),
                ("click", "验证码登录"),
                ("placeholder", "手机号"),
                ("fill", "手机号", "13800138000"),
                ("text", "获取验证码", True),
                ("click", "获取验证码"),
                ("placeholder", "验证码"),
                ("fill", "验证码", "123456"),
                ("role", "button", "登录/注册", True),
                ("click", "登录/注册"),
            ],
        )


    def test_read_sms_code_reprompts_without_printing_code(self) -> None:
        values = iter(["bad", "12 34 56"])
        stderr = io.StringIO()

        with contextlib.redirect_stderr(stderr):
            code = cookie_refresh._read_sms_code(
                lambda _prompt: next(values)
            )

        self.assertEqual(code, "123456")
        self.assertIn("格式错误", stderr.getvalue())
        self.assertNotIn("123456", stderr.getvalue())


    def test_wait_for_browser_cookie_pauses_for_human_verification_then_succeeds(self) -> None:
        context = _FakeContext([])
        page = context.page
        page.page_text = "请完成安全验证"
        calls = 0

        def fake_wait(_milliseconds: int) -> None:
            nonlocal calls
            calls += 1
            context.current_cookies = [
                {"name": "SUB", "value": "fresh-sub"},
                {"name": "SUBP", "value": "fresh-subp"},
            ]

        page.wait_for_timeout = fake_wait
        probe = CookieProbe(
            ok=True,
            message="Cookie 有效。",
            cookie_header="SUB=fresh-sub; SUBP=fresh-subp",
            cookie_names=("SUB", "SUBP"),
            post_count=1,
        )
        output = io.StringIO()
        with patch.object(cookie_refresh, "probe_cookie", return_value=probe):
            with contextlib.redirect_stdout(output):
                result = cookie_refresh._wait_for_browser_cookie(
                    context,
                    page,
                    timeout_seconds=5,
                    poll_ms=1,
                )

        self.assertTrue(result.ok)
        self.assertIn("请完成安全验证", page.page_text)
        self.assertIn("检测到验证码或安全验证", output.getvalue())
        self.assertIn("登录成功", output.getvalue())
        self.assertNotIn("fresh-sub", output.getvalue())


    def test_wait_for_browser_cookie_stops_on_wrong_password(self) -> None:
        context = _FakeContext([])
        context.page.page_text = "用户名或密码错误"

        with self.assertRaises(CookieRefreshError) as raised:
            cookie_refresh._wait_for_browser_cookie(
                context,
                context.page,
                timeout_seconds=5,
                poll_ms=1,
            )

        self.assertIn("用户名或密码错误", str(raised.exception))


    def test_wait_for_browser_cookie_stops_on_wrong_sms_code(self) -> None:
        context = _FakeContext([])
        context.page.page_text = "验证码错误，请重新获取验证码"

        with self.assertRaises(CookieRefreshError) as raised:
            cookie_refresh._wait_for_browser_cookie(
                context,
                context.page,
                timeout_seconds=5,
                poll_ms=1,
                failure_hint="请重新运行 renew 获取新的验证码。",
            )

        message = str(raised.exception)
        self.assertIn("验证码错误", message)
        self.assertIn("重新运行 renew", message)


    def test_keepalive_uses_fixed_profile_and_only_persists_verified_cookie(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            profile_dir = root / "profile"
            profile_dir.mkdir()
            (profile_dir / "Cookies").write_text("placeholder", encoding="utf-8")
            env_file = root / ".env"
            env_file.write_text("WEIBO_COOKIE=SUB=old; SUBP=old\n", encoding="utf-8")

            context = _FakeContext(
                [
                    {"name": "SUB", "value": "fresh-sub"},
                    {"name": "SUBP", "value": "fresh-subp"},
                ]
            )
            fake_playwright = _FakeSyncPlaywright()
            fake_playwright.context = context
            fake_playwright.chromium = SimpleNamespace(
                launch_persistent_context=fake_playwright.launch
            )
            probe = CookieProbe(
                ok=True,
                message="Cookie 有效。",
                cookie_header="SUB=fresh-sub; SUBP=fresh-subp",
                cookie_names=("SUB", "SUBP"),
                post_count=1,
            )
            output = io.StringIO()
            with patch.object(
                cookie_refresh,
                "_load_sync_playwright",
                return_value=lambda: fake_playwright,
            ), patch.object(
                cookie_refresh,
                "_resolve_browser_channel",
                return_value="msedge",
            ), patch.object(
                cookie_refresh,
                "probe_cookie",
                return_value=probe,
            ), contextlib.redirect_stdout(output):
                code = cookie_refresh.main(
                    [
                        "--env-file",
                        str(env_file),
                        "keepalive",
                        "--profile-dir",
                        str(profile_dir),
                        "--settle-seconds",
                        "0",
                    ]
                )

            self.assertEqual(code, 0)
            self.assertEqual(
                read_env_cookie(env_file),
                "SUB=fresh-sub; SUBP=fresh-subp",
            )
            self.assertEqual(os.stat(env_file).st_mode & 0o777, 0o600)
            self.assertEqual(context.page.events[0], ("goto", cookie_refresh.WEIBO_HOME_URL))
            self.assertEqual(fake_playwright.launch_kwargs, {"headless": True, "channel": "msedge"})
            self.assertNotIn("fresh-sub", output.getvalue())


    def test_keepalive_requires_existing_browser_profile(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            missing = Path(temporary) / "missing-profile"
            stderr = io.StringIO()
            with patch.object(cookie_refresh, "_load_sync_playwright") as loader:
                with contextlib.redirect_stderr(stderr):
                    code = cookie_refresh.main(
                        ["keepalive", "--profile-dir", str(missing)]
                    )

        self.assertEqual(code, 2)
        loader.assert_not_called()
        self.assertIn("固定浏览器目录不存在或为空", stderr.getvalue())


    def test_preflight_persists_valid_cookie_without_opening_browser(self) -> None:
        args = SimpleNamespace(
            env_file=Path("/tmp/.env"),
            profile_dir=Path("/tmp/profile"),
            browser_channel=None,
            settle_seconds=0,
        )
        valid = CookieProbe(
            True,
            "Cookie 有效。",
            "SUB=fresh; SUBP=fresh",
            ("SUB", "SUBP"),
            1,
        )
        with patch.object(
            cookie_refresh,
            "read_env_cookie",
            return_value="SUB=old; SUBP=old",
        ), patch.object(
            cookie_refresh, "probe_cookie", return_value=valid
        ), patch.object(
            cookie_refresh, "_keepalive_saved_profile"
        ) as keepalive, patch.object(
            cookie_refresh, "_persist_verified"
        ) as persist, patch.object(
            cookie_refresh, "load_keychain_credentials"
        ) as keychain, contextlib.redirect_stdout(
            io.StringIO()
        ), contextlib.redirect_stderr(io.StringIO()):
            code = cookie_refresh.command_preflight(args)

        self.assertEqual(code, 0)
        persist.assert_called_once_with(args.env_file, valid)
        keepalive.assert_not_called()
        keychain.assert_not_called()


    def test_preflight_renews_expired_cookie_from_fixed_profile_only(self) -> None:
        args = SimpleNamespace(
            env_file=Path("/tmp/.env"),
            profile_dir=Path("/tmp/profile"),
            browser_channel=None,
            settle_seconds=0,
        )
        invalid = CookieProbe(
            False,
            "登录态失效（ok=-100）。",
            "SUB=old; SUBP=old",
            ("SUB", "SUBP"),
        )
        valid = CookieProbe(
            True,
            "Cookie 有效。",
            "SUB=fresh; SUBP=fresh",
            ("SUB", "SUBP"),
            1,
        )
        output = io.StringIO()
        stderr = io.StringIO()
        with patch.object(
            cookie_refresh,
            "read_env_cookie",
            return_value="SUB=old; SUBP=old",
        ), patch.object(
            cookie_refresh, "probe_cookie", return_value=invalid
        ), patch.object(
            cookie_refresh, "_keepalive_saved_profile", return_value=valid
        ) as keepalive, patch.object(
            cookie_refresh, "_persist_verified"
        ) as persist, patch.object(
            cookie_refresh, "load_keychain_credentials"
        ) as keychain, patch.object(
            cookie_refresh, "_auto_login_with_sms"
        ) as sms_login, patch.object(
            cookie_refresh, "_auto_login_with_keychain"
        ) as password_login, patch.object(
            cookie_refresh, "command_browser"
        ) as browser_login, contextlib.redirect_stdout(
            output
        ), contextlib.redirect_stderr(stderr):
            code = cookie_refresh.command_preflight(args)

        self.assertEqual(code, 0)
        keepalive.assert_called_once_with(args)
        persist.assert_called_once_with(args.env_file, valid)
        keychain.assert_not_called()
        sms_login.assert_not_called()
        password_login.assert_not_called()
        browser_login.assert_not_called()
        self.assertIn("固定浏览器目录续期成功", output.getvalue())
        self.assertNotIn("fresh-sub", output.getvalue())
        self.assertNotIn("fresh-sub", stderr.getvalue())


    def test_preflight_stops_when_profile_cannot_renew_without_sms_login(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            invalid = CookieProbe(
                False,
                "登录态失效（ok=-100）。",
                "SUB=old; SUBP=old",
                ("SUB", "SUBP"),
            )
            stderr = io.StringIO()
            with patch.object(
                cookie_refresh,
                "read_env_cookie",
                return_value="SUB=old; SUBP=old",
            ), patch.object(
                cookie_refresh, "probe_cookie", return_value=invalid
            ), patch.object(
                cookie_refresh, "_keepalive_saved_profile", return_value=None
            ), patch.object(
                cookie_refresh,
                "load_keychain_credentials",
                return_value=LoginCredentials("sms", "13800138000"),
            ) as keychain, patch.object(
                cookie_refresh, "_auto_login_with_sms"
            ) as sms_login, contextlib.redirect_stdout(
                io.StringIO()
            ), contextlib.redirect_stderr(stderr):
                code = cookie_refresh.main(
                    [
                        "--env-file",
                        str(root / ".env"),
                        "preflight",
                        "--profile-dir",
                        str(root / "profile"),
                        "--settle-seconds",
                        "0",
                    ]
                )

        self.assertEqual(code, 2)
        keychain.assert_not_called()
        sms_login.assert_not_called()
        self.assertIn("固定浏览器目录没有可用登录态", stderr.getvalue())
        self.assertIn("weibo_cookie_refresh.py renew", stderr.getvalue())
        self.assertNotIn("13800138000", stderr.getvalue())


    def test_preflight_does_not_treat_network_error_as_expired_cookie(self) -> None:
        failure = CookieProbe(
            False,
            "网络请求失败：ConnectionError",
            "SUB=old; SUBP=old",
            ("SUB", "SUBP"),
        )
        stderr = io.StringIO()
        with patch.object(
            cookie_refresh,
            "read_env_cookie",
            return_value="SUB=old; SUBP=old",
        ), patch.object(
            cookie_refresh, "probe_cookie", return_value=failure
        ), patch.object(
            cookie_refresh, "_keepalive_saved_profile"
        ) as keepalive, patch.object(
            cookie_refresh, "_persist_verified"
        ) as persist, contextlib.redirect_stdout(
            io.StringIO()
        ), contextlib.redirect_stderr(stderr):
            code = cookie_refresh.main(
                [
                    "--env-file",
                    "/tmp/.env",
                    "preflight",
                    "--profile-dir",
                    "/tmp/profile",
                ]
            )

        self.assertEqual(code, 2)
        keepalive.assert_not_called()
        persist.assert_not_called()
        self.assertIn("网络请求失败", stderr.getvalue())
        self.assertIn("未尝试交互登录", stderr.getvalue())


    def test_daily_ops_entry_runs_preflight_before_daily_command(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            scripts_dir = root / "scripts"
            python_bin = root / ".venv" / "bin" / "python"
            trace_file = root / "trace.log"
            scripts_dir.mkdir(parents=True)
            python_bin.parent.mkdir(parents=True)
            source = Path(__file__).resolve().parents[1] / "scripts" / "run-daily-ops.sh"
            script = scripts_dir / "run-daily-ops.sh"
            script.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
            script.chmod(0o755)
            python_bin.write_text(
                "#!/bin/sh\n"
                'case "$1" in\n'
                "  */weibo_cookie_refresh.py)\n"
                '    printf "preflight\\n" >> "$TRACE_FILE"\n'
                '    exit "${PREFLIGHT_EXIT:-0}"\n'
                "    ;;\n"
                "  */daily_ops.py)\n"
                '    printf "daily\\n" >> "$TRACE_FILE"\n'
                "    exit 0\n"
                "    ;;\n"
                "  *) exit 9 ;;\n"
                "esac\n",
                encoding="utf-8",
            )
            python_bin.chmod(0o755)
            env = os.environ.copy()
            env["TRACE_FILE"] = str(trace_file)

            env["PREFLIGHT_EXIT"] = "0"
            success = subprocess.run(
                [str(script)],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(success.returncode, 0, success.stderr)
            self.assertEqual(
                trace_file.read_text(encoding="utf-8").splitlines(),
                ["preflight", "daily"],
            )

            trace_file.unlink()
            env["PREFLIGHT_EXIT"] = "2"
            failed = subprocess.run(
                [str(script)],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(failed.returncode, 2)
            self.assertEqual(
                trace_file.read_text(encoding="utf-8").splitlines(),
                ["preflight"],
            )


    def test_auto_login_with_sms_fills_phone_and_submits_terminal_code(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            args = SimpleNamespace(
                profile_dir=Path(temporary) / "profile",
                timeout=7,
                browser_channel=None,
            )
            context = _FakeContext()
            fake_playwright = _FakeSyncPlaywright()
            fake_playwright.context = context
            fake_playwright.chromium = SimpleNamespace(
                launch_persistent_context=fake_playwright.launch
            )
            valid = CookieProbe(
                True,
                "Cookie 有效。",
                "SUB=fresh; SUBP=fresh",
                ("SUB", "SUBP"),
                1,
            )
            output = io.StringIO()
            with patch.object(
                cookie_refresh,
                "_load_sync_playwright",
                return_value=lambda: fake_playwright,
            ), patch.object(
                cookie_refresh,
                "_resolve_browser_channel",
                return_value="msedge",
            ), patch.object(
                cookie_refresh,
                "_wait_for_browser_cookie",
                return_value=valid,
            ) as waiter, contextlib.redirect_stdout(output):
                result = cookie_refresh._auto_login_with_sms(
                    args,
                    "13800138000",
                    code_reader=lambda: " 123456 ",
                )

            self.assertIs(result, valid)
            self.assertEqual(context.cleared, 1)
            self.assertEqual(
                fake_playwright.launch_kwargs,
                {"headless": False, "channel": "msedge"},
            )
            self.assertEqual(
                context.page.events,
                [
                    ("goto", cookie_refresh.LOGIN_URL),
                    ("text", "验证码登录", True),
                    ("click", "验证码登录"),
                    ("placeholder", "手机号"),
                    ("fill", "手机号", "13800138000"),
                    ("text", "获取验证码", True),
                    ("click", "获取验证码"),
                    ("placeholder", "验证码"),
                    ("fill", "验证码", "123456"),
                    ("role", "button", "登录/注册", True),
                    ("click", "登录/注册"),
                ],
            )
            waiter.assert_called_once_with(
                context,
                context.page,
                timeout_seconds=7,
                failure_hint="请重新运行 renew 获取新的验证码。",
            )
            self.assertIn("已请求短信验证码", output.getvalue())
            self.assertNotIn("13800138000", output.getvalue())
            self.assertNotIn("123456", output.getvalue())


    def test_renew_falls_back_from_old_cookie_to_profile_then_keychain(self) -> None:
        args = SimpleNamespace(
            env_file=Path("/tmp/.env"),
            profile_dir=Path("/tmp/profile"),
            timeout=1,
            browser_channel=None,
        )
        invalid = CookieProbe(False, "登录态失效（ok=-100）。", "", ("SUB", "SUBP"))
        valid = CookieProbe(
            True,
            "Cookie 有效。",
            "SUB=fresh; SUBP=fresh",
            ("SUB", "SUBP"),
            1,
        )

        with patch.object(cookie_refresh, "read_env_cookie", return_value="SUB=old; SUBP=old"), patch.object(
            cookie_refresh, "probe_cookie", return_value=invalid
        ), patch.object(
            cookie_refresh, "_keepalive_saved_profile", return_value=None
        ), patch.object(
            cookie_refresh,
            "load_keychain_credentials",
            return_value=LoginCredentials("password", "user", "pass"),
        ), patch.object(
            cookie_refresh, "_auto_login_with_keychain", return_value=valid
        ) as auto_login, patch.object(
            cookie_refresh, "_persist_verified"
        ) as persist, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
            io.StringIO()
        ):
            code = cookie_refresh.command_renew(args)

        self.assertEqual(code, 0)
        auto_login.assert_called_once_with(args, "user", "pass")
        persist.assert_called_once_with(args.env_file, valid)


    def test_renew_dispatches_saved_sms_mode_to_sms_login(self) -> None:
        args = SimpleNamespace(
            env_file=Path("/tmp/.env"),
            profile_dir=Path("/tmp/profile"),
            timeout=1,
            browser_channel=None,
        )
        invalid = CookieProbe(False, "登录态失效（ok=-100）。", "", ("SUB", "SUBP"))
        valid = CookieProbe(
            True,
            "Cookie 有效。",
            "SUB=fresh; SUBP=fresh",
            ("SUB", "SUBP"),
            1,
        )
        with patch.object(
            cookie_refresh,
            "read_env_cookie",
            return_value="SUB=old; SUBP=old",
        ), patch.object(
            cookie_refresh, "probe_cookie", return_value=invalid
        ), patch.object(
            cookie_refresh, "_keepalive_saved_profile", return_value=None
        ), patch.object(
            cookie_refresh,
            "load_keychain_credentials",
            return_value=LoginCredentials("sms", "13800138000"),
        ), patch.object(
            cookie_refresh, "_auto_login_with_sms", return_value=valid
        ) as sms_login, patch.object(
            cookie_refresh, "_auto_login_with_keychain"
        ) as password_login, patch.object(
            cookie_refresh, "_persist_verified"
        ) as persist, contextlib.redirect_stdout(
            io.StringIO()
        ), contextlib.redirect_stderr(io.StringIO()):
            code = cookie_refresh.command_renew(args)

        self.assertEqual(code, 0)
        sms_login.assert_called_once_with(args, "13800138000")
        password_login.assert_not_called()
        persist.assert_called_once_with(args.env_file, valid)


    def test_renew_prefers_browser_profile_before_keychain(self) -> None:
        args = SimpleNamespace(
            env_file=Path("/tmp/.env"),
            profile_dir=Path("/tmp/profile"),
            timeout=1,
            browser_channel=None,
        )
        invalid = CookieProbe(False, "登录态失效（ok=-100）。", "", ("SUB", "SUBP"))
        valid = CookieProbe(
            True,
            "Cookie 有效。",
            "SUB=fresh; SUBP=fresh",
            ("SUB", "SUBP"),
            1,
        )
        with patch.object(cookie_refresh, "read_env_cookie", return_value="SUB=old; SUBP=old"), patch.object(
            cookie_refresh, "probe_cookie", return_value=invalid
        ), patch.object(
            cookie_refresh, "_keepalive_saved_profile", return_value=valid
        ), patch.object(
            cookie_refresh, "load_keychain_credentials"
        ) as load_credentials, patch.object(
            cookie_refresh, "_persist_verified"
        ) as persist, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
            io.StringIO()
        ):
            code = cookie_refresh.command_renew(args)

        self.assertEqual(code, 0)
        load_credentials.assert_not_called()
        persist.assert_called_once_with(args.env_file, valid)


    def test_credentials_set_supports_sms_mode_without_printing_phone(self) -> None:
        args = SimpleNamespace(mode="sms")
        output = io.StringIO()

        with patch("builtins.input", return_value="+86 138-0013-8000"), patch.object(
            cookie_refresh, "save_keychain_credentials"
        ) as save, contextlib.redirect_stdout(output):
            code = cookie_refresh.command_credentials_set(args)

        self.assertEqual(code, 0)
        save.assert_called_once_with("+86 138-0013-8000", mode="sms")
        self.assertIn("短信登录手机号已保存", output.getvalue())
        self.assertNotIn("13800138000", output.getvalue())


    def test_credentials_status_reports_mode_without_printing_phone(self) -> None:
        output = io.StringIO()
        with patch.object(
            cookie_refresh,
            "load_keychain_credentials",
            return_value=LoginCredentials("sms", "13800138000"),
        ), contextlib.redirect_stdout(output):
            code = cookie_refresh.command_credentials_status(
                SimpleNamespace()
            )

        self.assertEqual(code, 0)
        self.assertIn("手机短信验证码登录", output.getvalue())
        self.assertNotIn("13800138000", output.getvalue())


    def test_cli_parser_accepts_sms_credentials_mode(self) -> None:
        args = cookie_refresh.build_parser().parse_args(
            ["credentials", "set", "--mode", "sms"]
        )

        self.assertEqual(args.mode, "sms")
        self.assertIs(args.handler, cookie_refresh.command_credentials_set)


if __name__ == "__main__":
    unittest.main()
