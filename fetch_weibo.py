#!/usr/bin/env python3
"""抓取 @比格钱钱 公开微博到本地 SQLite（走 weibo.com PC 端接口）。

用法：
  python fetch_weibo.py --mode probe         # 校验 Cookie，打印首条样本
  python fetch_weibo.py --mode snapshot      # 全量快照
  python fetch_weibo.py --mode incremental   # 增量（自上次检查点）
  python fetch_weibo.py --mode snapshot --resume
  python fetch_weibo.py --mode snapshot --limit 5
"""
from __future__ import annotations

import argparse
import html
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import requests

import config
import store

MYBLOG_API = "https://weibo.com/ajax/statuses/mymblog"
SHOW_API = "https://weibo.com/ajax/statuses/show"
LONGTEXT_API = "https://weibo.com/ajax/statuses/longtext"
SEARCH_API = "https://s.weibo.com/weibo"

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

BLOCK_CODES = {403, 418, 429, 432}
MAX_TRANSIENT_RETRY = 3
CST = timezone(timedelta(hours=8))

REQUEST_CATEGORIES = {
    "/ajax/statuses/mymblog": "timeline",
    "/ajax/statuses/show": "detail",
    "/ajax/statuses/longtext": "longtext",
    "/ajax/statuses/buildComments": "comments",
    "/api/container/getIndex": "search",
    "/weibo": "search",
}


class WeiboAuthError(Exception):
    """Cookie 缺失或登录态失效。"""


class WeiboBlocked(Exception):
    """被风控拦截或接口异常，应立即停止。"""


class StageBudgetExhausted(Exception):
    """当前运行达到阶段预算，但共享日额度仍可留给后续步骤。"""


class RateLimiter:
    def __init__(self, max_requests: int | None = None) -> None:
        if max_requests is not None and max_requests < 1:
            raise ValueError("max_requests 必须至少为 1")
        self.total = 0
        self.max_requests = max_requests

    def wait(self, url: str) -> None:
        if self.max_requests is not None and self.total >= self.max_requests:
            raise StageBudgetExhausted(
                f"本轮已达到阶段请求预算 {self.max_requests}，停止本阶段；"
                "共享单日额度仍可用于后续分析。"
            )
        path = urlsplit(url).path
        category = REQUEST_CATEGORIES.get(path, "other")
        request_day = datetime.now(CST).date().isoformat()
        reserved = store.reserve_weibo_request(
            request_day,
            category,
            path,
            config.DAILY_MAX_REQUESTS,
        )
        if reserved is None:
            raise WeiboBlocked(
                f"已达共享单日请求上限 {config.DAILY_MAX_REQUESTS}，停止。"
                "请明日再运行，或先查看 request-status。"
            )
        time.sleep(random.uniform(config.RATE_MIN_SEC, config.RATE_MAX_SEC))
        self.total += 1


def make_session() -> requests.Session:
    cookie = (os.environ.get("WEIBO_COOKIE") or "").strip().strip('"')
    if not cookie:
        raise WeiboAuthError("未找到 WEIBO_COOKIE，请按 docs/technical/cookie-sop.md 写入 .env。")
    s = requests.Session()
    s.headers.update(
        {
            "User-Agent": UA,
            "Referer": f"https://weibo.com/u/{config.TARGET_UID}",
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Cookie": cookie,
        }
    )
    return s


def request_json(
    session: requests.Session,
    limiter: RateLimiter,
    url: str,
    params: dict,
    max_attempts: int = MAX_TRANSIENT_RETRY,
) -> dict:
    if max_attempts < 1:
        raise ValueError("max_attempts 必须至少为 1")
    for attempt in range(1, max_attempts + 1):
        limiter.wait(url)
        try:
            resp = session.get(url, params=params, timeout=20)
        except requests.RequestException as exc:
            print(f"网络异常：{exc}", flush=True)
            if attempt == max_attempts:
                raise WeiboBlocked("网络持续异常，已停止。")
            time.sleep(60)
            continue

        code = resp.status_code
        if code in BLOCK_CODES:
            if code == 403:
                try:
                    if resp.json().get("ok") in (0, -1, -100):
                        raise WeiboAuthError("登录态失效（HTTP 403, ok=0）。请重新登录 weibo.com 后复制 Cookie。")
                except ValueError:
                    pass
            raise WeiboBlocked(f"被风控/拒绝（HTTP {code}），立即停止，请勿短间隔重试。")
        if code == 400:
            raise WeiboBlocked("接口返回 400（参数错误），已停止；请先核对请求参数，不要重试。")
        if code != 200:
            if attempt == max_attempts:
                raise WeiboBlocked(f"HTTP {code}，已停止，不继续重试。")
            print(f"HTTP {code}（第 {attempt} 次），等待 60 秒重试…", flush=True)
            time.sleep(60)
            continue
        try:
            data = resp.json()
        except ValueError:
            raise WeiboBlocked(f"返回非 JSON：{resp.text[:200]}")
        if data.get("ok") in (0, -1, -100):
            raise WeiboAuthError(f"登录态失效（ok={data.get('ok')}）。请重新登录 weibo.com 后复制 Cookie。")
        return data
    raise WeiboBlocked("请求失败，已停止。")


TAG_RE = re.compile(r"<[^>]+>")


def clean_text(text: str) -> str:
    text = TAG_RE.sub("", text or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def parse_time(created_at: str) -> int:
    if not created_at:
        return 0
    try:
        return int(datetime.strptime(created_at, "%a %b %d %H:%M:%S %z %Y").timestamp())
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime

        return int(parsedate_to_datetime(created_at).timestamp())
    except Exception:
        return 0


def is_video(mblog: dict) -> bool:
    pi = mblog.get("page_info") or {}
    if pi.get("object_type") == "video":
        return True
    if pi.get("media_info"):
        return True
    if pi.get("type") in ("video", "video_play"):
        return True
    for item in (mblog.get("mix_media_info") or {}).get("items") or []:
        data = item.get("data") or {}
        if (
            item.get("type") == "video"
            or data.get("object_type") == "video"
            or (data.get("media_info") or {}).get("stream_url")
        ):
            return True
    return False


def is_live(mblog: dict) -> bool:
    """live 图字段因接口版本而异，多候选判断；以 probe 输出核对为准。"""
    if mblog.get("is_live") or mblog.get("pic_is_live"):
        return True
    for info in (mblog.get("pic_infos") or {}).values():
        if info.get("type") == "livephoto" or info.get("live_photo"):
            return True
        for size in ("thumbnail", "bmiddle", "large", "largest", "original"):
            sub = info.get(size) or {}
            if sub.get("type") == "livephoto":
                return True
    for item in (mblog.get("mix_media_info") or {}).get("items") or []:
        data = item.get("data") or {}
        if item.get("type") != "pic":
            continue
        if data.get("type") == "livephoto":
            return True
        for size in ("thumbnail", "bmiddle", "large", "largest", "original"):
            if (data.get(size) or {}).get("type") == "livephoto":
                return True
    return False


def pics_from_pic_infos(mblog: dict) -> list[dict]:
    """解析常规 pic_infos，以及混合媒体中的图片项。"""
    pic_infos = mblog.get("pic_infos") or {}
    pics = []
    for pid in mblog.get("pic_ids") or []:
        info = pic_infos.get(pid) or {}

        def url_of(size: str):
            return (info.get(size) or {}).get("url")

        thumb = url_of("bmiddle") or url_of("wap180") or url_of("thumbnail")
        large = url_of("large") or url_of("mw2000") or url_of("original")
        if thumb or large:
            pics.append({"pid": pid, "thumb": thumb, "url": large})
    seen = {pic["pid"] for pic in pics}
    for item in (mblog.get("mix_media_info") or {}).get("items") or []:
        if item.get("type") != "pic":
            continue
        data = item.get("data") or {}
        pid = str(data.get("pic_id") or item.get("id") or "")
        thumb = (data.get("bmiddle") or data.get("thumbnail") or {}).get("url")
        large = (
            data.get("large")
            or data.get("mw2000")
            or data.get("original")
            or data.get("largest")
            or {}
        ).get("url")
        if pid not in seen and (thumb or large):
            pics.append({"pid": pid, "thumb": thumb, "url": large})
            seen.add(pid)
    return pics


def post_from_mblog(mblog: dict, pics: list[dict]) -> dict:
    mid = str(mblog.get("mid") or mblog.get("idstr") or mblog.get("id") or "")
    pid = str(mblog.get("idstr") or mblog.get("id") or mid)
    user = mblog.get("user") or {}
    text = mblog.get("text_raw") or mblog.get("text") or ""
    text_plain = clean_text(text)
    retweeted = mblog.get("retweeted_status") or {}
    retweeted_user = (retweeted.get("user") or {}).get("screen_name") or ""
    return {
        "id": pid,
        "mid": mid,
        "uid": str(user.get("id") or config.TARGET_UID),
        "screen_name": user.get("screen_name") or "",
        "created_at": mblog.get("created_at") or "",
        "ts": parse_time(mblog.get("created_at") or ""),
        "text": text,
        "text_plain": text_plain,
        "reposts_count": int(mblog.get("reposts_count") or 0),
        "comments_count": int(mblog.get("comments_count") or 0),
        "attitudes_count": int(mblog.get("attitudes_count") or 0),
        "source": mblog.get("source") or "",
        "is_longtext": 1 if mblog.get("isLongText") else 0,
        "is_video": 1 if is_video(mblog) else 0,
        "is_live": 1 if is_live(mblog) else 0,
        "has_pics": 1 if pics else 0,
        "pics_json": json.dumps(pics, ensure_ascii=False),
        "retweeted_user": retweeted_user,
        "raw_json": json.dumps(mblog, ensure_ascii=False) if config.SAVE_RAW else "",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def fetch_long_text(session: requests.Session, limiter: RateLimiter, mid: str) -> str:
    data = request_json(session, limiter, LONGTEXT_API, {"id": mid})
    return html.unescape((data.get("data") or {}).get("longTextContent") or "")


def fetch_mymblog(session: requests.Session, limiter: RateLimiter, page: int) -> tuple[list[dict], str | None]:
    data = request_json(
        session,
        limiter,
        MYBLOG_API,
        {"uid": config.TARGET_UID, "page": page, "feature": 0},
    )
    d = data.get("data") or {}
    return d.get("list") or [], d.get("since_id")


def fetch_show(session: requests.Session, limiter: RateLimiter, pid: str) -> dict:
    return request_json(session, limiter, SHOW_API, {"id": pid})


def search_mblogs(data: dict) -> list[dict]:
    """从微博搜索结果中递归提取 mblog，兼容 card_group。"""
    found: list[dict] = []
    seen: set[str] = set()

    def visit(cards: list[dict]) -> None:
        for card in cards:
            mblog = card.get("mblog")
            if isinstance(mblog, dict):
                pid = str(
                    mblog.get("idstr")
                    or mblog.get("id")
                    or mblog.get("mid")
                    or ""
                )
                if pid and pid not in seen:
                    found.append(mblog)
                    seen.add(pid)
            children = card.get("card_group")
            if isinstance(children, list):
                visit(children)

    visit((data.get("data") or {}).get("cards") or [])
    return found


def _search_card_text(fragment: str) -> str:
    fragment = re.sub(
        r'<img\b[^>]*\balt="([^"]*)"[^>]*>',
        r"\1",
        fragment or "",
        flags=re.IGNORECASE,
    )
    return clean_text(fragment)


def _search_action_count(card: str, action: str) -> int:
    match = re.search(
        rf'action-type="{re.escape(action)}"[^>]*>(.*?)</a>',
        card,
        flags=re.DOTALL,
    )
    if not match:
        return 0
    values = re.findall(r"\d+", _search_card_text(match.group(1)))
    return int(values[-1]) if values else 0


def parse_search_html(document: str) -> list[dict]:
    """解析 s.weibo.com 第 1 页搜索结果卡片。"""
    if "Sina Visitor System" in (document or ""):
        raise WeiboAuthError("微博搜索要求重新验证登录态，请更新 Cookie。")

    found: list[dict] = []
    seen: set[str] = set()
    cards = re.findall(
        r'<div\s+class="card-wrap"[^>]*\bmid="(\d+)"[^>]*>(.*?)'
        r"<!--/card-wrap-->",
        document or "",
        flags=re.DOTALL,
    )
    for mid, body in cards:
        if mid in seen:
            continue
        seen.add(mid)

        name_anchor = re.search(
            r'<a\b[^>]*\bclass="name"[^>]*>.*?</a>',
            body,
            flags=re.DOTALL,
        )
        anchor_html = name_anchor.group(0) if name_anchor else body
        uid_match = re.search(r'href="//weibo\.com/(\d+)', anchor_html)
        name_match = re.search(r'nick-name="([^"]*)"', anchor_html)

        content_match = re.search(
            r'<p\b[^>]*node-type="feed_list_content"[^>]*>(.*?)</p>',
            body,
            flags=re.DOTALL,
        )
        from_match = re.search(
            r'<div\s+class="from"[^>]*>(.*?)</div>',
            body,
            flags=re.DOTALL,
        )
        created_match = re.search(
            r"<a\b[^>]*>(.*?)</a>",
            from_match.group(1) if from_match else "",
            flags=re.DOTALL,
        )
        like_match = re.search(
            r'class="woo-like-count">([^<]+)<',
            body,
            flags=re.DOTALL,
        )

        found.append(
            {
                "id": mid,
                "idstr": mid,
                "mid": mid,
                "user": {
                    "id": uid_match.group(1) if uid_match else "",
                    "screen_name": html.unescape(name_match.group(1))
                    if name_match
                    else "",
                },
                "created_at": _search_card_text(
                    created_match.group(1) if created_match else ""
                ),
                "text_raw": _search_card_text(
                    content_match.group(1) if content_match else ""
                ),
                "reposts_count": _search_action_count(
                    body, "feed_list_forward"
                ),
                "comments_count": _search_action_count(
                    body, "feed_list_comment"
                ),
                "attitudes_count": int(
                    re.sub(r"\D", "", like_match.group(1)) or 0
                )
                if like_match
                else 0,
            }
        )
    return found


def fetch_search(
    session: requests.Session,
    limiter: RateLimiter,
    query: str,
    page: int = 1,
) -> list[dict]:
    """从 PC 搜索页取一页结果，避免移动站 Cookie 域不兼容。"""
    limiter.wait(SEARCH_API)
    try:
        resp = session.get(
            SEARCH_API,
            params={"q": query, "page": page},
            headers={
                "Accept": (
                    "text/html,application/xhtml+xml,"
                    "application/xml;q=0.9,*/*;q=0.8"
                ),
                "Referer": "https://weibo.com/",
            },
            timeout=20,
        )
    except requests.RequestException as exc:
        raise WeiboBlocked(f"微博搜索网络异常，立即停止：{exc}") from exc
    if resp.status_code in BLOCK_CODES:
        raise WeiboBlocked(
            f"微博搜索被风控/拒绝（HTTP {resp.status_code}），立即停止。"
        )
    if resp.status_code != 200:
        raise WeiboBlocked(f"微博搜索返回 HTTP {resp.status_code}，立即停止。")
    if urlsplit(resp.url).hostname != "s.weibo.com":
        raise WeiboAuthError("微博搜索被重定向到登录页，请更新 Cookie。")
    return parse_search_html(resp.text)


COMMENTS_API = "https://weibo.com/ajax/statuses/buildComments"


def fetch_comments(
    session: requests.Session,
    limiter: RateLimiter,
    post_id: str,
    max_id: int = 0,
    count: int = 20,
    max_attempts: int = MAX_TRANSIENT_RETRY,
):
    """抓取单条微博的一级评论（一页）。

    已实测字段：like_counts（点赞数）、isLikedByMblogAuthor（博主是否点赞）、
    comments（内嵌部分二级评论）、total_number（二级评论总数）。
    """
    data = request_json(
        session, limiter, COMMENTS_API,
        {
            "is_reload": 1,
            "id": post_id,
            "is_show_bulletin": 2,
            "is_mix": 0,
            "count": count,
            "uid": config.TARGET_UID,
            "flow": 0,
            "max_id": max_id,
        },
        max_attempts=max_attempts,
    )
    d = data.get("data") or []
    return d, data.get("max_id")


def pics_from_comment(c: dict) -> list[dict]:
    """从单条评论里提取图片，多候选字段兼容，避免因接口版本差异漏图。"""
    pics = []
    pic = c.get("pic")
    if isinstance(pic, dict):
        u = pic.get("url") or pic.get("large") or pic.get("bmiddle")
        if u:
            pics.append({"pid": str(c.get("id") or ""), "thumb": u, "url": u})
    for pi in (c.get("pic_infos") or {}).values():
        for size in ("bmiddle", "large", "original", "thumbnail"):
            u = (pi.get(size) or {}).get("url")
            if u:
                pics.append({"pid": str(c.get("id") or ""), "thumb": u, "url": u})
                break
    return pics


def post_id(mblog: dict) -> str:
    return str(mblog.get("idstr") or mblog.get("id") or mblog.get("mid") or "")


def _newer_id(left: str | None, right: str | None) -> str | None:
    """返回两个微博 ID 中较新的一个；非数字 ID 保留先出现值。"""
    if not left:
        return right
    if not right:
        return left
    try:
        return left if int(left) >= int(right) else right
    except (TypeError, ValueError):
        return left


INCREMENTAL_IN_PROGRESS_META = "incremental_in_progress"
INCREMENTAL_ANCHOR_PREFIX = "anchor:"


def _incremental_anchor() -> str | None:
    """返回本轮增量需要追到的位置，并保留中断阶段的原始边界。"""
    marker = store.get_meta(INCREMENTAL_IN_PROGRESS_META)
    if marker and marker.startswith(INCREMENTAL_ANCHOR_PREFIX):
        return marker[len(INCREMENTAL_ANCHOR_PREFIX):] or None
    return _newer_id(store.get_meta("last_id"), store.latest_post_id())


def _start_incremental_anchor() -> str | None:
    anchor_id = _incremental_anchor()
    marker = store.get_meta(INCREMENTAL_IN_PROGRESS_META)
    if not marker or not marker.startswith(INCREMENTAL_ANCHOR_PREFIX):
        store.set_meta(
            INCREMENTAL_IN_PROGRESS_META,
            f"{INCREMENTAL_ANCHOR_PREFIX}{anchor_id or ''}",
        )
    return anchor_id


def _finish_incremental(newest_id: str | None) -> None:
    stored_last_id = store.get_meta("last_id")
    updated_last_id = _newer_id(stored_last_id, newest_id)
    if updated_last_id != stored_last_id:
        store.set_meta("last_id", updated_last_id or "")
    store.set_meta(INCREMENTAL_IN_PROGRESS_META, "complete")


def _snapshot_resume_page() -> int:
    saved = store.get_meta("last_page")
    if saved and saved.isdigit() and int(saved) > 0:
        return int(saved)
    return 1


def _fetch_pages(
    session: requests.Session,
    limiter: RateLimiter,
    *,
    start_page: int,
    page_limit: int | None,
    anchor_id: str | None,
    stop_at_anchor: bool,
    mark_snapshot: bool,
) -> dict:
    """按从新到旧的时间线抓取一段，并只在阶段完整完成时返回可提交的锚点。"""
    page = start_page
    pages_done = 0
    newest_id: str | None = None

    while page_limit is None or pages_done < page_limit:
        posts, _ = fetch_mymblog(session, limiter, page)
        pages_done += 1
        if not posts:
            if mark_snapshot:
                store.set_meta("snapshot_complete", "1")
                store.set_meta("last_page", "0")
                print(
                    "本页无内容，历史存量已完成。后续自动运行只补最新内容。",
                    flush=True,
                )
            elif stop_at_anchor:
                print("本页无内容，最新内容抓取结束。", flush=True)
            else:
                print("本页无内容，增量抓取结束。", flush=True)
            return {
                "pages": pages_done,
                "completed": True,
                "ended_empty": True,
                "newest_id": newest_id,
            }

        stopped = False
        own_count = 0
        page_newest: str | None = None
        for mblog in posts:
            if str((mblog.get("user") or {}).get("id") or "") != config.TARGET_UID:
                continue
            pid = post_id(mblog)
            if page_newest is None:
                page_newest = pid
            if stop_at_anchor and anchor_id and pid and int(pid) <= int(anchor_id):
                print(f"已到上次位置 {anchor_id}，最新内容抓取结束。", flush=True)
                stopped = True
                break

            pics: list[dict] = []
            is_live_val = 0
            if (mblog.get("pic_num") or 0) > 0 and config.FETCH_PIC_INFO and pid:
                try:
                    shown = fetch_show(session, limiter, pid)
                    pics = pics_from_pic_infos(shown)
                    is_live_val = 1 if is_live(shown) else 0
                except (WeiboBlocked, WeiboAuthError, StageBudgetExhausted):
                    raise
                except Exception as exc:
                    print(f"取图失败 {pid}：{exc}", flush=True)

            p = post_from_mblog(mblog, pics)
            if is_live_val:
                p["is_live"] = 1
            if p["is_longtext"] and config.FETCH_LONGTEXT and p["mid"]:
                try:
                    lt = fetch_long_text(session, limiter, p["mid"])
                    if lt:
                        p["text"] = lt
                        p["text_plain"] = clean_text(lt)
                except (WeiboBlocked, WeiboAuthError, StageBudgetExhausted):
                    raise
                except Exception as exc:
                    print(f"长文失败 {p['mid']}：{exc}", flush=True)
            store.upsert_post(p)
            own_count += 1

        if page == 1 and page_newest:
            newest_id = _newer_id(newest_id, page_newest)
        if stopped:
            return {
                "pages": pages_done,
                "completed": True,
                "ended_empty": False,
                "newest_id": newest_id,
            }

        if mark_snapshot:
            store.set_meta("last_page", str(page))
        print(f"第 {page} 页完成（本页她的帖子 {own_count} 条）。", flush=True)
        page += 1
        if config.PAGES_PER_BREAK > 0 and pages_done % config.PAGES_PER_BREAK == 0:
            secs = random.uniform(config.BREAK_MIN_SEC, config.BREAK_MAX_SEC)
            print(f"已连续抓取 {pages_done} 页，休眠 {int(secs)} 秒…", flush=True)
            time.sleep(secs)

    return {
        "pages": pages_done,
        "completed": False,
        "ended_empty": False,
        "newest_id": newest_id,
    }


def run(
    mode: str,
    resume: bool,
    limit: int | None,
    max_requests: int | None = None,
) -> None:
    store.init_db()
    session = make_session()
    limiter = RateLimiter(max_requests=max_requests)

    if mode == "probe":
        posts, since_id = fetch_mymblog(session, limiter, 1)
        print(f"Cookie 有效。首页微博数：{len(posts)}，since_id={since_id}", flush=True)
        if posts:
            p = posts[0]
            print("首条顶层键：", sorted(p.keys()), flush=True)
            print("text_raw 前 80：", (p.get("text_raw") or "")[:80], flush=True)
            print("page_info：", json.dumps(p.get("page_info"), ensure_ascii=False)[:300], flush=True)
            print("pic_ids：", p.get("pic_ids"), flush=True)
            pic_posts = [x for x in posts if (x.get("pic_num") or 0) > 0]
            if pic_posts and config.FETCH_PIC_INFO:
                shown = fetch_show(session, limiter, post_id(pic_posts[0]))
                pi = shown.get("pic_infos") or {}
                k0 = list(pi.keys())[0] if pi else None
                print("pic_infos 示例键：", sorted(pi[k0].keys()) if k0 else "无", flush=True)
        return

    if mode == "snapshot":
        start_page = _snapshot_resume_page() if resume else 1
        print(
            f"目标：从第 {start_page} 页向旧日期抓取历史存量（含更早历史）。",
            flush=True,
        )
        _fetch_pages(
            session,
            limiter,
            start_page=start_page,
            page_limit=limit,
            anchor_id=None,
            stop_at_anchor=False,
            mark_snapshot=True,
        )
    elif mode == "incremental":
        anchor_id = _start_incremental_anchor()
        print("目标：从第 1 页向旧日期补齐最新内容。", flush=True)
        result = _fetch_pages(
            session,
            limiter,
            start_page=1,
            page_limit=limit,
            anchor_id=anchor_id,
            stop_at_anchor=True,
            mark_snapshot=False,
        )
        if result["completed"]:
            _finish_incremental(result["newest_id"])
    else:
        print("自动模式：先抓最新内容，再用剩余预算向旧日期续抓历史。", flush=True)
        anchor_id = _start_incremental_anchor()
        print("阶段 1/2：从第 1 页抓取最新内容。", flush=True)
        incremental = _fetch_pages(
            session,
            limiter,
            start_page=1,
            page_limit=limit,
            anchor_id=anchor_id,
            stop_at_anchor=True,
            mark_snapshot=False,
        )
        if incremental["completed"]:
            _finish_incremental(incremental["newest_id"])

        if not incremental["completed"]:
            print("最新内容尚未抓完，本轮不转向历史。", flush=True)
        elif incremental["ended_empty"] and anchor_id is None:
            store.set_meta("snapshot_complete", "1")
            store.set_meta("last_page", "0")
            print("已从最新页抓到时间线末尾，历史存量同时完成。", flush=True)
        elif store.get_meta("snapshot_complete") != "1":
            remaining_pages = (
                None
                if limit is None
                else max(0, limit - int(incremental["pages"]))
            )
            if remaining_pages != 0:
                start_page = _snapshot_resume_page()
                print(
                    f"阶段 2/2：从第 {start_page} 页向旧日期续抓历史。",
                    flush=True,
                )
                _fetch_pages(
                    session,
                    limiter,
                    start_page=start_page,
                    page_limit=remaining_pages,
                    anchor_id=None,
                    stop_at_anchor=False,
                    mark_snapshot=True,
                )

    print(f"完成。当前库中共 {store.count_posts()} 条微博。", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="抓取 @比格钱钱 公开微博")
    parser.add_argument(
        "--mode",
        choices=["probe", "snapshot", "incremental", "auto"],
        default="snapshot",
    )
    parser.add_argument("--resume", action="store_true", help="从检查点继续")
    parser.add_argument("--limit", type=int, default=None, help="本次最多抓取的页数")
    parser.add_argument(
        "--max-requests",
        type=int,
        default=None,
        help="本次运行最多消耗的请求数，不影响共享单日上限",
    )
    args = parser.parse_args()
    try:
        run(args.mode, args.resume, args.limit, args.max_requests)
        return 0
    except StageBudgetExhausted as exc:
        print(f"[阶段预算] {exc}", file=sys.stderr)
        return 4
    except WeiboAuthError as exc:
        print(f"[Cookie 问题] {exc}", file=sys.stderr)
        return 2
    except WeiboBlocked as exc:
        print(f"[风控/停止] {exc}", file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        print("\n已手动中断，检查点已保存，下次可用 --resume 继续。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
