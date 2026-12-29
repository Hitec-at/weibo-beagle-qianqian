#!/usr/bin/env python3
"""只读导出“萌钱互动”候选，供人工审核和后续复查。

脚本只读取 SQLite，不修改数据库。候选来源是互动账号线索或已有分类关联，
因此被剔除的 C/D 类不会从审计视野中消失。分组与正式分类共用
``interaction_rules``，避免两套口径漂移。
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
import interaction_rules
from weibo_links import original_url

CST = timezone(timedelta(hours=8))

PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
WECHAT_RE = re.compile(r"(?i)(?:vx|微信)\s*[:：]?\s*[a-z0-9_-]{5,}")


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _public_text(value: Any) -> str:
    text = _text(value)
    text = PHONE_RE.sub("[手机号已隐去]", text)
    text = WECHAT_RE.sub("[微信已隐去]", text)
    return text


def _candidate_rows(conn: sqlite3.Connection) -> list[dict]:
    """读取账号线索、受限语义线索或旧分类中的全部候选，包含 C/D 类。"""
    clauses = [
        "EXISTS (SELECT 1 FROM post_categories pc "
        "WHERE pc.post_id = p.id AND pc.category = 'interactions')"
    ]
    params: list[str] = []
    for keyword in config.INTERACT_KEYWORDS:
        pattern = filters.like_pattern(keyword)
        clauses.append(
            "(p.text_plain LIKE ? ESCAPE '\\' OR "
            "p.retweeted_user LIKE ? ESCAPE '\\')"
        )
        params.extend([pattern, pattern])
    for term in config.INTERACT_CONTEXT_CANDIDATE_TERMS:
        term_pattern = filters.like_pattern(term)
        context_clauses: list[str] = []
        context_params: list[str] = []
        for context_term in config.INTERACT_RELATION_CONTEXT_TERMS:
            context_pattern = filters.like_pattern(context_term)
            context_clauses.append(
                "(p.text_plain LIKE ? ESCAPE '\\' OR "
                "p.retweeted_user LIKE ? ESCAPE '\\')"
            )
            context_params.extend([context_pattern, context_pattern])
        clauses.append(
            "(p.text_plain LIKE ? ESCAPE '\\' AND ("
            + " OR ".join(context_clauses)
            + "))"
        )
        params.append(term_pattern)
        params.extend(context_params)
    sql = (
        "SELECT DISTINCT p.* FROM posts p WHERE "
        + " OR ".join(f"({clause})" for clause in clauses)
        + " ORDER BY p.ts DESC, p.id DESC"
    )
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def _rows(db_path: Path) -> list[dict]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = _candidate_rows(conn)
    finally:
        conn.close()
    result: list[dict] = []
    for row in rows:
        post = dict(row)
        context = interaction_rules.post_context(post)
        decision = interaction_rules.evaluate_interaction(post, context=context)
        if decision is None:
            group, signals, reason = (
                "D",
                [],
                "只有旧分类关联，缺少账号或钱钱语境，需要人工复查",
            )
        else:
            group = decision.group
            signals = list(decision.signals)
            reason = decision.reason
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
        f"- 当前候选（含未公开复查项）：{len(rows)} 条",
        f"- 当前分组：A 明确CP {counts['A']} 条；B 普通互动 {counts['B']} 条；"
        f"C 与钱钱无关 {counts['C']} 条；D 待人工看媒体/原微博 {counts['D']} 条",
        f"- 已审核快照：{interaction_rules.REVIEWED_AT}，"
        "A/B 进入公开列表，C/D 不公开但仍保留在候选清单中供复查。",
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
            lines.append(f"- 规则/审核依据：{row['reason']}")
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
