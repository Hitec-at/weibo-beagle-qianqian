from __future__ import annotations

import html
import json
import re
import threading
import time
from urllib.parse import parse_qs, urlsplit

import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response

import config
import store
from app.miniapp_repository import get_repository

app = FastAPI(
    title="钱田村故事集小程序 API",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

store.init_db()


def _node_pics(node: dict) -> list[dict]:
    pics: list[dict] = []
    seen: set[str] = set()
    pic_infos = node.get("pic_infos") or {}
    for pid in node.get("pic_ids") or []:
        info = pic_infos.get(pid) or {}
        thumb = (info.get("bmiddle") or info.get("wap180") or info.get("thumbnail") or {}).get("url")
        large = (info.get("large") or info.get("mw2000") or info.get("original") or {}).get("url")
        if thumb or large:
            pics.append({"pid": pid, "thumb": thumb, "url": large})
            seen.add(pid)
    for item in (node.get("mix_media_info") or {}).get("items") or []:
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


def source_of(p: dict) -> dict | None:
    """从 raw_json 解析被转发微博（源微博）的正文、图片与视频。"""
    try:
        raw = json.loads(p.get("raw_json") or "{}")
    except ValueError:
        return None
    rt = raw.get("retweeted_status") or {}
    if not rt:
        return None
    text = html.unescape(re.sub(r"<[^>]+>", "", rt.get("text_raw") or rt.get("text") or ""))
    text = re.sub(r"\s+", " ", text).strip()
    pics = _node_pics(rt)
    video = _video_meta(rt)
    if not text and not pics and not video:
        return None
    return {
        "user": (rt.get("user") or {}).get("screen_name") or "",
        "text": text,
        "pics": pics,
        "video": video,
    }


_IMG_CACHE: dict[str, tuple[bytes, str]] = {}
_IMG_CACHE_LOCK = threading.Lock()
_IMG_CACHE_BYTES = 0
_IMG_CACHE_MAX_BYTES = config.env_int("IMG_CACHE_MAX_BYTES", 24 * 1024 * 1024)
_IMG_ITEM_MAX_BYTES = config.env_int("IMG_ITEM_MAX_BYTES", 1536 * 1024)
_IMG_MAX_BYTES = config.env_int("IMG_MAX_BYTES", 6 * 1024 * 1024)


def is_sina_image_url(url: str) -> bool:
    """仅允许新浪图床域名，防止图片代理被用作 SSRF 或开放代理。"""
    try:
        parsed = urlsplit((url or "").strip())
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return (
        parsed.scheme in {"http", "https"}
        and not parsed.username
        and not parsed.password
        and (host == "sinaimg.cn" or host.endswith(".sinaimg.cn"))
    )


VIDEO_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
VIDEO_COMPONENT_API = "https://h5.video.weibo.com/api/component"
_VIDEO_LOCKS: dict[str, threading.Lock] = {}
_VIDEO_LOCKS_GUARD = threading.Lock()
_VIDEO_FAILURES: dict[str, float] = {}


def _video_lock(key: str) -> threading.Lock:
    with _VIDEO_LOCKS_GUARD:
        return _VIDEO_LOCKS.setdefault(key, threading.Lock())


def _video_datas(node: dict) -> list[dict]:
    """按原始顺序返回一条微博节点内的所有视频数据。"""
    result: list[dict] = []
    pi = node.get("page_info") or {}
    mi = pi.get("media_info") or {}
    if pi.get("object_type") == "video" or mi.get("stream_url") or mi.get("stream_url_hd"):
        result.append(pi)
        return result
    for item in (node.get("mix_media_info") or {}).get("items") or []:
        data = item.get("data") or {}
        media = data.get("media_info") or {}
        if (
            item.get("type") == "video"
            or data.get("object_type") == "video"
            or media.get("stream_url")
            or media.get("stream_url_hd")
        ):
            result.append(data)
    return result


def _video_index(value: object) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _video_data(node: dict, index: int = 0) -> dict:
    if not node:
        return {}
    videos = _video_datas(node)
    position = _video_index(index)
    return videos[position] if position < len(videos) else {}


def _normalise_video_oid(value: object) -> str:
    oid = str(value or "").strip()
    return oid if re.fullmatch(r"\d{1,10}:\d{6,30}", oid) else ""


def _video_oid(node: dict, index: int = 0) -> str:
    """从普通或混合媒体节点中取得只含数字的微博视频对象 id。"""
    data = _video_data(node, index)
    if not data:
        return ""
    media = data.get("media_info") or {}
    for value in (
        data.get("object_id"),
        data.get("oid"),
        media.get("object_id"),
        media.get("oid"),
    ):
        oid = _normalise_video_oid(value)
        if oid:
            return oid

    media_id = str(media.get("media_id") or "").strip()
    if media_id.isdigit():
        return f"1034:{media_id}"

    h5_url = str(media.get("h5_url") or data.get("page_url") or "")
    try:
        fid = (parse_qs(urlsplit(h5_url).query).get("fid") or [""])[0]
    except ValueError:
        fid = ""
    return _normalise_video_oid(fid)


def _video_meta(node: dict, index: int = 0) -> dict | None:
    pi = _video_data(node, index)
    if not pi:
        return None
    mi = pi.get("media_info") or {}
    url = (
        mi.get("stream_url_hd")
        or mi.get("stream_url")
        or mi.get("mp4_hd_url")
        or mi.get("mp4_sd_url")
        or ""
    )
    if pi.get("object_type") != "video" and not url:
        return None
    big = mi.get("big_pic_info") or {}
    poster = (big.get("pic_big") or {}).get("url") if isinstance(big, dict) else ""
    if not poster:
        poster = pi.get("page_pic") or ""
    oid = _video_oid(node, index)
    page_url = mi.get("h5_url") or pi.get("page_url") or ""
    if not page_url and oid:
        page_url = f"https://h5.video.weibo.com/tv/show/{oid}"
    return {
        "poster": poster,
        "page_url": page_url,
        "oid": oid,
    }


def video_info(p: dict) -> dict | None:
    """列表卡片用：返回本人视频或转发源视频的播放信息。"""
    try:
        raw = json.loads(p.get("raw_json") or "{}")
    except ValueError:
        return None
    rt = raw.get("retweeted_status") or {}
    meta = _video_meta(rt)
    if meta:
        return {"source": 1, **meta}
    if int(p.get("is_video") or 0):
        meta = _video_meta(raw) or {}
        return {
            "source": 0,
            "poster": meta.get("poster") or "",
            "page_url": meta.get("page_url") or "",
        }
    meta = _video_meta(raw)
    if meta:
        return {"source": 0, **meta}
    return None


def _video_url_of(node: dict, index: int = 0) -> str:
    mi = (_video_data(node, index).get("media_info") or {})
    return (
        mi.get("stream_url_hd")
        or mi.get("stream_url")
        or mi.get("mp4_hd_url")
        or mi.get("mp4_sd_url")
        or ""
    )


def _expires_at(url: str) -> int:
    match = re.search(r"[?&]Expires=(\d+)", url or "")
    return int(match.group(1)) if match else 0


def _video_node(p: dict, source: bool) -> dict:
    try:
        raw = json.loads(p.get("raw_json") or "{}")
    except ValueError:
        return {}
    return (raw.get("retweeted_status") or {}) if source else raw


def _cache_video(key: str, url: str, poster: str) -> dict:
    expires_at = _expires_at(url) or int(time.time()) + 3600
    poster = _normalise_https_url(poster)
    store.set_video_cache(key, url, poster, expires_at)
    return {"url": url, "poster": poster, "expires_at": expires_at}


def _normalise_https_url(value: object) -> str:
    url = str(value or "").strip()
    if url.startswith("//"):
        return "https:" + url
    if url.startswith("http://"):
        return "https://" + url.removeprefix("http://")
    return url


def _is_weibo_video_url(url: str) -> bool:
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return (
        parsed.scheme in {"http", "https"}
        and not parsed.username
        and not parsed.password
        and (host == "weibocdn.com" or host.endswith(".weibocdn.com"))
    )


def _normalise_guest_video_url(value: object) -> str:
    url = str(value or "").strip()
    if url.startswith("//"):
        url = "https:" + url
    elif url.startswith("http://"):
        url = "https://" + url.removeprefix("http://")
    return url if _is_weibo_video_url(url) else ""


def _guest_video_candidates(
    urls: object,
    prefer_720p: bool,
    extra: object = None,
) -> list[object]:
    if isinstance(urls, dict):
        values = list(urls.items())
    elif isinstance(urls, list):
        values = [("", value) for value in urls]
    else:
        values = []
    if extra:
        values.append(("", extra))

    def rank(item: tuple[str, object]) -> int:
        label, value = item
        raw = value.get("url") if isinstance(value, dict) else value
        query_label = (parse_qs(urlsplit(str(raw or "")).query).get("label") or [""])[0]
        quality = f"{label} {query_label}".lower()
        if "720" in quality:
            return 0 if prefer_720p else 1
        if "1080" in quality:
            return 1 if prefer_720p else 0
        if "480" in quality or "标清" in quality:
            return 3
        return 2

    values.sort(key=rank)
    return [value for _, value in values]


def _fetch_guest_video(
    node: dict,
    index: int = 0,
    *,
    prefer_720p: bool = False,
) -> dict | None:
    """用无 Cookie 的公开游客组件取得短期播放地址。"""
    oid = _video_oid(node, index)
    if not oid:
        return None
    page_path = f"/tv/show/{oid}"
    payload = json.dumps(
        {"Component_Play_Playinfo": {"oid": oid}},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    try:
        response = requests.post(
            VIDEO_COMPONENT_API,
            params={"page": page_path},
            data=f"data={payload}",
            headers={
                "User-Agent": VIDEO_UA,
                "Referer": f"https://h5.video.weibo.com{page_path}",
                "PAGE-REFERER": page_path,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            timeout=12,
        )
    except requests.RequestException:
        return None
    if response.status_code != 200:
        return None
    try:
        body = response.json()
    except ValueError:
        return None
    if str(body.get("code")) != "100000":
        return None
    data = body.get("data") or {}
    info = data.get("Component_Play_Playinfo") or {}
    urls = info.get("urls") or {}
    values = _guest_video_candidates(
        urls,
        prefer_720p,
        extra=info.get("stream_url"),
    )

    url = ""
    for value in values:
        candidate = value.get("url") if isinstance(value, dict) else value
        url = _normalise_guest_video_url(candidate)
        if url:
            break
    if not url:
        return None
    return {
        "url": url,
        "poster": _normalise_https_url(info.get("cover_image")),
        "expires_at": _expires_at(url) or int(time.time()) + 3600,
    }


def _refresh_guest_video(
    node: dict,
    key: str,
    *,
    video_index: int = 0,
    ignore_cooldown: bool = False,
    prefer_720p: bool = False,
) -> dict | None:
    if not config.ENABLE_GUEST_VIDEO_REFRESH:
        return None
    now = time.time()
    failed_at = _VIDEO_FAILURES.get(key, 0)
    if (
        not ignore_cooldown
        and failed_at
        and now < failed_at + config.VIDEO_REFRESH_COOLDOWN_SECONDS
    ):
        return None
    if prefer_720p:
        fresh = _fetch_guest_video(
            node,
            video_index,
            prefer_720p=True,
        )
    else:
        fresh = (
            _fetch_guest_video(node)
            if video_index == 0
            else _fetch_guest_video(node, video_index)
        )
    if not fresh:
        _VIDEO_FAILURES[key] = now
        return None
    _VIDEO_FAILURES.pop(key, None)
    return _cache_video(key, fresh["url"], fresh["poster"])


def _refresh_video(
    p: dict, source: bool, key: str, video_index: int = 0
) -> dict | None:
    """兼容显式启用的登录态刷新；公网默认关闭。"""
    if not config.ENABLE_VIDEO_REFRESH:
        return None
    node = _video_node(p, source)
    rid = str(node.get("idstr") or node.get("id") or "")
    if not rid:
        return None
    from fetch_weibo import SHOW_API, RateLimiter, make_session, request_json

    try:
        session = make_session()
        limiter = RateLimiter()
        data = request_json(session, limiter, SHOW_API, {"id": rid})
    except Exception:
        return None
    fresh_node = data if isinstance(data, dict) else {}
    url = _video_url_of(fresh_node, video_index)
    if not url:
        return None
    meta = _video_meta(fresh_node, video_index) or {}
    return _cache_video(key, url, meta.get("poster") or "")


def resolve_video(
    p: dict,
    source: bool,
    *,
    video_index: int = 0,
    force_guest_refresh: bool = False,
    prefer_720p: bool = False,
) -> dict | None:
    position = _video_index(video_index)
    base_key = f"{p['id']}:{'rt' if source else 'self'}"
    key = base_key if position == 0 else f"{base_key}:{position}"
    if prefer_720p:
        key += ":720p"
    now = int(time.time())
    refresh_before = max(60, config.VIDEO_CACHE_REFRESH_SECONDS)
    cached = store.get_video_cache(key)
    if cached and int(cached["expires_at"]) > now + refresh_before:
        return cached
    node = _video_node(p, source)
    url = _video_url_of(node, position)
    if not prefer_720p and url and _expires_at(url) > now + refresh_before:
        meta = _video_meta(node, position) or {}
        return _cache_video(key, url, meta.get("poster") or "")
    stale = cached or (
        {
            "url": url,
            "poster": (_video_meta(node, position) or {}).get("poster") or "",
            "expires_at": _expires_at(url),
        }
        if url
        else None
    )
    with _video_lock(key):
        now = int(time.time())
        cached = store.get_video_cache(key)
        if cached and int(cached["expires_at"]) > now + refresh_before:
            return cached
        fresh = _refresh_guest_video(
            node,
            key,
            video_index=position,
            ignore_cooldown=force_guest_refresh,
            prefer_720p=prefer_720p,
        )
        if fresh:
            return fresh
        fresh = _refresh_video(p, source, key, position)
        if fresh:
            return fresh
        return stale


def fetch_image(u: str = ""):
    """按白名单代理新浪图床图片，供图片接口按需调用；仅内存缓存，不落盘。"""
    u = (u or "").strip()
    if not is_sina_image_url(u):
        raise HTTPException(status_code=400, detail="仅允许代理新浪图床")
    global _IMG_CACHE_BYTES
    with _IMG_CACHE_LOCK:
        cached = _IMG_CACHE.get(u)
    if cached:
        body, ctype = cached
        return Response(
            content=body,
            media_type=ctype,
            headers={"Cache-Control": "public, max-age=86400"},
        )
    try:
        resp = requests.get(
            u,
            headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Referer": "https://weibo.com/",
            },
            timeout=15,
            allow_redirects=False,
            stream=True,
        )
    except requests.RequestException:
        raise HTTPException(status_code=502, detail="图片拉取失败")
    if resp.status_code != 200:
        resp.close()
        raise HTTPException(status_code=502, detail="图片不可用")
    ctype = resp.headers.get("Content-Type", "")
    if not ctype.lower().startswith("image/"):
        resp.close()
        raise HTTPException(status_code=502, detail="上游返回内容不是图片")
    try:
        declared_size = int(resp.headers.get("Content-Length") or 0)
    except ValueError:
        declared_size = 0
    if declared_size > _IMG_MAX_BYTES:
        resp.close()
        raise HTTPException(status_code=502, detail="图片体积超过上限")
    chunks: list[bytes] = []
    size = 0
    try:
        for chunk in resp.iter_content(64 * 1024):
            if not chunk:
                continue
            size += len(chunk)
            if size > _IMG_MAX_BYTES:
                raise HTTPException(status_code=502, detail="图片体积超过上限")
            chunks.append(chunk)
    finally:
        resp.close()
    body = b"".join(chunks)
    if 0 < len(body) <= _IMG_ITEM_MAX_BYTES:
        with _IMG_CACHE_LOCK:
            old = _IMG_CACHE.pop(u, None)
            if old:
                _IMG_CACHE_BYTES -= len(old[0])
            while _IMG_CACHE and _IMG_CACHE_BYTES + len(body) > _IMG_CACHE_MAX_BYTES:
                _, evicted = _IMG_CACHE.popitem()
                _IMG_CACHE_BYTES -= len(evicted[0])
            _IMG_CACHE[u] = (body, ctype)
            _IMG_CACHE_BYTES += len(body)
    return Response(
        content=body,
        media_type=ctype,
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/healthz")
def healthz():
    return {"status": "ok", "posts": get_repository().count_posts()}


from app.miniapp_api import router as miniapp_router

app.include_router(miniapp_router)
