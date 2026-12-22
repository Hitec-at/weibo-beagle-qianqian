"""按 Web tab 整理微博：热门 / 热梗 / 互动 / 高清图。"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import filters
import interaction_rules
import store

CST = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parent
CLASSIFICATION_RULE_FILES = (
    "classify.py",
    "config.py",
    "filters.py",
    "interaction_rules.py",
    "memes.py",
    "memes.seed.toml",
)
CATEGORIES = (
    "hot",
    "memes",
    "fan_memes",
    "interactions",
    "photos",
    "qianqian_aliases",
    "interaction_mengqian_cp",
)


def _day_range(day: str | None) -> tuple[str, str] | None:
    if not day:
        return None
    start = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=CST)
    end = start + timedelta(days=1)
    return (
        start.astimezone(timezone.utc).isoformat(),
        end.astimezone(timezone.utc).isoformat(),
    )


def _candidates(day: str | None, all_posts: bool) -> list[dict]:
    conn = store.connect()
    try:
        clauses: list[str] = []
        params: list[str] = []
        if not all_posts:
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM post_categories pc WHERE pc.post_id = p.id)"
            )
        day_range = _day_range(day)
        if day_range:
            clauses.append("p.fetched_at >= ? AND p.fetched_at < ?")
            params.extend(day_range)
        sql = "SELECT p.* FROM posts p"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY p.ts DESC, p.id DESC"
        return [dict(row) for row in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def classify_post(post: dict) -> list[str]:
    store.clear_post_categories(post["id"])
    store.clear_post_aliases(post["id"])
    text = post.get("text_plain") or ""
    categories = ["hot"]
    terms_by_category = {"hot": ""}
    matched_by_category = {"hot": "rule"}

    def add_category(category: str, term: str = "", matched_by: str = "rule") -> None:
        if category not in categories:
            categories.append(category)
        if term:
            existing = terms_by_category.get(category, "")
            terms_by_category[category] = "、".join(
                value for value in (existing, term) if value
            )
        if matched_by == "curated" or category not in matched_by_category:
            matched_by_category[category] = matched_by

    behavior_meme_terms: list[str] = []
    fan_meme_terms: list[str] = []
    for link in store.get_post_meme_links(post["id"]):
        term = link.get("matched_term") or link.get("meme_slug") or ""
        meme = store.get_meme(link.get("meme_slug") or "") or {}
        if meme.get("status", "active") != "active":
            continue
        kind = str(meme.get("kind") or "behavior")
        if kind == "fan_fiction":
            target = fan_meme_terms
        elif kind == "behavior":
            target = behavior_meme_terms
        else:
            continue
        if term and term not in target:
            target.append(term)
    if behavior_meme_terms:
        add_category("memes", "、".join(behavior_meme_terms))
    if fan_meme_terms:
        add_category("fan_memes", "、".join(fan_meme_terms))

    interaction = interaction_rules.evaluate_interaction(post)
    if interaction and interaction.published:
        matched_term = "、".join(interaction.signals)
        add_category(
            "interactions",
            matched_term,
            matched_by=interaction.matched_by,
        )
        if interaction.is_cp:
            add_category(
                "interaction_mengqian_cp",
                matched_term,
                matched_by=interaction.matched_by,
            )

    if filters.photo_match(post):
        add_category("photos")

    alias_matches = filters.entity_alias_matches(text)
    if alias_matches:
        alias_terms = [item["name"] for item in alias_matches]
        add_category("qianqian_aliases", "、".join(alias_terms))
        for item in alias_matches:
            store.add_post_alias(
                post["id"],
                item["key"],
                matched_by="rule",
                matched_term="、".join(item["terms"]),
            )

    for category in categories:
        store.add_post_category(
            post["id"],
            category,
            matched_by=matched_by_category.get(category, "rule"),
            matched_term=terms_by_category.get(category, ""),
        )
    return categories


def run(day: str | None = None, all_posts: bool = False) -> dict:
    store.init_db()
    posts = _candidates(day, all_posts)
    counts = {category: 0 for category in CATEGORIES}
    for post in posts:
        for category in classify_post(post):
            counts[category] += 1
    return {"processed": len(posts), **counts}


def rules_fingerprint(root: str | Path | None = None) -> str:
    """返回当前分类规则与种子文件的稳定摘要。"""
    base = Path(root) if root is not None else ROOT
    digest = hashlib.sha256()
    for relative in CLASSIFICATION_RULE_FILES:
        path = base / relative
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def run_daily(
    *,
    all_posts: bool = False,
    root: str | Path | None = None,
) -> dict:
    """每日分类入口；规则文件变化时自动全量重分类。"""
    store.init_db()
    fingerprint = rules_fingerprint(root)
    previous = store.get_meta("classification_fingerprint")
    full = bool(all_posts or previous != fingerprint)
    result = run(all_posts=full)
    store.set_meta("classification_fingerprint", fingerprint)
    return {
        **result,
        "full_reclassification": full,
        "rules_fingerprint": fingerprint,
    }
