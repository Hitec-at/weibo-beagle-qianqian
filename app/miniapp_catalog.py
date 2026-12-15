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
        "description": "钱钱真实干过的“坏事”和行为主题，每条都能回到原微博核对。",
        "kind": "group",
        "order": 10,
    },
    {
        "id": "fan-memes",
        "name": "粉丝二创",
        "description": "粉丝围绕钱钱编排的虚构角色和连续故事，不代表现实发生。",
        "kind": "group",
        "order": 20,
    },
    {
        "id": "qiancun-huaming",
        "name": "钱村花名",
        "description": "粉丝给钱钱起过的各种称呼，按称呼找到它们出现的微博。",
        "kind": "group",
        "order": 30,
    },
    {
        "id": "mengqian-interactions",
        "name": "萌钱互动",
        "description": "钱钱与比格犬受害者联盟的互动、关系和 CP 讨论，合在一起查看。",
        "kind": "group",
        "order": 40,
    },
)

ROOT_IDS = {item["id"] for item in ROOT_CATEGORIES}
ALIAS_DEFINITIONS = config.PUBLIC_ENTITY_ALIAS_DEFINITIONS
ALIAS_KEYS = {item["key"] for item in ALIAS_DEFINITIONS}


def validate_scope(scope: str) -> str:
    value = (scope or "").strip()
    if not value:
        return ""
    if value in ROOT_IDS:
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
    description = str(row.get("explanation") or "").strip()
    if not description:
        description = f"查看与“{name}”相关的微博。"
    return {
        "id": f"meme:{slug}",
        "kind": "meme",
        "slug": slug,
        "name": name,
        "description": description,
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
    behavior = [_meme_child(row) for row in repo.list_memes("behavior")]
    fan_fiction = [_meme_child(row) for row in repo.list_memes("fan_fiction")]
    alias_counts = repo.alias_post_counts()
    aliases = [
        _alias_child(entry, index, alias_counts)
        for index, entry in enumerate(ALIAS_DEFINITIONS, start=1)
    ]
    children = {
        "memes": behavior,
        "fan-memes": fan_fiction,
        "qiancun-huaming": aliases,
        "mengqian-interactions": [],
    }
    return [
        {
            **definition,
            "visible": True,
            "count": repo.scope_count(definition["id"]),
            "children": children[definition["id"]],
        }
        for definition in ROOT_CATEGORIES
    ]
