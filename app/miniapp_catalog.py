"""小程序信息架构的分类目录。

名称、介绍和默认层级在这里维护；生产数据库可以覆盖节点的父级与顺序。
分组节点只展示子项，内容节点只展示微博，两类节点不能通过布局互相转换。
"""
from __future__ import annotations

import copy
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
        "kind": "content",
        "order": 40,
    },
)

# 旧花名册范围只保留给已发布客户端和搜索参数兼容，不再作为目录节点返回。
LEGACY_QIANCUN_SCOPE_ID = "qiancun-huaming"
ALIAS_ORDER_START = 20
GROUP_NODE_IDS = frozenset({"memes", "fan-memes"})
GROUP_NODE_TYPE = "group"
CONTENT_NODE_TYPE = "content"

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
    "fengliuzhai": "钱钱早年在东莞的少爷旧事、前女友和夜店咖等风流传说。",
    "pangtouyu": "钱钱的新外号：圆滚滚、脑袋大，粉丝口中的胖头鱼。",
    "pangzhuazhua": "钱钱胖乎乎的爪子，被粉丝写成各种离谱小剧场。",
    "yuer-shao": "钱钱看孩子、哄睡和带娃时的反差感，被粉丝编排成育儿嫂小剧场。",
}

ROOT_IDS = {item["id"] for item in ROOT_CATEGORIES}
LEGACY_SCOPE_IDS = {LEGACY_QIANCUN_SCOPE_ID}
VALID_SCOPE_IDS = ROOT_IDS | LEGACY_SCOPE_IDS
ALIAS_DEFINITIONS = config.CATALOG_ENTITY_ALIAS_DEFINITIONS
ALIAS_KEYS = {item["key"] for item in config.PUBLIC_ENTITY_ALIAS_DEFINITIONS}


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
        "node_type": CONTENT_NODE_TYPE,
        "slug": slug,
        "name": name,
        "description": PUBLIC_MEME_DESCRIPTIONS.get(slug, ""),
        "order": int(row.get("sort_order") or 0),
        "visible": True,
        "count": int(row.get("post_count") or 0),
    }


def public_meme_name(slug: str, fallback: str = "") -> str:
    return PUBLIC_MEME_NAMES.get(str(slug or ""), str(fallback or ""))


def _alias_child(
    entry: dict[str, Any], index: int, counts: dict[str, int]
) -> dict[str, Any]:
    key = str(entry["key"])
    return {
        "id": f"alias:{key}",
        "kind": "alias",
        "node_type": CONTENT_NODE_TYPE,
        "alias_key": key,
        "name": str(entry["name"]),
        "description": str(entry["description"]),
        "order": ALIAS_ORDER_START + index - 1,
        "visible": True,
        "count": int(counts.get(key) or 0),
    }


def baseline_category_tree(repo: Any) -> list[dict[str, Any]]:
    """按代码定义和收录数据生成未应用人工布局的基线目录。"""
    tree = baseline_category_structure(repo)
    for root in tree:
        root["count"] = repo.scope_count(str(root["id"]))
    return tree


def baseline_category_structure(repo: Any) -> list[dict[str, Any]]:
    """生成只含结构与展示文案的基线，避免布局解析反向查询父级数量。"""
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
    fan_children = sorted(
        [*fan_fiction, *aliases],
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
            "node_type": (
                GROUP_NODE_TYPE
                if definition["id"] in GROUP_NODE_IDS
                else CONTENT_NODE_TYPE
            ),
            "visible": True,
            "count": 0,
            "children": children.get(definition["id"], []),
        }
        for definition in ROOT_CATEGORIES
    ]


def _flatten_baseline(
    tree: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    nodes: dict[str, dict[str, Any]] = {}
    baseline_parents: dict[str, str] = {}
    for root in tree:
        root_copy = {
            key: copy.deepcopy(value)
            for key, value in root.items()
            if key != "children"
        }
        node_id = str(root_copy["id"])
        nodes[node_id] = root_copy
        baseline_parents[node_id] = ""
        for child in root.get("children") or []:
            child_copy = {
                key: copy.deepcopy(value)
                for key, value in child.items()
                if key != "children"
            }
            child_id = str(child_copy["id"])
            nodes[child_id] = child_copy
            baseline_parents[child_id] = node_id
    return nodes, baseline_parents


def _renumber_tree(tree: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for root_index, root in enumerate(tree, start=1):
        root["order"] = root_index * 10
        for child_index, child in enumerate(root.get("children") or [], start=1):
            child["order"] = child_index * 10
    return tree


def resolve_category_layout(
    baseline: list[dict[str, Any]],
    layout_nodes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """严格合并布局；输入不合法时抛出 ValueError，由调用方决定回退还是报错。"""
    nodes, baseline_parents = _flatten_baseline(baseline)
    explicit: dict[str, tuple[str, int]] = {}
    for raw in layout_nodes or []:
        node_id = str(raw.get("node_id") or raw.get("id") or "").strip()
        if not node_id or node_id not in nodes:
            continue
        parent_id = str(raw.get("parent_id") or "").strip()
        try:
            sort_order = int(raw.get("sort_order") or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"分类 {node_id} 的顺序不合法") from exc
        if sort_order < 0:
            raise ValueError(f"分类 {node_id} 的顺序不能为负数")
        node = nodes[node_id]
        if node.get("node_type") == GROUP_NODE_TYPE:
            if parent_id:
                raise ValueError(f"分组节点 {node_id} 必须留在一级")
        elif parent_id:
            parent = nodes.get(parent_id)
            if not parent or parent.get("node_type") != GROUP_NODE_TYPE:
                raise ValueError(
                    f"内容节点 {node_id} 不能挂到 {parent_id or '空父级'}"
                )
        explicit[node_id] = (parent_id, sort_order)

    has_layout = bool(explicit)
    buckets: dict[str, list[tuple[tuple[int, int, str], str]]] = {}
    for node_id, node in nodes.items():
        if node_id in explicit:
            parent_id, sort_order = explicit[node_id]
            key = (sort_order, int(node.get("order") or 0), str(node.get("name") or ""))
            buckets.setdefault(parent_id, []).append((key, node_id))
            continue
        parent_id = baseline_parents[node_id]
        key = (
            10_000_000 if has_layout else int(node.get("order") or 0),
            int(node.get("order") or 0),
            str(node.get("name") or ""),
        )
        buckets.setdefault(parent_id, []).append((key, node_id))

    children_by_parent: dict[str, list[dict[str, Any]]] = {}
    for parent_id, entries in buckets.items():
        entries.sort(key=lambda item: item[0])
        children_by_parent[parent_id] = [
            copy.deepcopy(nodes[node_id]) for _, node_id in entries
        ]

    tree: list[dict[str, Any]] = []
    for root in children_by_parent.get("", []):
        root_id = str(root["id"])
        root["children"] = children_by_parent.get(root_id, [])
        tree.append(root)

    required_root_ids = {
        node_id
        for node_id, node in nodes.items()
        if node.get("node_type") == GROUP_NODE_TYPE
    }
    actual_root_ids = {str(node["id"]) for node in tree}
    if not required_root_ids.issubset(actual_root_ids):
        raise ValueError("分类布局缺少分组入口")
    return _renumber_tree(tree)


def apply_category_layout(
    baseline: list[dict[str, Any]],
    layout_nodes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """应用人工布局；无效布局回退到规范化后的代码基线。"""
    try:
        return resolve_category_layout(baseline, layout_nodes)
    except ValueError:
        return _renumber_tree(copy.deepcopy(baseline))


def build_effective_category_tree(repo: Any) -> list[dict[str, Any]]:
    baseline = baseline_category_structure(repo)
    layout = repo.get_category_layout()
    return apply_category_layout(baseline, list(layout.get("nodes") or []))


def flatten_category_tree(tree: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把目录树压平为写入布局和展示差异所需的节点列表。"""
    rows: list[dict[str, Any]] = []
    for root_position, root in enumerate(tree, start=1):
        root_row = {
            key: value for key, value in root.items() if key != "children"
        }
        root_row.update(
            {
                "parent_id": "",
                "position": root_position,
                "sort_order": root_position * 10,
            }
        )
        rows.append(root_row)
        for child_position, child in enumerate(root.get("children") or [], start=1):
            child_row = {
                key: value for key, value in child.items() if key != "children"
            }
            child_row.update(
                {
                    "parent_id": str(root["id"]),
                    "position": child_position,
                    "sort_order": child_position * 10,
                }
            )
            rows.append(child_row)
    return rows


def build_category_tree(repo: Any) -> list[dict[str, Any]]:
    effective = (
        repo.effective_category_tree()
        if callable(getattr(repo, "effective_category_tree", None))
        else build_effective_category_tree(repo)
    )
    tree = copy.deepcopy(effective)
    for root in tree:
        root["count"] = repo.scope_count(str(root["id"]))
    return tree
