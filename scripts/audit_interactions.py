#!/usr/bin/env python3
"""只读导出“互动”候选，供人工审核重新划分萌钱互动边界。

脚本只读取 SQLite，不修改数据库。它输出 Markdown 审核清单和可按需消费的 JSON，
用于在正式改分类规则前核对每一条微博的转发链和原微博链接。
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

from weibo_links import original_url

CST = timezone(timedelta(hours=8))

CP_SIGNALS = (
    "萌钱",
    "官宣",
    "高调示爱",
    "回避型依恋",
    "愚人节限定糖",
    "炒CP",
    "炒 CP",
    "钱妻",
    "钱夫",
    "亲事",
    "希望他们结婚",
    "结婚的人非常多",
)

QIANQIAN_SIGNALS = (
    "比格钱钱",
    "钱钱",
    "小杨",
    "村长",
    "老猪",
    "花猪",
    "胖媳妇",
    "钱妃",
    "公公",
    "比钱格格",
)

UNRELATED_SIGNALS = (
    "流浪狗",
    "流浪猫",
    "救助",
    "救援",
    "救助站",
    "救助人",
    "繁殖犬",
    "领养",
    "领养代替购买",
    "寻狗",
    "寻主",
    "走失",
    "献血",
    "输血",
    "狗肉车",
    "狗肉馆",
    "实验犬",
    "动物实验",
    "安乐死",
    "安乐",
    "遗弃",
    "虐待",
    "时事",
    "新闻",
    "热搜",
    "法院",
    "警方",
    "通报",
    "捐款",
    "筹款",
    "灾",
    "政治",
    "战争",
    "疫情",
    "抑郁",
    "肿瘤",
    "病死",
    "绝育",
    "派出所",
    "公安机关",
    "警方通报",
    "求扩散",
    "求转发",
    "帮转",
    "急寻",
    "收留",
)

DIRECT_ADDRESS_SIGNALS = (
    "@比格犬受害者联盟",
    "@比害盟",
)

PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
WECHAT_RE = re.compile(r"(?i)(?:vx|微信)\s*[:：]?\s*[a-z0-9_-]{5,}")

HIGH_CONFIDENCE_CP_IDS = {
    "5282988876111199",
    "5284063264377508",
    "5031500027790378",
    "4957893105025251",
    "4933268853491942",
    "4999630678658266",
    "4999596697459538",
}

HIGH_CONFIDENCE_B_INTERACTION_IDS = {
    # 词语看起来像救助/新闻，但语境是钱钱与互动账号的角色扮演或打趣。
    "4949089782075329",
    "5030341523276522",
}

MANUAL_UNRELATED_IDS = {
    # 账号转发的另一只狗的跨境救助结果，与钱钱无关。
    "5044515977298490",
    "5044491238511473",
}


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _public_text(value: Any) -> str:
    text = _text(value)
    text = PHONE_RE.sub("[手机号已隐去]", text)
    text = WECHAT_RE.sub("[微信已隐去]", text)
    return text


def _iter_statuses(value: Any) -> list[dict]:
    statuses: list[dict] = []
    current = value
    seen: set[str] = set()
    while isinstance(current, dict):
        statuses.append(current)
        next_value = current.get("retweeted_status")
        marker = str(current.get("idstr") or current.get("id") or "")
        if marker:
            if marker in seen:
                break
            seen.add(marker)
        current = next_value
    return statuses


def _status_context(raw_json: str) -> dict:
    try:
        raw = json.loads(raw_json or "{}")
    except (TypeError, ValueError):
        raw = {}
    statuses = _iter_statuses(raw)
    texts: list[str] = []
    users: list[str] = []
    for status in statuses:
        text = _text(status.get("text_raw") or status.get("text"))
        if text and text not in texts:
            texts.append(text)
        user = status.get("user") or {}
        name = _text(user.get("screen_name"))
        if name and name not in users:
            users.append(name)
    media_titles: list[str] = []
    for status in statuses:
        mix = status.get("mix_media_info") or {}
        for item in mix.get("items") or []:
            data = item.get("data") or {}
            title = _text(data.get("kolt_title") or data.get("content2") or data.get("content1"))
            if title and title not in media_titles:
                media_titles.append(title)
    return {
        "texts": texts,
        "users": users,
        "media_titles": media_titles,
        "combined_text": "\n".join(texts + media_titles),
    }


def _contains_any(text: str, terms: tuple[str, ...]) -> bool:
    lowered = text.lower()
    return any(term.lower() in lowered for term in terms)


def _classify(post: dict, context: dict) -> tuple[str, list[str], str]:
    combined = context["combined_text"]
    cp_hits = [term for term in CP_SIGNALS if term.lower() in combined.lower()]
    direct_hits = [term for term in DIRECT_ADDRESS_SIGNALS if term in combined]
    qianqian_hits = [term for term in QIANQIAN_SIGNALS if term in combined]
    unrelated_hits = [term for term in UNRELATED_SIGNALS if term in combined]

    if str(post.get("id")) in HIGH_CONFIDENCE_CP_IDS:
        return "A", cp_hits or ["萌钱关系线候选"], "命中或人工预审为明确的萌钱关系线候选"
    if str(post.get("id")) in HIGH_CONFIDENCE_B_INTERACTION_IDS:
        return "B", ["人工预审"], "关键词像救助或新闻，但实际语境是钱钱与互动账号的角色扮演或打趣"
    if str(post.get("id")) in MANUAL_UNRELATED_IDS:
        return "C", ["救助话题"], "内容是另一只狗的救助结果，与钱钱无关"
    if unrelated_hits and not cp_hits:
        return "C", unrelated_hits, "命中救助、寻宠、时事或其他与钱钱无关的主题"
    if direct_hits and qianqian_hits:
        return "B", direct_hits + qianqian_hits, "直接@互动账号，且上下文明确指向钱钱"
    if qianqian_hits:
        return "B", qianqian_hits, "内容明确讨论钱钱或钱钱的既有称呼"
    if direct_hits:
        return "B", direct_hits, "钱钱直接对互动账号说话或点名"
    return "D", [], "仅有账号词或表情，转发内容是否与钱钱有关需要人工看原微博/媒体"


def _rows(db_path: Path) -> list[dict]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT p.*
            FROM posts p
            JOIN post_categories pc ON pc.post_id = p.id
            WHERE pc.category = 'interactions'
            ORDER BY p.ts DESC, p.id DESC
            """
        ).fetchall()
    finally:
        conn.close()
    result: list[dict] = []
    for row in rows:
        post = dict(row)
        context = _status_context(post.get("raw_json") or "")
        group, signals, reason = _classify(post, context)
        created = ""
        try:
            created = datetime.fromtimestamp(int(post["ts"]), tz=CST).strftime("%Y-%m-%d %H:%M")
        except (TypeError, ValueError, OSError):
            pass
        result.append(
            {
                "id": str(post["id"]),
                "created_at": created,
                "url": original_url(post),
                "text": _public_text(post.get("text_plain")),
                "retweeted_user": _text(post.get("retweeted_user")),
                "chain_users": context["users"],
                "chain_texts": [_public_text(text) for text in context["texts"]],
                "media_titles": [_public_text(text) for text in context["media_titles"]],
                "is_video": bool(post.get("is_video")),
                "has_pics": bool(post.get("has_pics")),
                "group": group,
                "signals": signals,
                "reason": reason,
            }
        )
    return result


def _group_label(group: str) -> str:
    return {
        "A": "明确萌钱CP/关系线",
        "B": "普通但明确的钱钱互动",
        "C": "与钱钱无关的转发",
        "D": "证据不足，需要人工看原微博",
    }[group]


def _markdown(rows: list[dict], source: Path) -> str:
    counts = {group: sum(1 for row in rows if row["group"] == group) for group in "ABCD"}
    lines = [
        "# 萌钱互动重审清单",
        "",
        f"- 数据源：`data/{source.name}`（只读）",
        f"- 当前命中：{len(rows)} 条",
        f"- 自动初审分组：A 明确CP {counts['A']} 条；B 普通互动 {counts['B']} 条；"
        f"C 与钱钱无关 {counts['C']} 条；D 待人工看媒体/原微博 {counts['D']} 条",
        "- 这不是最终结论。分组只用于降低人工阅读量，最终应逐条判断是否保留在“萌钱互动”。",
        "- “钱钱”相关词包括钱钱、比格钱钱、小杨、村长、老猪、花猪、胖媳妇、钱妃、公公；"
        "命中称呼不等于一定是互动，仍需看语境。",
        "",
    ]
    for group in "ABCD":
        group_rows = [row for row in rows if row["group"] == group]
        lines.extend(
            [
                f"## {group}. {_group_label(group)}（{len(group_rows)} 条）",
                "",
            ]
        )
        for row in group_rows:
            lines.append(
                f"### `{row['id']}` · {row['created_at']} · {_group_label(row['group'])}"
            )
            lines.append("")
            lines.append(f"- 原微博：{row['url']}")
            lines.append(f"- 当前正文：{row['text'] or '（空）'}")
            if row["retweeted_user"]:
                lines.append(f"- 转发对象：@{row['retweeted_user']}")
            if row["chain_users"]:
                lines.append("- 转发链用户：" + " → ".join(row["chain_users"]))
            if row["media_titles"]:
                lines.append("- 媒体标题：" + " | ".join(row["media_titles"]))
            lines.append(f"- 自动依据：{row['reason']}")
            if row["signals"]:
                lines.append("- 命中信号：" + "、".join(dict.fromkeys(row["signals"])))
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--json-out", required=True, type=Path)
    parser.add_argument("--markdown-out", required=True, type=Path)
    args = parser.parse_args()

    rows = _rows(args.db)
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    args.markdown_out.write_text(_markdown(rows, args.db), encoding="utf-8")
    print(json.dumps({group: sum(1 for row in rows if row["group"] == group) for group in "ABCD"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
