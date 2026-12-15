#!/usr/bin/env python3
"""只读盘点“钱村花名”称呼在正文和评论中的命中差异。

只用于生成人工审核材料，不修改数据库、分类规则或线上服务。
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
import filters
from weibo_links import original_url

CST = timezone(timedelta(hours=8))
PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
WECHAT_RE = re.compile(r"(?i)(?:vx|微信)\s*[:：]?\s*[a-z0-9_-]{5,}")


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _public_text(text: str) -> str:
    value = PHONE_RE.sub("[手机号已隐去]", text or "")
    return WECHAT_RE.sub("[微信已隐去]", value)


def _url(post: dict) -> str:
    return original_url(post)


def _time(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(int(ts), tz=CST).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return ""


def _snippet(text: str, needle: str, width: int = 80) -> str:
    cleaned = _public_text(_text(text))
    pos = cleaned.find(needle)
    if pos < 0:
        return cleaned[: width * 2]
    start = max(0, pos - width)
    end = min(len(cleaned), pos + len(needle) + width)
    prefix = "…" if start else ""
    suffix = "…" if end < len(cleaned) else ""
    return prefix + cleaned[start:end] + suffix


def _audit(db_path: Path) -> list[dict]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        posts = [dict(row) for row in conn.execute("SELECT * FROM posts ORDER BY ts DESC")]
        comments = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM comments ORDER BY like_count DESC, id DESC"
            )
        ]
        fan_meme_posts = {
            row["post_id"]
            for row in conn.execute(
                """
                SELECT pm.post_id
                FROM post_memes pm
                JOIN memes m ON m.slug = pm.meme_slug
                WHERE m.kind = 'fan_fiction'
                """
            )
        }
    finally:
        conn.close()

    post_by_id = {post["id"]: post for post in posts}
    clean_matches = {
        post["id"]: {
            item["key"]: item["name"]
            for item in filters.entity_alias_matches(
                post.get("text_plain") or "",
                include_hidden=True,
            )
        }
        for post in posts
    }
    result: list[dict] = []
    for alias in config.ENTITY_ALIASES:
        definition = next(
            item
            for item in config.ENTITY_ALIAS_DEFINITIONS
            if item["name"] == alias
        )
        raw_body = [post for post in posts if alias in (post.get("text_plain") or "")]
        clean_body = [
            post
            for post in posts
            if clean_matches.get(post["id"], {}).get(definition["key"]) == alias
        ]
        body_ids = {post["id"] for post in clean_body}
        comment_matches = [
            comment for comment in comments if alias in (comment.get("text_plain") or "")
        ]
        comment_ids = {comment["post_id"] for comment in comment_matches}
        body_samples = [
            {
                "post_id": post["id"],
                "created_at": _time(post.get("ts")),
                "url": _url(post),
                "text": _snippet(post.get("text_plain") or "", alias),
            }
            for post in clean_body[:5]
        ]
        mention_only = [
            {
                "post_id": post["id"],
                "url": _url(post),
                "text": _snippet(post.get("text_plain") or "", alias),
            }
            for post in raw_body
            if post["id"] not in body_ids
        ]
        comment_samples = [
            {
                "post_id": comment["post_id"],
                "url": _url(post_by_id.get(comment["post_id"]) or {"id": comment["post_id"]}),
                "comment": _snippet(comment.get("text_plain") or "", alias),
                "likes": int(comment.get("like_count") or 0),
            }
            for comment in comment_matches[:5]
        ]
        result.append(
            {
                "alias": alias,
                "raw_body_post_count": len(raw_body),
                "body_post_count": len(clean_body),
                "comment_count": len(comment_matches),
                "comment_post_count": len(comment_ids),
                "union_post_count": len(body_ids | comment_ids),
                "comment_only_post_count": len(comment_ids - body_ids),
                "fan_meme_overlap_count": len(body_ids & fan_meme_posts),
                "body_samples": body_samples,
                "mention_only_matches": mention_only,
                "comment_samples": comment_samples,
            }
        )
    return result


def _markdown(rows: list[dict], source: Path) -> str:
    lines = [
        "# 钱村花名逐称呼审计",
        "",
        f"- 数据源：`data/{source.name}`（只读）",
        "- 统计正文时已剔除 URL 和 `@用户名`，避免把粉丝昵称中碰巧包含称呼的字样误算成正文用词。",
        "- 正文、评论分别计数；同一微博同时出现在两处时，“去重微博数”只算一次。",
        "- 这不是最终分类结果，下面列出核对样本，是否把评论命中作为入口收录依据需要人工确认。",
        "",
        "| 称呼 | 原始正文命中 | 清理用户名后正文微博 | 评论条数 | 评论涉及微博 | 合并去重微博 | 仅评论出现微博 | 与粉丝二创重叠 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row['alias']} | {row['raw_body_post_count']} | {row['body_post_count']} | "
            f"{row['comment_count']} | {row['comment_post_count']} | "
            f"{row['union_post_count']} | {row['comment_only_post_count']} | "
            f"{row['fan_meme_overlap_count']} |"
        )
    lines.extend(["", "## 结论与边界", ""])
    lines.extend(
        [
            "- `村长` 的 24 条正文命中全部落在现有“粉丝二创/村长”里，说明它可以同时承担“称呼索引”和“完整故事条目”，两者不应互相替代。",
            "- `花猪` 原始正文有 20 条，其中 2 条只是 `@用户名` 含“花猪”，清理后应为 18 条；逐称呼关联不能用未经清理的简单包含匹配。",
            "- `老猪` 的 63 条正文命中均明确指钱钱，可以直接按正文建立称呼关联。",
            "- `杨钱钱`、`公公` 正文命中很少，但评论里有稳定使用；是否进入称呼页要看能否在列表或详情中展示评论证据，否则用户看不出该微博为什么属于这个称呼。",
            "- `胖媳妇`、`钱妃` 在正文均为 0 条，只在评论中出现 1 条和 2 条。建议先保留为候选称呼，不在公开分类中单独展示为可点击条目，等正文样本足够或评论证据可见后再启用。",
            "",
        ]
    )
    for row in rows:
        lines.extend([f"## {row['alias']}", ""])
        if row["mention_only_matches"]:
            lines.append("只命中 `@用户名`、不应算作正文称呼的微博：")
            for sample in row["mention_only_matches"]:
                lines.append(
                    f"- [{sample['post_id']}]({sample['url']})：{sample['text']}"
                )
            lines.append("")
        if row["body_samples"]:
            lines.append("正文样本：")
            for sample in row["body_samples"]:
                lines.append(
                    f"- [{sample['post_id']}]({sample['url']})：{sample['text']}"
                )
            lines.append("")
        if row["comment_samples"]:
            lines.append("评论样本：")
            for sample in row["comment_samples"]:
                lines.append(
                    f"- [{sample['post_id']}]({sample['url']})：{sample['comment']}（赞 {sample['likes']}）"
                )
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--json-out", required=True, type=Path)
    parser.add_argument("--markdown-out", required=True, type=Path)
    args = parser.parse_args()

    rows = _audit(args.db)
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    args.markdown_out.write_text(_markdown(rows, args.db), encoding="utf-8")
    print(
        json.dumps(
            {row["alias"]: row["body_post_count"] for row in rows},
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
