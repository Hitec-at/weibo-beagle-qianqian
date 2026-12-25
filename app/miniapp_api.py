"""微信原生小程序使用的只读 JSON 接口。"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query, Response

from app.miniapp_repository import (
    FEED_CATEGORIES,
    FEED_LABELS,
    MINIAPP_SORTS,
    POST_SORTS,
    SEARCH_SORT_LABELS,
    SEARCH_SORTS,
    get_repository,
)
from app.miniapp_catalog import build_category_tree, validate_scope
from filters import search_terms
from weibo_links import original_url

router = APIRouter(prefix="/api/v1", tags=["miniapp"])
CST = timezone(timedelta(hours=8))
CONTENT_NOTICE = (
    "内容来自公开微博，版权归@比格钱钱 所有；"
    "页面引用的评论、截图、图片、视频及转发素材，版权归相应原作者所有。"
    "如涉侵权，请通过原微博联系删除。"
)
MAX_PAGE_SIZE = 20
MAX_QUERY_LENGTH = 100
MAX_IMAGE_BYTES = 900 * 1024
TEXT_PREVIEW_LIMIT = 140
MAX_MEDIA_ITEMS = 50
FEATURED_LIMIT = 5
FEATURED_FALLBACK_SCAN = 50


def _ok(data: Any) -> dict:
    return {"ok": True, "data": data}


def _fmt_time(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(int(ts), tz=CST).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return ""


def _fmt_date(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(int(ts), tz=CST).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError):
        return ""


def _pics(value: Any, limit: int) -> list[dict]:
    try:
        items = json.loads(value or "[]")
    except (TypeError, ValueError):
        return []
    result: list[dict] = []
    for item in items:
        if len(result) >= limit:
            break
        if not isinstance(item, dict):
            continue
        thumb = str(item.get("thumb") or "")
        full = str(item.get("url") or thumb)
        if thumb or full:
            result.append(
                {
                    "thumb": _https(thumb or full),
                    "url": _https(full or thumb),
                }
            )
    return result


def _json_object(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value or "{}")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _media_url_identity(value: str) -> str:
    url = _https(value)
    if not url:
        return ""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return url.split("?", 1)[0].lower()
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    if host == "sinaimg.cn" or host.endswith(".sinaimg.cn"):
        filename = path.rsplit("/", 1)[-1].lower()
        return f"sinaimg:{filename}" if filename else ""
    return f"{host}{path}".lower()


def _image_media(thumb: Any, full: Any, *, origin: str, source: int) -> dict | None:
    thumb_url = _https(str(thumb or ""))
    full_url = _https(str(full or thumb or ""))
    if not thumb_url and not full_url:
        return None
    identity = _media_url_identity(full_url or thumb_url)
    return {
        "type": "image",
        "origin": origin,
        "source": source,
        "thumb": thumb_url or full_url,
        "url": full_url or thumb_url,
        "_identity": f"image:{identity}" if identity else "",
    }


def _size_url(container: Any, key: str) -> str:
    if not isinstance(container, dict):
        return ""
    value = container.get(key)
    if isinstance(value, dict):
        return str(value.get("url") or "")
    return str(value or "")


def _mix_pic_media(data: dict, *, origin: str, source: int) -> dict | None:
    thumb = (
        _size_url(data, "bmiddle")
        or _size_url(data, "wap180")
        or _size_url(data, "thumbnail")
        or ""
    )
    full = (
        _size_url(data, "large")
        or _size_url(data, "mw2000")
        or _size_url(data, "original")
        or _size_url(data, "largest")
        or ""
    )
    return _image_media(thumb, full, origin=origin, source=source)


def _video_media(
    meta: dict | None,
    *,
    origin: str,
    source: int,
    video_index: int,
) -> dict:
    info = meta or {}
    poster = _https(str(info.get("poster") or ""))
    page_url = _https(str(info.get("page_url") or ""))
    identity = str(info.get("oid") or "").strip() or _media_url_identity(
        page_url or poster
    )
    return {
        "type": "video",
        "origin": origin,
        "source": source,
        "video_index": video_index,
        "thumb": poster,
        "poster": poster,
        "page_url": page_url,
        "_identity": f"video:{identity}" if identity else "",
    }


def _raw_node_pics(node: dict) -> list[dict]:
    """没有 mix_media_info 时，按 pic_ids 顺序恢复源微博图片。"""
    pic_infos = node.get("pic_infos") or {}
    result: list[dict] = []
    for pid in node.get("pic_ids") or []:
        info = pic_infos.get(pid) or {}
        thumb = (
            _size_url(info, "bmiddle")
            or _size_url(info, "wap180")
            or _size_url(info, "thumbnail")
            or ""
        )
        full = (
            _size_url(info, "large")
            or _size_url(info, "mw2000")
            or _size_url(info, "original")
            or _size_url(info, "largest")
            or ""
        )
        if thumb or full:
            result.append({"thumb": thumb, "url": full})
    return result


def _node_media(
    node: dict,
    *,
    origin: str,
    source: int,
    fallback_pics: Any = None,
) -> list[dict]:
    helpers = _main_helpers()
    items = (node.get("mix_media_info") or {}).get("items") or []
    result: list[dict] = []
    if items:
        video_index = 0
        for item in items:
            data = item.get("data") or {}
            media_info = data.get("media_info") or {}
            is_video_item = (
                item.get("type") == "video"
                or data.get("object_type") == "video"
                or media_info.get("stream_url")
                or media_info.get("stream_url_hd")
            )
            if is_video_item:
                wrapper = {"mix_media_info": {"items": [item]}}
                meta = helpers._video_meta(wrapper, 0)
                result.append(
                    _video_media(
                        meta,
                        origin=origin,
                        source=source,
                        video_index=video_index,
                    )
                )
                video_index += 1
                continue
            image = _mix_pic_media(data, origin=origin, source=source)
            if image:
                result.append(image)
        return result

    if fallback_pics is not None:
        raw_pics = _pics(fallback_pics, MAX_MEDIA_ITEMS)
    else:
        raw_pics = _raw_node_pics(node)
    for pic in raw_pics:
        thumb = pic.get("thumb") or pic.get("url") or ""
        full = pic.get("url") or pic.get("thumb") or ""
        image = _image_media(thumb, full, origin=origin, source=source)
        if image:
            result.append(image)

    meta = helpers._video_meta(node)
    if meta:
        result.append(
            _video_media(
                meta,
                origin=origin,
                source=source,
                video_index=0,
            )
        )
    return result


def _ordered_media(post: dict) -> list[dict]:
    raw = _json_object(post.get("raw_json"))
    result = _node_media(
        raw,
        origin="self",
        source=0,
        fallback_pics=post.get("pics_json"),
    )
    retweeted = raw.get("retweeted_status") or {}
    if isinstance(retweeted, dict) and retweeted:
        result.extend(
            _node_media(
                retweeted,
                origin="source",
                source=1,
            )
        )

    deduplicated: list[dict] = []
    positions: dict[str, int] = {}
    for item in result:
        identity = str(item.get("_identity") or "")
        if not identity:
            deduplicated.append(item)
            continue
        existing_index = positions.get(identity)
        if existing_index is None:
            positions[identity] = len(deduplicated)
            deduplicated.append(item)
            continue
        existing = deduplicated[existing_index]
        if existing.get("origin") != "source" and item.get("origin") == "source":
            deduplicated[existing_index] = item

    media: list[dict] = []
    for index, item in enumerate(deduplicated[:MAX_MEDIA_ITEMS]):
        visible = {key: value for key, value in item.items() if key != "_identity"}
        key = (
            f"{item['origin']}-video-{item['video_index']}"
            if item["type"] == "video"
            else f"{item['origin']}-image-{index}"
        )
        media.append({"key": key, "index": index, **visible})
    return media


def _https(url: str) -> str:
    value = str(url or "").strip()
    if value.startswith("//"):
        return "https:" + value
    if value.startswith("http://"):
        return "https://" + value.removeprefix("http://")
    return value


def _main_helpers():
    # main 在导入时注册本模块；延迟导入避免循环依赖。
    from app import main

    return main


def _serialise_post(post: dict, *, detail: bool = False) -> dict:
    helpers = _main_helpers()
    source = helpers.source_of(post) if detail else None
    video = helpers.video_info(post) if detail else None
    text = str(post.get("text_plain") or "").strip()
    is_long_text = len(text) > TEXT_PREVIEW_LIMIT
    media = _ordered_media(post)
    data = {
        "id": str(post.get("id") or ""),
        "mid": str(post.get("mid") or ""),
        "uid": str(post.get("uid") or ""),
        "author": str(post.get("screen_name") or "比格钱钱"),
        "created_at": str(post.get("created_at") or ""),
        "time_text": _fmt_time(post.get("ts")),
        "ts": int(post.get("ts") or 0),
        "text": text if detail else text[:TEXT_PREVIEW_LIMIT],
        "text_preview": text[:TEXT_PREVIEW_LIMIT],
        "truncated": is_long_text if not detail else False,
        "is_long_text": is_long_text,
        "counts": {
            "reposts": int(post.get("reposts_count") or 0),
            "comments": int(post.get("comments_count") or 0),
            "likes": int(post.get("attitudes_count") or 0),
        },
        "engagement": (
            int(post.get("attitudes_count") or 0)
            + 5 * int(post.get("reposts_count") or 0)
            + 3 * int(post.get("comments_count") or 0)
        ),
        "original_url": original_url(post),
        "pics": _pics(post.get("pics_json"), 9 if detail else 3),
        "media": media,
        "has_pics": bool(int(post.get("has_pics") or 0)),
        "is_video": bool(int(post.get("is_video") or 0)),
        "retweeted_user": str(post.get("retweeted_user") or ""),
    }
    is_mengqian_cp = bool(int(post.get("is_mengqian_cp") or 0))
    if detail:
        labels = get_repository().post_labels(str(post["id"]))
        is_mengqian_cp = "interaction_mengqian_cp" in labels["categories"]
        data["categories"] = labels["categories"]
        data["memes"] = labels["memes"]
        data["aliases"] = labels["aliases"]
        data["video"] = (
            {
                "source": int(video.get("source") or 0),
                "page_url": str(video.get("page_url") or ""),
                "poster": str(video.get("poster") or ""),
            }
            if video
            else None
        )
        if source:
            source_pics = source.get("pics") or []
            source_video = source.get("video")
            data["source"] = {
                "user": str(source.get("user") or ""),
                "text": str(source.get("text") or "")[:500],
                "pics": [
                    {
                        "thumb": _https(pic.get("thumb") or pic.get("url") or ""),
                        "url": _https(pic.get("url") or pic.get("thumb") or ""),
                    }
                    for pic in source_pics[:6]
                    if isinstance(pic, dict)
                ],
                "video": (
                    {
                        "page_url": str(source_video.get("page_url") or ""),
                        "poster": str(source_video.get("poster") or ""),
                    }
                    if source_video
                    else None
                ),
            }
        else:
            data["source"] = None
    data["badges"] = (
        [{"key": "mengqian_cp", "label": "萌钱CP"}]
        if is_mengqian_cp
        else []
    )
    return data


def _featured_item(post: dict, media_index: int = 0) -> dict | None:
    data = _serialise_post(post)
    media = data.get("media") or []
    try:
        index = int(media_index)
    except (TypeError, ValueError):
        return None
    if index < 0 or index >= len(media):
        return None
    return {
        "id": data["id"],
        "text": data["text"],
        "time_text": data["time_text"],
        "original_url": data["original_url"],
        "counts": data["counts"],
        "media_index": index,
        "featured_media": media[index],
    }


def _validate_feed(feed: str) -> str:
    if feed not in FEED_LABELS:
        raise HTTPException(status_code=400, detail="未知内容分类")
    return feed


def _validate_page(page: int, page_size: int) -> tuple[int, int]:
    return max(1, int(page or 1)), max(1, min(MAX_PAGE_SIZE, int(page_size or 20)))


def _validate_category(category: str) -> str:
    try:
        return validate_scope(category)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="未知分类范围") from exc


@router.get("/bootstrap")
def bootstrap() -> dict:
    repo = get_repository()
    counts = repo.category_counts()
    time_range = repo.time_range()
    total_posts = repo.count_posts()
    feeds = []
    for feed, title in FEED_LABELS.items():
        category = FEED_CATEGORIES.get(feed, "")
        feeds.append(
            {
                "key": feed,
                "title": title,
                "count": total_posts if not category else counts.get(category, 0),
            }
        )
    return _ok(
        {
            "api_version": "v1",
            "feeds": feeds,
            "categories": build_category_tree(repo),
            "sorts": [
                {"value": value, "label": label}
                for value, label in MINIAPP_SORTS.items()
            ],
            "default_sort": "hot",
            "time_range": {
                **time_range,
                "min_text": _fmt_time(time_range["min_ts"]),
                "max_text": _fmt_time(time_range["max_ts"]),
                "min_date": _fmt_date(time_range["min_ts"]),
                "max_date": _fmt_date(time_range["max_ts"]),
            },
            "notice": CONTENT_NOTICE,
        }
    )


@router.get("/categories")
def categories() -> dict:
    return _ok({"categories": build_category_tree(get_repository())})


@router.get("/featured")
def featured() -> dict:
    repo = get_repository()
    entries = repo.list_featured_posts(FEATURED_LIMIT)
    source = "manual" if entries else "hot"
    candidates = entries
    if not candidates:
        candidates = repo.list_posts(
            feed="home",
            meme="",
            page=1,
            page_size=FEATURED_FALLBACK_SCAN,
            sort="hot",
        )["items"]
    items: list[dict] = []
    seen: set[str] = set()
    for row in candidates:
        post_id = str(row.get("id") or "")
        if not post_id or post_id in seen:
            continue
        media_index = (
            row.get("featured_media_index")
            if source == "manual"
            else 0
        )
        item = _featured_item(row, media_index)
        if not item:
            continue
        seen.add(post_id)
        items.append(item)
        if len(items) >= FEATURED_LIMIT:
            break
    return _ok({"source": source, "items": items})


@router.get("/posts")
def list_posts(
    feed: str = Query("home"),
    meme: str = Query("", max_length=80),
    category: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=MAX_PAGE_SIZE),
    sort: str = Query("hot"),
) -> dict:
    feed = _validate_feed(feed)
    category = _validate_category(category)
    if category and meme.strip():
        raise HTTPException(status_code=400, detail="分类和条目不能同时指定")
    if sort not in POST_SORTS:
        raise HTTPException(status_code=400, detail="未知排序")
    page, page_size = _validate_page(page, page_size)
    result = get_repository().list_posts(
        feed=feed,
        meme=meme.strip(),
        category=category,
        page=page,
        page_size=page_size,
        sort=sort,
    )
    result["items"] = [_serialise_post(post) for post in result["items"]]
    result["feed"] = feed
    result["category"] = category
    result["sort"] = sort
    return _ok(result)


@router.get("/search")
def search_posts(
    q: str = Query("", max_length=MAX_QUERY_LENGTH),
    category: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=MAX_PAGE_SIZE),
    sort: str = Query("relevance"),
) -> dict:
    query = q.strip()
    if not query:
        raise HTTPException(status_code=400, detail="请输入搜索词")
    if sort not in SEARCH_SORTS:
        raise HTTPException(status_code=400, detail="未知排序")
    category = _validate_category(category)
    page, page_size = _validate_page(page, page_size)
    result = get_repository().search_posts(
        query=query,
        category=category,
        page=page,
        page_size=page_size,
        sort=sort,
    )
    result["items"] = [_serialise_post(post) for post in result["items"]]
    result.update(
        {
            "query": query,
            "category": category or "all",
            "sort": sort,
            "sorts": [
                {"value": value, "label": label}
                for value, label in SEARCH_SORT_LABELS.items()
            ],
            "terms": search_terms(query),
        }
    )
    return _ok(result)


@router.get("/posts/{post_id}")
def get_post_detail(post_id: str) -> dict:
    post = get_repository().get_post(post_id)
    if not post:
        raise HTTPException(status_code=404, detail="微博不存在")
    return _ok(_serialise_post(post, detail=True))


@router.get("/posts/{post_id}/video")
def get_post_video(
    post_id: str,
    source: int = Query(0, ge=0, le=1),
    video_index: int = Query(0, ge=0, le=50),
) -> dict:
    post = get_repository().get_post(post_id)
    if not post:
        raise HTTPException(status_code=404, detail="微博不存在")
    exists = any(
        item.get("type") == "video"
        and int(item.get("source") or 0) == int(source)
        and int(item.get("video_index") or 0) == int(video_index)
        for item in _ordered_media(post)
    )
    if not exists:
        raise HTTPException(status_code=404, detail="视频不存在")
    helpers = _main_helpers()
    info = helpers.resolve_video(
        post,
        bool(source),
        video_index=video_index,
        prefer_720p=True,
    )
    if not info:
        raise HTTPException(status_code=502, detail="视频暂不可用")
    return _ok(
        {
            "url": info.get("url") or "",
            "poster": _https(str(info.get("poster") or "")),
            "expires_at": int(info.get("expires_at") or 0),
        }
    )


@router.get("/media/image")
def get_proxied_image(u: str = Query("", max_length=2048)):
    if not u:
        raise HTTPException(status_code=400, detail="缺少图片地址")
    helpers = _main_helpers()
    image = helpers.fetch_image(u=u)
    if len(image.body) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="图片超过小程序单次返回上限")
    return Response(
        content=image.body,
        media_type=image.media_type,
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/memes")
def list_memes(kind: str = Query("behavior")) -> dict:
    if kind not in {"behavior", "fan_fiction", "family_interaction"}:
        raise HTTPException(status_code=400, detail="未知条目类型")
    return _ok(
        {
            "kind": kind,
            "items": get_repository().list_memes(kind),
        }
    )


@router.get("/memes/{slug}")
def get_meme_detail(slug: str) -> dict:
    meme = get_repository().get_meme(slug)
    if not meme:
        raise HTTPException(status_code=404, detail="分类条目不存在")
    return _ok(meme)


@router.get("/healthz")
def miniapp_healthz() -> dict:
    repo = get_repository()
    return _ok(
        {
            "backend": repo.backend_name,
            "posts": repo.count_posts(),
        }
    )
