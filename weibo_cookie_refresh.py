"""安全更新或续期本机微博 Cookie。

Cookie 只在内存和本机 .env 间流动。命令只输出字段名、验证结果和数量，不输出
Cookie 或账号密码。
"""
from __future__ import annotations

import argparse
import getpass
import os
import re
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
LOGIN_URL = "https://weibo.com/login.php"
MYBLOG_API = "https://weibo.com/ajax/statuses/mymblog"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
AUTH_COOKIES = ("SUB", "SUBP")
AUTH_ERROR_CODES = {0, -1, -100}
ENV_COOKIE_PATTERN = re.compile(r"^(\s*WEIBO_COOKIE\s*=).*$", re.MULTILINE)


class CookieRefreshError(RuntimeError):
    """可向用户展示且不含敏感值的错误。"""


@dataclass(frozen=True)
class CookieProbe:
    ok: bool
    message: str
    cookie_header: str
    cookie_names: tuple[str, ...]
    post_count: int = 0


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

            RateLimiter(max_requests=1).wait(MYBLOG_API)
        except WeiboBlocked as exc:
            return CookieProbe(
                ok=False,
                message=str(exc),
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
            "旧 Cookie 已无法自行续期。请使用 browser 模式重新登录。",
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


def command_browser(args: argparse.Namespace) -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise CookieRefreshError(
            "缺少 Playwright。请先执行："
            " .venv/bin/python -m pip install -r requirements-cookie-refresh.txt"
        ) from exc

    profile_dir = Path(args.profile_dir).expanduser().resolve()
    profile_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(profile_dir, 0o700)
    print("将打开微博官方登录页。")
    print("你可以使用二维码、账号密码或手机验证码完成登录。")
    print("登录成功后脚本会验证并自动更新 .env；请勿关闭浏览器。")
    deadline = time.monotonic() + args.timeout
    try:
        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(
                str(profile_dir),
                headless=False,
            )
            try:
                page = context.pages[0] if context.pages else context.new_page()
                page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60_000)
                attempted_cookie = ""
                while time.monotonic() < deadline:
                    if page.is_closed():
                        raise CookieRefreshError("浏览器已关闭，未完成登录。")
                    cookies = context.cookies(["https://weibo.com/"])
                    names = {str(cookie.get("name") or "") for cookie in cookies}
                    if set(AUTH_COOKIES).issubset(names):
                        raw = _cookie_header_from_playwright(cookies)
                        if raw != attempted_cookie:
                            attempted_cookie = raw
                            result = probe_cookie(raw)
                            if result.ok:
                                print("登录成功。")
                                _print_probe(result)
                                _persist_verified(args.env_file, result)
                                return 0
                            print(f"登录态尚未生效：{result.message}")
                            if "登录态失效" in result.message:
                                print("已清除失效的旧登录态，请重新登录。")
                                context.clear_cookies()
                                page.goto(
                                    LOGIN_URL,
                                    wait_until="domcontentloaded",
                                    timeout=60_000,
                                )
                    page.wait_for_timeout(3_000)
            finally:
                context.close()
    except CookieRefreshError:
        raise
    except Exception as exc:
        raise CookieRefreshError(
            "浏览器启动失败。请确认已执行 "
            "`.venv/bin/python -m playwright install chromium`。"
            f"（{exc.__class__.__name__}）"
        ) from exc
    raise CookieRefreshError(f"等待登录超时（{args.timeout} 秒）。")


def command_renew(args: argparse.Namespace) -> int:
    try:
        raw = read_env_cookie(args.env_file)
    except CookieRefreshError:
        return command_browser(args)
    result = probe_cookie(raw)
    _print_probe(result)
    if result.ok:
        _persist_verified(args.env_file, result)
        return 0
    print("旧 Cookie 已失效，转交浏览器登录。", file=sys.stderr)
    return command_browser(args)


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
