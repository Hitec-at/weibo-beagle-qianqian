"""安全更新或续期本机微博 Cookie。

Cookie 只在内存和本机 .env 间流动。命令只输出字段名、验证结果和数量，不输出
Cookie 或账号密码。
"""
from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import requests

import config

ROOT = Path(__file__).resolve().parent
DEFAULT_ENV_FILE = ROOT / ".env"
DEFAULT_PROFILE_DIR = ROOT / ".weibo-browser-profile"
WEIBO_HOME_URL = "https://weibo.com/"
LOGIN_URL = (
    "https://passport.weibo.com/sso/signin"
    "?entry=miniblog&source=SSOLoginState"
    "&url=https%3A%2F%2Fweibo.com%2F"
)
MYBLOG_API = "https://weibo.com/ajax/statuses/mymblog"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
AUTH_COOKIES = ("SUB", "SUBP")
AUTH_ERROR_CODES = {0, -1, -100}
ENV_COOKIE_PATTERN = re.compile(r"^(\s*WEIBO_COOKIE\s*=).*$", re.MULTILINE)
KEYCHAIN_SERVICE = "weibo-beagle-qianqian.weibo-login"
KEYCHAIN_ACCOUNT = "weibo"
BROWSER_SETTLE_MS = 5_000
BROWSER_POLL_MS = 2_000
PASSWORD_LOGIN_MODE = "password"
SMS_LOGIN_MODE = "sms"
LOGIN_MODES = (PASSWORD_LOGIN_MODE, SMS_LOGIN_MODE)
VERIFICATION_MARKERS = (
    "请完成验证",
    "安全验证",
    "短信验证",
    "接收短信验证码",
    "请输入验证码",
    "身份验证",
    "动态验证码",
    "双因素",
    "操作过于频繁",
    "账号存在异常",
    "帐号存在异常",
)
LOGIN_ERROR_MARKERS = (
    "用户名或密码错误",
    "账号或密码错误",
    "帐号或密码错误",
    "密码错误",
    "验证码错误",
    "验证码不正确",
    "验证码已失效",
    "验证码过期",
    "验证码失效",
    "请重新获取验证码",
)


class CookieRefreshError(RuntimeError):
    """可向用户展示且不含敏感值的错误。"""


@dataclass(frozen=True)
class CookieProbe:
    ok: bool
    message: str
    cookie_header: str
    cookie_names: tuple[str, ...]
    post_count: int = 0


@dataclass(frozen=True)
class LoginCredentials:
    mode: str
    username: str
    password: str = ""


def parse_cookie_header(raw: str) -> tuple[OrderedDict[str, str], str]:
    """解析并去重 Cookie header；重复字段保留最后一个值。"""
    value = (raw or "").strip()
    if value.lower().startswith("cookie:"):
        value = value.split(":", 1)[1].strip()
    if "\n" in value or "\r" in value:
        raise CookieRefreshError("Cookie 必须是一行，不能包含换行。")
    if not value:
        raise CookieRefreshError("Cookie 为空。")

    cookies: OrderedDict[str, str] = OrderedDict()
    for part in value.split(";"):
        part = part.strip()
        if not part:
            continue
        name, separator, cookie_value = part.partition("=")
        name = name.strip()
        if not separator or not name:
            raise CookieRefreshError("Cookie 格式错误，应为 name=value; name=value。")
        if any(char in name for char in " \t"):
            raise CookieRefreshError("Cookie 字段名不能包含空白。")
        cookies.pop(name, None)
        cookies[name] = cookie_value.strip()

    missing = [name for name in AUTH_COOKIES if not cookies.get(name)]
    if missing:
        raise CookieRefreshError(f"Cookie 缺少关键字段：{', '.join(missing)}。")
    return cookies, format_cookie_header(cookies)


def format_cookie_header(cookies: dict[str, str]) -> str:
    """将 Cookie 映射格式化为稳定 header，关键字段优先。"""
    ordered_names = [name for name in AUTH_COOKIES if name in cookies]
    ordered_names.extend(name for name in cookies if name not in AUTH_COOKIES)
    return "; ".join(f"{name}={cookies[name]}" for name in ordered_names)


def read_env_cookie(path: Path = DEFAULT_ENV_FILE) -> str:
    if not path.exists():
        raise CookieRefreshError(f"找不到环境文件：{path}")
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        name, _, value = stripped.partition("=")
        if name.strip() == "WEIBO_COOKIE":
            return value.strip().strip('"').strip("'")
    raise CookieRefreshError("环境文件中没有 WEIBO_COOKIE。")


def write_env_cookie(path: Path, cookie_header: str) -> None:
    """原子替换 WEIBO_COOKIE，并将文件权限收紧到 0600。"""
    _, normalized = parse_cookie_header(cookie_header)
    original = path.read_text(encoding="utf-8") if path.exists() else ""
    replacement = f"WEIBO_COOKIE={normalized}"
    if ENV_COOKIE_PATTERN.search(original):
        updated = ENV_COOKIE_PATTERN.sub(lambda _: replacement, original, count=1)
    else:
        separator = "" if not original or original.endswith("\n") else "\n"
        updated = f"{original}{separator}{replacement}\n"
    if not updated.endswith("\n"):
        updated += "\n"

    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        dir=path.parent,
        text=True,
    )
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as temporary:
            temporary.write(updated)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_name, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise


def _session_from_cookie(cookie_header: str) -> requests.Session:
    cookies, _ = parse_cookie_header(cookie_header)
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Referer": f"https://weibo.com/u/{config.TARGET_UID}",
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9",
        }
    )
    session.cookies.update(requests.utils.cookiejar_from_dict(cookies))
    return session


def _cookie_header_from_jar(session: requests.Session) -> str:
    cookies = requests.utils.dict_from_cookiejar(session.cookies)
    missing = [name for name in AUTH_COOKIES if not cookies.get(name)]
    if missing:
        raise CookieRefreshError(f"刷新后 Cookie 缺少关键字段：{', '.join(missing)}。")
    return format_cookie_header(cookies)


def probe_cookie(
    cookie_header: str,
    *,
    timeout: int = 20,
    session_factory=_session_from_cookie,
    record_request: bool = True,
) -> CookieProbe:
    """访问首页接口验证 Cookie，并返回响应可能刷新后的 Cookie。"""
    normalized = parse_cookie_header(cookie_header)[1]
    session = session_factory(normalized)
    names_before = tuple(sorted(requests.utils.dict_from_cookiejar(session.cookies)))
    if record_request:
        try:
            from fetch_weibo import RateLimiter, WeiboBlocked
            import store

            store.init_db()
            RateLimiter(max_requests=1).wait(MYBLOG_API)
        except WeiboBlocked as exc:
            return CookieProbe(
                ok=False,
                message=str(exc),
                cookie_header=normalized,
                cookie_names=names_before,
            )
        except (OSError, sqlite3.Error) as exc:
            return CookieProbe(
                ok=False,
                message=f"请求账本不可用（{exc.__class__.__name__}）。",
                cookie_header=normalized,
                cookie_names=names_before,
            )
    try:
        response = session.get(
            MYBLOG_API,
            params={"uid": config.TARGET_UID, "page": 1, "feature": 0},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        return CookieProbe(
            ok=False,
            message=f"网络请求失败：{exc.__class__.__name__}",
            cookie_header=normalized,
            cookie_names=names_before,
        )

    if response.status_code != 200:
        return CookieProbe(
            ok=False,
            message=f"微博接口返回 HTTP {response.status_code}。",
            cookie_header=_safe_updated_cookie(session, normalized),
            cookie_names=tuple(
                sorted(requests.utils.dict_from_cookiejar(session.cookies))
            ),
        )
    try:
        payload = response.json()
    except ValueError:
        return CookieProbe(
            ok=False,
            message="微博接口返回了非 JSON 内容。",
            cookie_header=_safe_updated_cookie(session, normalized),
            cookie_names=tuple(
                sorted(requests.utils.dict_from_cookiejar(session.cookies))
            ),
        )

    if payload.get("ok") in AUTH_ERROR_CODES:
        return CookieProbe(
            ok=False,
            message=f"登录态失效（ok={payload.get('ok')}）。",
            cookie_header=_safe_updated_cookie(session, normalized),
            cookie_names=tuple(
                sorted(requests.utils.dict_from_cookiejar(session.cookies))
            ),
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        return CookieProbe(
            ok=False,
            message="微博接口响应缺少 data，无法确认登录态。",
            cookie_header=_safe_updated_cookie(session, normalized),
            cookie_names=tuple(
                sorted(requests.utils.dict_from_cookiejar(session.cookies))
            ),
        )
    posts = data.get("list")
    post_count = len(posts) if isinstance(posts, list) else 0
    updated = _safe_updated_cookie(session, normalized)
    return CookieProbe(
        ok=True,
        message="Cookie 有效。",
        cookie_header=updated,
        cookie_names=tuple(
            sorted(requests.utils.dict_from_cookiejar(session.cookies))
        ),
        post_count=post_count,
    )


def _safe_updated_cookie(
    session: requests.Session,
    fallback: str,
) -> str:
    try:
        return _cookie_header_from_jar(session)
    except CookieRefreshError:
        return fallback


def _print_probe(result: CookieProbe) -> None:
    state = "有效" if result.ok else "无效"
    print(f"Cookie 状态：{state}")
    print(f"字段：{', '.join(result.cookie_names) or '无'}")
    print(f"消息：{result.message}")
    if result.ok:
        print(f"首页样本数：{result.post_count}")


def _persist_verified(path: Path, result: CookieProbe) -> None:
    if not result.ok:
        raise CookieRefreshError(result.message)
    write_env_cookie(path, result.cookie_header)
    print(f"已更新：{path}")
    print(f"文件权限：{oct(path.stat().st_mode & 0o777)}")


def _keychain_available() -> bool:
    return sys.platform == "darwin" and shutil.which("security") is not None


def _normalize_sms_phone(raw: str) -> str:
    value = re.sub(r"[\s-]", "", (raw or "").strip())
    if value.startswith("+86"):
        value = value[3:]
    elif value.startswith("86") and len(value) == 13:
        value = value[2:]
    if not re.fullmatch(r"1\d{10}", value):
        raise CookieRefreshError("手机号格式错误，请输入 11 位中国大陆手机号。")
    return value


def _encode_keychain_credentials(credentials: LoginCredentials) -> str:
    payload: dict[str, str | int] = {
        "version": 1,
        "mode": credentials.mode,
        "username": credentials.username,
    }
    if credentials.mode == PASSWORD_LOGIN_MODE:
        payload["password"] = credentials.password
    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.b64encode(serialized).decode("ascii")


def save_keychain_credentials(
    username: str,
    password: str = "",
    *,
    mode: str = PASSWORD_LOGIN_MODE,
) -> None:
    """把登录凭据写入 macOS 钥匙串；密码不进入进程参数或日志。"""
    account = (username or "").strip()
    if mode not in LOGIN_MODES:
        raise CookieRefreshError("不支持的微博登录方式。")
    if mode == SMS_LOGIN_MODE:
        account = _normalize_sms_phone(account)
        credentials = LoginCredentials(mode=mode, username=account)
    else:
        if not account or not password:
            raise CookieRefreshError("微博账号和密码不能为空。")
        credentials = LoginCredentials(
            mode=mode,
            username=account,
            password=password,
        )
    if not _keychain_available():
        raise CookieRefreshError("自动保存登录凭据仅支持带 security 命令的 macOS。")
    token = _encode_keychain_credentials(credentials)
    command = (
        f"add-generic-password -U -a {KEYCHAIN_ACCOUNT} "
        f"-s {KEYCHAIN_SERVICE} -w {token}\n"
    )
    try:
        completed = subprocess.run(
            ["security", "-i"],
            input=command,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise CookieRefreshError("无法调用 macOS 钥匙串。") from exc
    if completed.returncode != 0:
        raise CookieRefreshError("无法写入 macOS 钥匙串。")


def load_keychain_credentials() -> LoginCredentials | None:
    """从 macOS 钥匙串读取登录方式和凭据；不存在时返回 None。"""
    if not _keychain_available():
        return None
    try:
        completed = subprocess.run(
            [
                "security",
                "find-generic-password",
                "-a",
                KEYCHAIN_ACCOUNT,
                "-s",
                KEYCHAIN_SERVICE,
                "-w",
            ],
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise CookieRefreshError("无法读取 macOS 钥匙串。") from exc
    if completed.returncode != 0:
        return None
    try:
        decoded = base64.b64decode(completed.stdout.strip().encode("ascii"))
        payload = json.loads(decoded.decode("utf-8"))
        if not isinstance(payload, dict):
            raise TypeError
        mode = str(payload.get("mode") or PASSWORD_LOGIN_MODE)
        username = str(payload["username"]).strip()
    except (ValueError, KeyError, TypeError) as exc:
        raise CookieRefreshError("钥匙串中的微博登录凭据格式无效。") from exc
    if mode == SMS_LOGIN_MODE:
        return LoginCredentials(
            mode=mode,
            username=_normalize_sms_phone(username),
        )
    if mode == PASSWORD_LOGIN_MODE:
        password = str(payload.get("password") or "")
        if not username or not password:
            raise CookieRefreshError("钥匙串中的微博登录凭据不完整。")
        return LoginCredentials(
            mode=mode,
            username=username,
            password=password,
        )
    raise CookieRefreshError("钥匙串中的微博登录方式不受支持。")


def delete_keychain_credentials() -> bool:
    if not _keychain_available():
        return False
    try:
        completed = subprocess.run(
            [
                "security",
                "delete-generic-password",
                "-a",
                KEYCHAIN_ACCOUNT,
                "-s",
                KEYCHAIN_SERVICE,
            ],
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise CookieRefreshError("无法访问 macOS 钥匙串。") from exc
    return completed.returncode == 0


def command_check(args: argparse.Namespace) -> int:
    result = probe_cookie(read_env_cookie(args.env_file))
    _print_probe(result)
    return 0 if result.ok else 2


def command_import(args: argparse.Namespace) -> int:
    print("请粘贴完整 Cookie。输入不会回显，也不会写入命令历史。")
    raw = getpass.getpass("Cookie: ")
    result = probe_cookie(raw)
    _print_probe(result)
    _persist_verified(args.env_file, result)
    return 0


def command_refresh(args: argparse.Namespace) -> int:
    result = probe_cookie(read_env_cookie(args.env_file))
    _print_probe(result)
    if not result.ok:
        print(
            "旧 Cookie 已无法自行续期。请使用 renew 或 browser 模式重新登录。",
            file=sys.stderr,
        )
        return 2
    _persist_verified(args.env_file, result)
    return 0


def _cookie_header_from_playwright(cookies: list[dict]) -> str:
    values: OrderedDict[str, str] = OrderedDict()
    for cookie in cookies:
        name = str(cookie.get("name") or "")
        value = str(cookie.get("value") or "")
        if name and value and name not in values:
            values[name] = value
    missing = [name for name in AUTH_COOKIES if not values.get(name)]
    if missing:
        raise CookieRefreshError(f"浏览器 Cookie 缺少关键字段：{', '.join(missing)}。")
    return format_cookie_header(values)


def _try_cookie_header_from_playwright(cookies: list[dict]) -> str:
    try:
        return _cookie_header_from_playwright(cookies)
    except CookieRefreshError:
        return ""


def _auth_cookie_signature(cookies: list[dict]) -> tuple[tuple[str, str], ...]:
    values: dict[str, str] = {}
    for cookie in cookies:
        name = str(cookie.get("name") or "")
        if name in AUTH_COOKIES:
            values[name] = str(cookie.get("value") or "")
    if not all(values.get(name) for name in AUTH_COOKIES):
        return ()
    return tuple((name, values[name]) for name in AUTH_COOKIES)


def _needs_human_verification(page_text: str) -> bool:
    return any(marker in page_text for marker in VERIFICATION_MARKERS)


def _login_error_message(page_text: str) -> str:
    for marker in LOGIN_ERROR_MARKERS:
        if marker in page_text:
            return marker
    return ""


def _safe_page_text(page) -> str:
    try:
        return str(page.text_content("body", timeout=2_000) or "")
    except Exception:
        return ""


def _load_sync_playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise CookieRefreshError(
            "缺少 Playwright。请先执行："
            " .venv/bin/python -m pip install -r requirements-cookie-refresh.txt"
        ) from exc
    return sync_playwright


def _resolve_browser_channel(configured: str | None) -> str:
    if configured is not None:
        return configured.strip()
    from_env = os.environ.get("WEIBO_BROWSER_CHANNEL", "").strip()
    if from_env:
        return from_env
    if sys.platform == "darwin":
        for channel, app_path in (
            ("chrome", "/Applications/Google Chrome.app"),
            ("msedge", "/Applications/Microsoft Edge.app"),
        ):
            if Path(app_path).exists():
                return channel
    return ""


def _launch_persistent_context(
    playwright,
    profile_dir: Path,
    *,
    headless: bool,
    channel: str,
):
    options: dict[str, object] = {"headless": headless}
    if channel:
        options["channel"] = channel
    return playwright.chromium.launch_persistent_context(
        str(profile_dir),
        **options,
    )


def _prepare_profile_dir(raw_path: Path) -> Path:
    profile_dir = Path(raw_path).expanduser().resolve()
    profile_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(profile_dir, 0o700)
    return profile_dir


def _profile_is_ready(raw_path: Path) -> Path | None:
    profile_dir = Path(raw_path).expanduser().resolve()
    if not profile_dir.is_dir():
        return None
    try:
        if next(profile_dir.iterdir(), None) is None:
            return None
    except OSError:
        return None
    return profile_dir


def _fill_login_form(page, username: str, password: str) -> None:
    page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60_000)
    page.get_by_text("账号登录", exact=True).click(timeout=15_000)
    page.get_by_placeholder("手机号或邮箱").fill(username, timeout=15_000)
    page.get_by_placeholder("密码").fill(password, timeout=15_000)
    page.get_by_role("button", name="登录", exact=True).click(timeout=15_000)


def _request_sms_login_code(page, phone: str) -> None:
    page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60_000)
    page.get_by_text("验证码登录", exact=True).click(timeout=15_000)
    page.get_by_placeholder("手机号").fill(phone, timeout=15_000)
    page.get_by_text("获取验证码", exact=True).click(timeout=15_000)


def _normalize_sms_code(raw: str) -> str:
    value = re.sub(r"\s+", "", raw or "")
    if not re.fullmatch(r"\d{4,8}", value):
        raise CookieRefreshError("短信验证码格式错误，应为 4 至 8 位数字。")
    return value


def _read_sms_code(reader=None) -> str:
    reader = reader or getpass.getpass
    while True:
        try:
            raw = reader("短信验证码（输入不回显）：")
        except EOFError as exc:
            raise CookieRefreshError("未读取到短信验证码。") from exc
        try:
            return _normalize_sms_code(raw)
        except CookieRefreshError as exc:
            print(f"{exc}请重新输入。", file=sys.stderr)


def _fill_sms_login_code(page, code: str) -> None:
    page.get_by_placeholder("验证码").fill(code, timeout=15_000)
    page.get_by_role("button", name="登录/注册", exact=True).click(timeout=15_000)


def _wait_for_browser_cookie(
    context,
    page,
    *,
    timeout_seconds: int,
    failure_hint: str = "请检查钥匙串中的账号密码。",
    poll_ms: int = BROWSER_POLL_MS,
    clear_stale_auth: bool = False,
    probe_fn=None,
    clock=time.monotonic,
) -> CookieProbe:
    probe_fn = probe_fn or probe_cookie
    deadline = clock() + max(0, timeout_seconds)
    attempted = ""
    announced = False
    while True:
        if page.is_closed():
            raise CookieRefreshError("浏览器已关闭，未完成登录。")
        cookies = context.cookies([WEIBO_HOME_URL])
        signature = _auth_cookie_signature(cookies)
        signature_text = repr(signature)
        if signature and signature_text != attempted:
            attempted = signature_text
            raw = _cookie_header_from_playwright(cookies)
            result = probe_fn(raw)
            if result.ok:
                print("登录成功。")
                _print_probe(result)
                return result
            print(f"登录态尚未生效：{result.message}")
            if clear_stale_auth and "登录态失效" in result.message:
                print("已清除失效的旧登录态，请重新登录。")
                context.clear_cookies()
                attempted = ""
                page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60_000)
        page_text = _safe_page_text(page)
        login_error = _login_error_message(page_text)
        if login_error:
            raise CookieRefreshError(f"微博登录失败：{login_error}。{failure_hint}")
        if not announced and _needs_human_verification(page_text):
            print(
                "检测到验证码或安全验证，请在打开的浏览器中完成；"
                "脚本会继续等待登录结果。",
                flush=True,
            )
            announced = True
        if clock() >= deadline:
            break
        page.wait_for_timeout(max(1, poll_ms))
    raise CookieRefreshError(f"等待浏览器登录或续期超时（{timeout_seconds} 秒）。")


def command_browser(args: argparse.Namespace) -> int:
    sync_playwright = _load_sync_playwright()
    profile_dir = _prepare_profile_dir(args.profile_dir)
    channel = _resolve_browser_channel(getattr(args, "browser_channel", None))

    print("将打开微博官方登录页。")
    print("你可以使用二维码、账号密码或手机验证码完成登录。")
    print("登录成功后脚本会验证并自动更新 .env；请勿关闭浏览器。")
    try:
        with sync_playwright() as playwright:
            context = _launch_persistent_context(
                playwright,
                profile_dir,
                headless=False,
                channel=channel,
            )
            try:
                page = context.pages[0] if context.pages else context.new_page()
                page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60_000)
                result = _wait_for_browser_cookie(
                    context,
                    page,
                    timeout_seconds=args.timeout,
                    clear_stale_auth=True,
                )
                _persist_verified(args.env_file, result)
                return 0
            finally:
                context.close()
    except CookieRefreshError:
        raise
    except Exception as exc:
        raise CookieRefreshError(
            "浏览器启动或操作失败。请确认已执行 "
            "`.venv/bin/python -m playwright install chromium`，"
            "或使用 --browser-channel 指定已安装的 Chrome/Edge。"
            f"（{exc.__class__.__name__}）"
        ) from exc


def _keepalive_saved_profile(args: argparse.Namespace) -> CookieProbe | None:
    profile_dir = _profile_is_ready(args.profile_dir)
    if profile_dir is None:
        return None
    sync_playwright = _load_sync_playwright()
    channel = _resolve_browser_channel(getattr(args, "browser_channel", None))
    settle_seconds = max(
        0.0,
        float(getattr(args, "settle_seconds", BROWSER_SETTLE_MS / 1000)),
    )
    try:
        with sync_playwright() as playwright:
            context = _launch_persistent_context(
                playwright,
                profile_dir,
                headless=not bool(getattr(args, "headed", False)),
                channel=channel,
            )
            try:
                page = context.pages[0] if context.pages else context.new_page()
                page.goto(
                    WEIBO_HOME_URL,
                    wait_until="domcontentloaded",
                    timeout=60_000,
                )
                page.wait_for_timeout(int(settle_seconds * 1000))
                cookies = context.cookies([WEIBO_HOME_URL])
                raw = _try_cookie_header_from_playwright(cookies)
                if not raw:
                    return None
                result = probe_cookie(raw)
                _print_probe(result)
                return result if result.ok else None
            finally:
                context.close()
    except CookieRefreshError:
        raise
    except Exception as exc:
        raise CookieRefreshError(
            "固定浏览器目录续期失败。请确认 Playwright 浏览器可用，"
            "或使用 --browser-channel 指定已安装的 Chrome/Edge。"
            f"（{exc.__class__.__name__}）"
        ) from exc


def command_keepalive(args: argparse.Namespace) -> int:
    if _profile_is_ready(args.profile_dir) is None:
        raise CookieRefreshError(
            "固定浏览器目录不存在或为空。请先运行 renew 或 browser 完成一次登录。"
        )
    result = _keepalive_saved_profile(args)
    if result is None:
        raise CookieRefreshError(
            "固定浏览器目录没有可用登录态。请运行 renew 自动登录或人工验证。"
        )
    _persist_verified(args.env_file, result)
    return 0


def command_preflight(args: argparse.Namespace) -> int:
    """每日运营前无交互预检；需要人工验证时直接失败。"""
    try:
        raw = read_env_cookie(args.env_file)
    except CookieRefreshError as exc:
        raw = ""
        print(f"当前环境 Cookie 不可用：{exc}", file=sys.stderr)

    if raw:
        try:
            result = probe_cookie(raw)
        except CookieRefreshError as exc:
            print(f"当前 Cookie 格式不可用：{exc}", file=sys.stderr)
        else:
            _print_probe(result)
            if result.ok:
                _persist_verified(args.env_file, result)
                return 0
            if "登录态失效" not in result.message:
                raise CookieRefreshError(
                    f"Cookie 预检未通过：{result.message} "
                    "已停止每日运营，未尝试交互登录。"
                )
            print(
                "当前 Cookie 已失效，尝试用固定浏览器目录无界面续期。",
                file=sys.stderr,
            )
    else:
        print("尝试用固定浏览器目录无界面续期。", file=sys.stderr)

    result = _keepalive_saved_profile(args)
    if result is None:
        raise CookieRefreshError(
            "固定浏览器目录没有可用登录态。请在本机运行 "
            "`.venv/bin/python weibo_cookie_refresh.py renew` 完成一次"
            "短信或浏览器验证，然后重新运行每日运营入口。"
        )
    print("固定浏览器目录续期成功。")
    _persist_verified(args.env_file, result)
    return 0


def _auto_login_with_keychain(
    args: argparse.Namespace,
    username: str,
    password: str,
) -> CookieProbe:
    sync_playwright = _load_sync_playwright()
    profile_dir = _prepare_profile_dir(args.profile_dir)
    channel = _resolve_browser_channel(getattr(args, "browser_channel", None))
    try:
        with sync_playwright() as playwright:
            context = _launch_persistent_context(
                playwright,
                profile_dir,
                headless=False,
                channel=channel,
            )
            try:
                context.clear_cookies()
                page = context.pages[0] if context.pages else context.new_page()
                _fill_login_form(page, username, password)
                return _wait_for_browser_cookie(
                    context,
                    page,
                    timeout_seconds=args.timeout,
                )
            finally:
                context.close()
    except CookieRefreshError:
        raise
    except Exception as exc:
        raise CookieRefreshError(
            "自动登录浏览器启动或操作失败。请运行 browser 模式人工登录。"
            f"（{exc.__class__.__name__}）"
        ) from exc


def _auto_login_with_sms(
    args: argparse.Namespace,
    phone: str,
    *,
    code_reader=None,
) -> CookieProbe:
    sync_playwright = _load_sync_playwright()
    profile_dir = _prepare_profile_dir(args.profile_dir)
    channel = _resolve_browser_channel(getattr(args, "browser_channel", None))
    try:
        with sync_playwright() as playwright:
            context = _launch_persistent_context(
                playwright,
                profile_dir,
                headless=False,
                channel=channel,
            )
            try:
                context.clear_cookies()
                page = context.pages[0] if context.pages else context.new_page()
                _request_sms_login_code(page, phone)
                print(
                    "已请求短信验证码。如浏览器出现安全验证，请先完成验证并按页面提示"
                    "获取验证码；随后在终端输入收到的短信验证码。",
                    flush=True,
                )
                code = _normalize_sms_code(
                    code_reader() if code_reader is not None else _read_sms_code()
                )
                _fill_sms_login_code(page, code)
                return _wait_for_browser_cookie(
                    context,
                    page,
                    timeout_seconds=args.timeout,
                    failure_hint="请重新运行 renew 获取新的验证码。",
                )
            finally:
                context.close()
    except CookieRefreshError:
        raise
    except Exception as exc:
        raise CookieRefreshError(
            "短信登录浏览器启动或操作失败。请运行 browser 模式人工登录。"
            f"（{exc.__class__.__name__}）"
        ) from exc


def command_renew(args: argparse.Namespace) -> int:
    try:
        raw = read_env_cookie(args.env_file)
    except CookieRefreshError:
        raw = ""
    if raw:
        result = probe_cookie(raw)
        _print_probe(result)
        if result.ok:
            _persist_verified(args.env_file, result)
            return 0
        print("旧 Cookie 已失效，尝试固定浏览器目录续期。", file=sys.stderr)

    result = _keepalive_saved_profile(args)
    if result is not None:
        print("固定浏览器目录续期成功。")
        _persist_verified(args.env_file, result)
        return 0

    credentials = load_keychain_credentials()
    if credentials is not None:
        if credentials.mode == SMS_LOGIN_MODE:
            print(
                "将使用 macOS 钥匙串中的手机号打开官方验证码登录页；"
                "图形验证或风控仍需在打开的浏览器内完成。"
            )
            result = _auto_login_with_sms(args, credentials.username)
        else:
            print(
                "将使用 macOS 钥匙串凭据打开官方登录页；"
                "如出现验证码或短信验证，请在浏览器内完成。"
            )
            result = _auto_login_with_keychain(
                args,
                credentials.username,
                credentials.password,
            )
        _persist_verified(args.env_file, result)
        return 0

    print("固定浏览器目录没有可用登录态，转交人工登录。", file=sys.stderr)
    return command_browser(args)


def command_credentials_set(args: argparse.Namespace) -> int:
    mode = getattr(args, "mode", PASSWORD_LOGIN_MODE)
    if mode == SMS_LOGIN_MODE:
        print("手机号只保存到 macOS 钥匙串；短信验证码不会保存，也不会回显。")
        raw_phone = input("微博绑定手机号（可带 +86）：").strip()
        save_keychain_credentials(raw_phone, mode=SMS_LOGIN_MODE)
        print("短信登录手机号已保存到 macOS 钥匙串。")
        return 0

    print("账号密码只保存到 macOS 钥匙串，不写入项目文件，也不会回显。")
    username = input("微博账号（手机号或邮箱）：").strip()
    password = getpass.getpass("微博密码：")
    save_keychain_credentials(username, password, mode=PASSWORD_LOGIN_MODE)
    print("账号密码登录凭据已保存到 macOS 钥匙串。")
    return 0


def command_credentials_status(_args: argparse.Namespace) -> int:
    credentials = load_keychain_credentials()
    if credentials is None:
        print("钥匙串凭据：未保存")
    elif credentials.mode == SMS_LOGIN_MODE:
        print("钥匙串凭据：已保存（手机短信验证码登录）")
    else:
        print("钥匙串凭据：已保存（账号密码登录）")
    return 0


def command_credentials_delete(_args: argparse.Namespace) -> int:
    if delete_keychain_credentials():
        print("已删除钥匙串中的微博登录凭据。")
        return 0
    print("钥匙串中没有微博登录凭据。")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="安全导入、检查或续期微博 Cookie",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=DEFAULT_ENV_FILE,
        help="要更新的 .env 路径",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    check = subparsers.add_parser("check", help="只验证当前 Cookie，不写文件")
    check.set_defaults(handler=command_check)

    import_cookie = subparsers.add_parser(
        "import",
        help="隐藏输入新 Cookie，验证后写入",
    )
    import_cookie.set_defaults(handler=command_import)

    refresh = subparsers.add_parser(
        "refresh",
        help="用旧 Cookie 刷新会话，仅当旧登录态仍有效",
    )
    refresh.set_defaults(handler=command_refresh)

    credentials = subparsers.add_parser(
        "credentials",
        help="管理 macOS 钥匙串中的微博登录凭据",
    )
    credential_subparsers = credentials.add_subparsers(
        dest="credentials_command",
        required=True,
    )
    credentials_set = credential_subparsers.add_parser(
        "set",
        help="交互式保存微博登录凭据到 macOS 钥匙串",
    )
    credentials_set.add_argument(
        "--mode",
        choices=LOGIN_MODES,
        default=PASSWORD_LOGIN_MODE,
        help="password 为账号密码登录，sms 为手机短信验证码登录",
    )
    credentials_set.set_defaults(handler=command_credentials_set)
    credentials_status = credential_subparsers.add_parser(
        "status",
        help="只查询是否保存了钥匙串凭据",
    )
    credentials_status.set_defaults(handler=command_credentials_status)
    credentials_delete = credential_subparsers.add_parser(
        "delete",
        help="删除钥匙串中的微博登录凭据",
    )
    credentials_delete.set_defaults(handler=command_credentials_delete)

    keepalive = subparsers.add_parser(
        "keepalive",
        help="用固定浏览器目录打开 weibo.com 并静默续期 Cookie",
    )
    keepalive.add_argument(
        "--profile-dir",
        type=Path,
        default=DEFAULT_PROFILE_DIR,
        help="保存浏览器登录状态的本地目录",
    )
    keepalive.add_argument(
        "--browser-channel",
        default=None,
        help="Chrome 渠道，例如 chrome、msedge；留空自动检测",
    )
    keepalive.add_argument(
        "--settle-seconds",
        type=float,
        default=BROWSER_SETTLE_MS / 1000,
        help="打开首页后等待网页处理会话的秒数",
    )
    keepalive.add_argument(
        "--headed",
        action="store_true",
        help="显示浏览器窗口，便于排查续期问题",
    )
    keepalive.set_defaults(handler=command_keepalive)

    preflight = subparsers.add_parser(
        "preflight",
        help="每日运营前无交互预检；必要时用固定浏览器目录静默续期",
    )
    preflight.add_argument(
        "--profile-dir",
        type=Path,
        default=DEFAULT_PROFILE_DIR,
        help="保存浏览器登录状态的本地目录",
    )
    preflight.add_argument(
        "--browser-channel",
        default=None,
        help="Chrome 渠道，例如 chrome、msedge；留空自动检测",
    )
    preflight.add_argument(
        "--settle-seconds",
        type=float,
        default=BROWSER_SETTLE_MS / 1000,
        help="打开首页后等待网页处理会话的秒数",
    )
    preflight.set_defaults(handler=command_preflight)

    for name, handler in (
        ("browser", command_browser),
        ("renew", command_renew),
    ):
        command = subparsers.add_parser(
            name,
            help=(
                "打开官方登录页，支持二维码、密码和手机验证码"
                if name == "browser"
                else "先尝试旧 Cookie，再打开浏览器登录"
            ),
        )
        command.add_argument(
            "--profile-dir",
            type=Path,
            default=DEFAULT_PROFILE_DIR,
            help="保存本次浏览器登录状态的本地目录",
        )
        command.add_argument(
            "--timeout",
            type=int,
            default=300,
            help="等待登录完成的秒数",
        )
        command.add_argument(
            "--browser-channel",
            default=None,
            help="Chrome 渠道，例如 chrome、msedge；留空自动检测",
        )
        command.set_defaults(handler=handler)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except CookieRefreshError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
