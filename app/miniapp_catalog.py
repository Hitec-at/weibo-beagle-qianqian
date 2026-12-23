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
        "description": "钱钱犯下的坏事，包括但不限于吃屎、翻垃圾。",
        "kind": "group",
        "order": 10,
    },
    {
        "id": "fan-memes",
        "name": "i钱创作",
        "description": "大家给钱钱起的爱称、外号，还有围绕这些称呼整的活。",
        "kind": "group",
        "order": 20,
    },
    {
        "id": "meme:chongni",
        "name": "比格之家",
        "description": "小杨一家的比格式互动",
        "kind": "meme",
        "slug": "chongni",
        "order": 30,
    },
    {
        "id": "mengqian-interactions",
        "name": "萌钱互动",
        "description": "钱钱和比格犬受害者联盟的互动、关系线和 CP 讨论。",
        "kind": "group",
        "order": 40,
    },
)

QIANCUN_GROUP = {
    "id": "qiancun-huaming",
    "name": "花名册",
    "description": "大家给钱钱起的各种外号。",
    "kind": "group",
    "order": 7,
}

PUBLIC_MEME_NAMES = {
    "cunzhang": "钱田村故事",
}

PUBLIC_MEME_DESCRIPTIONS = {
    "chishi": "偷吃屎，连有屎的纸尿裤和鸡屎都不放过。",
    "fanlaji": "专翻垃圾桶、捡地上的吃的，垃圾桶就是它的零食柜。",
    "pangshou-erxiangxing": "钱钱在胖和瘦之间反复横跳，体重全看网友目测。",
    "shouli": "网友寄给钱钱家的礼物和快递，生日前后最热闹。",
    "touchi": "趁人不注意偷吃零食和饭菜，连猫饭都要抢。",
    "chongni": "小杨一家的比格式互动",
    "cunzhang": "钱田村系列整活：垃圾分类、上贡、审案都归钱村长管。",
    "pangzhuazhua": "钱钱胖乎乎的爪子，被粉丝写成各种离谱小剧场。",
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
    name = public_meme_name(slug, str(row.get("name") or ""))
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


def public_meme_name(slug: str, fallback: str = "") -> str:
    return PUBLIC_MEME_NAMES.get(str(slug or ""), str(fallback or ""))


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
