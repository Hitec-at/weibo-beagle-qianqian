"""小程序信息架构的分类目录。

名称、介绍、顺序和层级只在这里维护；收录数量与条目边界由数据层提供。
"""
from __future__ import annotations

from typing import Any

import config

ROOT_CATEGORIES = (
    {
        "id": "memes",
        "name": "N宗罪",
        "description": "钱钱真实做过的事，不是粉丝编的故事。",
        "kind": "group",
        "order": 10,
    },
    {
        "id": "fan-memes",
        "name": "粉丝二创",
        "description": "粉丝想象出来的故事，不是真事。",
        "kind": "group",
        "order": 20,
    },
    {
        "id": "meme:chongni",
        "name": "比格之家",
        "description": "粉丝想象钱钱和小杨一家共同生活的故事。",
        "kind": "meme",
        "slug": "chongni",
        "order": 30,
    },
    {
        "id": "mengqian-interactions",
        "name": "萌钱互动",
        "description": "钱钱和比格犬受害者联盟的互动与网友讨论。",
        "kind": "group",
        "order": 40,
    },
)

QIANCUN_GROUP = {
    "id": "qiancun-huaming",
    "name": "钱村花名",
    "description": "大家给钱钱起的外号和称呼。",
    "kind": "group",
    "order": 7,
}

PUBLIC_MEME_DESCRIPTIONS = {
    "chishi": "吃过粪便，不包括“狗吃屎”这类骂人话。",
    "fanlaji": "翻找或捡食垃圾桶、地面上的食物。",
    "pangshou-erxiangxing": "钱钱胖瘦变化引发的讨论。",
    "shouli": "网友寄给钱钱家的礼物。",
    "touchi": "偷吃零食、饭菜等，和翻垃圾分开。",
    "chongni": "粉丝想象钱钱和小杨一家共同生活的故事。",
    "cunzhang": "大家把钱钱想成钱田村的村长。",
    "pangzhuazhua": "粉丝想象钱钱用胖爪爪做别的事。",
}

ROOT_IDS = {item["id"] for item in ROOT_CATEGORIES}
EMBEDDED_SCOPE_IDS = {QIANCUN_GROUP["id"]}
VALID_SCOPE_IDS = ROOT_IDS | EMBEDDED_SCOPE_IDS
ALIAS_DEFINITIONS = config.PUBLIC_ENTITY_ALIAS_DEFINITIONS
ALIAS_KEYS = {item["key"] for item in ALIAS_DEFINITIONS}


def validate_scope(scope: str) -> str:
    value = (scope or "").strip()
    if not value:
        return ""
    if value in VALID_SCOPE_IDS:
        return value
    if value.startswith("meme:"):
        slug = value.split(":", 1)[1].strip()
        if slug:
            return f"meme:{slug}"
    if value.startswith("alias:"):
        key = value.split(":", 1)[1].strip()
        if key in ALIAS_KEYS:
            return f"alias:{key}"
    raise ValueError("未知分类范围")


def _meme_child(row: dict[str, Any]) -> dict[str, Any]:
    slug = str(row.get("slug") or "")
    name = str(row.get("name") or "")
    return {
        "id": f"meme:{slug}",
        "kind": "meme",
        "slug": slug,
        "name": name,
        "description": PUBLIC_MEME_DESCRIPTIONS.get(slug, ""),
        "order": int(row.get("sort_order") or 0),
        "visible": True,
        "count": int(row.get("post_count") or 0),
    }


def _alias_child(entry: dict[str, Any], index: int, counts: dict[str, int]) -> dict[str, Any]:
    key = str(entry["key"])
    return {
        "id": f"alias:{key}",
        "kind": "alias",
        "alias_key": key,
        "name": str(entry["name"]),
        "description": str(entry["description"]),
        "order": index,
        "visible": True,
        "count": int(counts.get(key) or 0),
    }


def build_category_tree(repo: Any) -> list[dict[str, Any]]:
    behavior = sorted(
        (_meme_child(row) for row in repo.list_memes("behavior")),
        key=lambda item: (item["order"], item["name"]),
    )
    fan_fiction = [
        _meme_child(row)
        for row in repo.list_memes("fan_fiction")
        if str(row.get("slug") or "") not in config.TOP_LEVEL_MEME_SLUGS
    ]
    alias_counts = repo.alias_post_counts()
    aliases = [
        _alias_child(entry, index, alias_counts)
        for index, entry in enumerate(ALIAS_DEFINITIONS, start=1)
    ]
    qiancun_group = {
        **QIANCUN_GROUP,
        "visible": True,
        "count": repo.scope_count(QIANCUN_GROUP["id"]),
        "children": aliases,
    }
    fan_children = sorted(
        [*fan_fiction, qiancun_group],
        key=lambda item: (item["order"], item["name"]),
    )
    children = {
        "memes": behavior,
        "fan-memes": fan_children,
        "mengqian-interactions": [],
    }
    return [
        {
            **definition,
            "visible": True,
            "count": repo.scope_count(definition["id"]),
            "children": children.get(definition["id"], []),
        }
        for definition in ROOT_CATEGORIES
    ]
