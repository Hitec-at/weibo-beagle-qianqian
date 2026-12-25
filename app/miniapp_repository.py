"""小程序只读接口与网页只读视图的数据访问层。

本地默认读取 SQLite；微信云托管通过环境变量切换到 MySQL。查询只允许使用
固定 feed、排序和搜索条件，不向数据库暴露原始 SQL。
"""
from __future__ import annotations

import os
import sqlite3
from typing import Any

import config
import store
from filters import like_pattern, search_terms

FEED_LABELS = {
    "home": "全部微博",
    "memes": "全部罪证",
    "fan-memes": "i钱创作",
    "interactions": "互动",
    "mengqian-cp": "萌钱CP",
    "photos": "高清图",
    "entity-aliases": "实体别名",
}

FEED_CATEGORIES = {
    "memes": "memes",
    "fan-memes": "fan_memes",
    "interactions": "interactions",
    "mengqian-cp": "interaction_mengqian_cp",
    "photos": "photos",
    "entity-aliases": "qianqian_aliases",
}

_CONTENT_SCOPE_CATEGORIES = {
    "mengqian-interactions": "interactions",
}

POST_SORTS = {"hot", "latest", "earliest"}
SEARCH_SORTS = {"relevance", "hot", "latest", "earliest"}
MINIAPP_SORTS = {
    "hot": "热门",
    "latest": "最新",
    "earliest": "最早",
}
SEARCH_SORT_LABELS = {
    "relevance": "相关度",
    "hot": "热门",
    "latest": "最新",
    "earliest": "最早",
}

POST_COLUMNS = """
    id, mid, uid, screen_name, created_at, ts, text_plain,
    reposts_count, comments_count, attitudes_count, source,
    is_longtext, is_video, is_live, has_pics, pics_json, retweeted_user,
    raw_json,
    EXISTS (
        SELECT 1 FROM post_categories badge_pc
        WHERE badge_pc.post_id = posts.id
          AND badge_pc.category = 'interaction_mengqian_cp'
    ) AS is_mengqian_cp
"""


class Repository:
    backend_name: str = "sqlite"
    placeholder: str = "?"
    search_like_sql: str = "text_plain LIKE ? ESCAPE '\\'"

    def get_category_layout(self) -> dict:
        return {"revision": 0, "nodes": []}

    def effective_category_tree(self) -> list[dict]:
        cached = getattr(self, "_effective_category_tree_cache", None)
        if cached is None:
            from app.miniapp_catalog import build_effective_category_tree

            cached = build_effective_category_tree(self)
            self._effective_category_tree_cache = cached
        return cached

    def _query_all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict]:
        raise NotImplementedError

    def _query_one(self, sql: str, params: tuple[Any, ...] = ()) -> dict | None:
        rows = self._query_all(sql, params)
        return rows[0] if rows else None

    def _order_sql(self, sort: str, *, alias: str = "") -> str:
        p = f"{alias}." if alias else ""
        engagement = (
            f"({p}attitudes_count + 5 * {p}reposts_count + "
            f"3 * {p}comments_count)"
        )
        if sort == "latest":
            return f"{p}ts DESC, {p}id DESC"
        if sort == "earliest":
            return f"{p}ts ASC, {p}id ASC"
        return f"{engagement} DESC, {p}ts DESC, {p}id DESC"

    def _greatest(self, minimum: int, expression: str) -> str:
        return f"MAX({minimum}, {expression})"

    def _relevance_order(
        self, terms: list[str], *, alias: str = ""
    ) -> tuple[str, tuple[Any, ...]]:
        p = f"{alias}." if alias else ""
        if not terms:
            return self._order_sql("hot", alias=alias), ()
        parts: list[str] = []
        params: list[Any] = []
        phrase = " ".join(terms)
        if phrase:
            phrase_score = (
                f"500 - INSTR(LOWER({p}text_plain), "
                f"LOWER({self.placeholder}))"
            )
            parts.append(
                f"(CASE WHEN INSTR(LOWER({p}text_plain), LOWER({self.placeholder})) > 0 "
                f"THEN 2000 + {self._greatest(0, phrase_score)} ELSE 0 END)"
            )
            params.extend([phrase, phrase])
        for term in terms:
            term_score = (
                f"400 - INSTR(LOWER({p}text_plain), "
                f"LOWER({self.placeholder}))"
            )
            parts.append(
                f"(CASE WHEN INSTR(LOWER({p}text_plain), LOWER({self.placeholder})) > 0 "
                f"THEN {self._greatest(0, term_score)} ELSE 0 END)"
            )
            params.extend([term, term])
            parts.append(
                f"(((LENGTH(LOWER({p}text_plain)) - "
                f"LENGTH(REPLACE(LOWER({p}text_plain), "
                f"LOWER({self.placeholder}), ''))) / "
                f"{self._greatest(1, f'LENGTH({self.placeholder})')}) * 20)"
            )
            params.extend([term, term])
        score = " + ".join(parts)
        return (
            f"({score}) DESC, {self._order_sql('hot', alias=alias)}",
            tuple(params),
        )

    def _search_filter(
        self, query: str, category: str = ""
    ) -> tuple[list[str], str, tuple[Any, ...]]:
        terms = search_terms(query)
        clauses: list[str] = []
        params: list[Any] = []
        for term in terms:
            clauses.append(self.search_like_sql)
            params.append(like_pattern(term))
        where = " AND ".join(clauses) if clauses else "1=0"
        if category:
            scope_where, scope_params = self._scope_where(category)
            where = f"({where}) AND ({scope_where})"
            params.extend(scope_params)
        return terms, where, tuple(params)

    def _scope_where(self, scope: str) -> tuple[str, tuple[Any, ...]]:
        if scope in {"memes", "fan-memes"}:
            tree = self.effective_category_tree()
            group = next(
                (item for item in tree if str(item.get("id") or "") == scope),
                None,
            )
            children = (group or {}).get("children") or []
            if not children:
                return "1=0", ()
            public_alias_keys = {
                str(item["key"]) for item in config.PUBLIC_ENTITY_ALIAS_DEFINITIONS
            }
            meme_slugs: list[str] = []
            alias_keys: list[str] = []
            category_names: list[str] = []
            fallback_clauses: list[str] = []
            fallback_params: list[Any] = []
            for child in children:
                child_id = str(child.get("id") or "")
                if child_id.startswith("meme:"):
                    slug = child_id.split(":", 1)[1].strip()
                    if not slug:
                        raise ValueError("未知分类范围")
                    meme_slugs.append(slug)
                elif child_id.startswith("alias:"):
                    key = child_id.split(":", 1)[1].strip()
                    if not key or key not in public_alias_keys:
                        raise ValueError("未知分类范围")
                    alias_keys.append(key)
                elif child_id in _CONTENT_SCOPE_CATEGORIES:
                    category_names.append(_CONTENT_SCOPE_CATEGORIES[child_id])
                else:
                    child_where, child_params = self._scope_where(child_id)
                    fallback_clauses.append(f"({child_where})")
                    fallback_params.extend(child_params)

            clauses: list[str] = []
            params: list[Any] = []
            if meme_slugs:
                values = tuple(dict.fromkeys(meme_slugs))
                placeholders = ", ".join(self.placeholder for _ in values)
                clauses.append(
                    "posts.id IN (SELECT pm.post_id FROM post_memes pm "
                    f"WHERE pm.meme_slug IN ({placeholders}))"
                )
                params.extend(values)
            if alias_keys:
                values = tuple(dict.fromkeys(alias_keys))
                placeholders = ", ".join(self.placeholder for _ in values)
                clauses.append(
                    "posts.id IN (SELECT pa.post_id FROM post_aliases pa "
                    f"WHERE pa.alias_key IN ({placeholders}))"
                )
                params.extend(values)
            if category_names:
                values = tuple(dict.fromkeys(category_names))
                placeholders = ", ".join(self.placeholder for _ in values)
                clauses.append(
                    "posts.id IN (SELECT pc.post_id FROM post_categories pc "
                    f"WHERE pc.category IN ({placeholders}))"
                )
                params.extend(values)
            clauses.extend(fallback_clauses)
            params.extend(fallback_params)
            if not clauses:
                return "1=0", ()
            return " OR ".join(clauses), tuple(params)
        # 旧花名册范围仅用于兼容已发布客户端和搜索参数，不作为目录节点展示。
        if scope == "qiancun-huaming":
            alias_keys = tuple(
                str(item["key"]) for item in config.PUBLIC_ENTITY_ALIAS_DEFINITIONS
            )
            if not alias_keys:
                return "1=0", ()
            placeholders = ", ".join(self.placeholder for _ in alias_keys)
            return (
                "posts.id IN (SELECT pa.post_id FROM post_aliases pa "
                f"WHERE pa.alias_key IN ({placeholders}))",
                alias_keys,
            )
        if scope == "mengqian-interactions":
            return (
                "EXISTS (SELECT 1 FROM post_categories pc "
                f"WHERE pc.post_id = posts.id AND pc.category = {self.placeholder})",
                ("interactions",),
            )
        if scope.startswith("meme:"):
            slug = scope.split(":", 1)[1].strip()
            if not slug:
                raise ValueError("未知分类范围")
            return (
                "EXISTS (SELECT 1 FROM post_memes pm "
                f"WHERE pm.post_id = posts.id AND pm.meme_slug = {self.placeholder})",
                (slug,),
            )
        if scope.startswith("alias:"):
            key = scope.split(":", 1)[1].strip()
            if not key or key not in {
                item["key"] for item in config.PUBLIC_ENTITY_ALIAS_DEFINITIONS
            }:
                raise ValueError("未知分类范围")
            return (
                "posts.id IN (SELECT pa.post_id FROM post_aliases pa "
                f"WHERE pa.alias_key = {self.placeholder})",
                (key,),
            )
        raise ValueError("未知分类范围")

    def scope_count(self, scope: str) -> int:
        where, params = self._scope_where(scope)
        row = self._query_one(
            f"SELECT COUNT(*) AS count FROM posts WHERE {where}", params
        ) or {}
        return int(row.get("count") or 0)

    def alias_post_counts(self) -> dict[str, int]:
        rows = self._query_all(
            "SELECT alias_key, COUNT(DISTINCT post_id) AS count "
            "FROM post_aliases GROUP BY alias_key"
        )
        return {
            str(row["alias_key"]): int(row.get("count") or 0)
            for row in rows
        }

    def _list_where(
        self, feed: str, meme: str = "", category: str = ""
    ) -> tuple[str, tuple[Any, ...]]:
        if category:
            return self._scope_where(category)
        if meme:
            return (
                "EXISTS (SELECT 1 FROM post_memes pm "
                f"WHERE pm.post_id = posts.id AND pm.meme_slug = {self.placeholder})",
                (meme,),
            )
        category = FEED_CATEGORIES.get(feed)
        if not category:
            return "1=1", ()
        return (
            "EXISTS (SELECT 1 FROM post_categories pc "
            f"WHERE pc.post_id = posts.id AND pc.category = {self.placeholder})",
            (category,),
        )

    def count_list_posts(
        self,
        *,
        feed: str,
        meme: str = "",
        category: str = "",
    ) -> int:
        where, params = self._list_where(feed, meme, category)
        row = self._query_one(
            f"SELECT COUNT(*) AS total FROM posts WHERE {where}", params
        ) or {}
        return int(row.get("total") or 0)

    def list_posts(
        self,
        *,
        feed: str,
        meme: str,
        page: int,
        page_size: int,
        sort: str,
        category: str = "",
    ) -> dict:
        where, params = self._list_where(feed, meme, category)
        total = self.count_list_posts(feed=feed, meme=meme, category=category)
        offset = (page - 1) * page_size
        rows = self._query_all(
            f"SELECT {POST_COLUMNS} FROM posts WHERE {where} "
            f"ORDER BY {self._order_sql(sort)} LIMIT {self.placeholder} OFFSET {self.placeholder}",
            (*params, page_size, offset),
        )
        return {
            "items": rows,
            "total": total,
            "page": page,
            "page_size": page_size,
            "pages": max(1, (total + page_size - 1) // page_size),
            "has_more": offset + len(rows) < total,
        }

    def list_featured_posts(self, limit: int = 5) -> list[dict]:
        size = max(1, min(5, int(limit or 5)))
        return self._query_all(
            "SELECT fp.media_index AS featured_media_index, "
            f"fp.sort_order AS featured_sort_order, {POST_COLUMNS} "
            "FROM featured_posts fp "
            "JOIN posts ON posts.id = fp.post_id "
            "WHERE fp.enabled = 1 "
            "ORDER BY fp.sort_order ASC, fp.post_id ASC "
            f"LIMIT {self.placeholder}",
            (size,),
        )

    def count_search(self, query: str, category: str = "") -> int:
        _, where, params = self._search_filter(query, category)
        row = self._query_one(
            f"SELECT COUNT(*) AS total FROM posts WHERE {where}", params
        ) or {}
        return int(row.get("total") or 0)

    def search_posts(
        self,
        *,
        query: str,
        page: int,
        page_size: int,
        sort: str,
        category: str = "",
    ) -> dict:
        terms, where, params = self._search_filter(query, category)
        total_row = self._query_one(
            f"SELECT COUNT(*) AS total FROM posts WHERE {where}", params
        )
        total = int((total_row or {}).get("total") or 0)
        order_sql, order_params = (
            self._relevance_order(terms)
            if sort == "relevance"
            else (self._order_sql(sort), ())
        )
        offset = (page - 1) * page_size
        rows = self._query_all(
            f"SELECT {POST_COLUMNS} FROM posts WHERE {where} "
            f"ORDER BY {order_sql} LIMIT {self.placeholder} OFFSET {self.placeholder}",
            (*params, *order_params, page_size, offset),
        )
        return {
            "items": rows,
            "total": total,
            "page": page,
            "page_size": page_size,
            "pages": max(1, (total + page_size - 1) // page_size),
            "has_more": offset + len(rows) < total,
        }

    def get_post(self, post_id: str) -> dict | None:
        return self._query_one(
            "SELECT * FROM posts WHERE id = ?", (post_id,)
        )

    def post_labels(self, post_id: str) -> dict:
        categories = self._query_all(
            "SELECT category FROM post_categories WHERE post_id = ? "
            "ORDER BY category",
            (post_id,),
        )
        memes = self._query_all(
            "SELECT m.slug, m.name, m.kind FROM post_memes pm "
            "JOIN memes m ON m.slug = pm.meme_slug "
            "WHERE pm.post_id = ? ORDER BY m.sort_order, m.name",
            (post_id,),
        )
        aliases = self._query_all(
            "SELECT alias_key, matched_term FROM post_aliases "
            "WHERE post_id = ? ORDER BY alias_key",
            (post_id,),
        )
        return {
            "categories": [row["category"] for row in categories],
            "memes": memes,
            "aliases": aliases,
        }

    def list_memes(self, kind: str) -> list[dict]:
        if kind not in {"behavior", "fan_fiction", "family_interaction"}:
            return []
        return self._query_all(
            """
            SELECT m.slug, m.name, m.kind, m.origin, m.explanation, m.boundary,
                   m.sort_order,
                   COUNT(pm.post_id) AS post_count
            FROM memes m
            LEFT JOIN post_memes pm ON pm.meme_slug = m.slug
            WHERE m.kind = ? AND m.status = 'active'
            GROUP BY m.slug, m.name, m.kind, m.origin, m.explanation, m.boundary,
                     m.sort_order
            ORDER BY m.sort_order, m.name
            """,
            (kind,),
        )

    def get_meme(self, slug: str) -> dict | None:
        return self._query_one(
            """
            SELECT slug, name, kind, origin, explanation, boundary,
                   representative_url, representative_post_id
            FROM memes
            WHERE slug = ? AND status = 'active'
            """,
            (slug,),
        )

    def category_counts(self) -> dict[str, int]:
        rows = self._query_all(
            "SELECT category, COUNT(*) AS count FROM post_categories GROUP BY category"
        )
        return {str(row["category"]): int(row["count"]) for row in rows}

    def time_range(self) -> dict:
        row = self._query_one(
            "SELECT MIN(ts) AS min_ts, MAX(ts) AS max_ts FROM posts WHERE ts > 0"
        ) or {}
        return {
            "min_ts": int(row["min_ts"]) if row.get("min_ts") is not None else None,
            "max_ts": int(row["max_ts"]) if row.get("max_ts") is not None else None,
        }

    def count_posts(self) -> int:
        row = self._query_one("SELECT COUNT(*) AS count FROM posts") or {}
        return int(row.get("count") or 0)


class SQLiteRepository(Repository):
    def _query_all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict]:
        conn = store.connect()
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(sql, params).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def get_category_layout(self) -> dict:
        cached = getattr(self, "_category_layout_cache", None)
        if cached is not None:
            return cached
        conn = store.connect()
        try:
            try:
                state = conn.execute(
                    "SELECT revision FROM miniapp_category_layout_state "
                    "WHERE id = 1"
                ).fetchone()
                rows = conn.execute(
                    "SELECT node_id, parent_id, sort_order "
                    "FROM miniapp_category_layout "
                    "ORDER BY parent_id, sort_order, node_id"
                ).fetchall()
            except sqlite3.OperationalError:
                layout = {"revision": 0, "nodes": []}
            else:
                layout = {
                    "revision": int(state["revision"]) if state else 0,
                    "nodes": [
                        {
                            "node_id": str(row["node_id"]),
                            "parent_id": str(row["parent_id"] or ""),
                            "sort_order": int(row["sort_order"] or 0),
                        }
                        for row in rows
                    ],
                }
        finally:
            conn.close()
        self._category_layout_cache = layout
        return layout


class MySQLRepository(Repository):
    backend_name: str = "mysql"
    placeholder = "%s"
    search_like_sql = "text_plain LIKE %s"

    def _greatest(self, minimum: int, expression: str) -> str:
        return f"GREATEST({minimum}, {expression})"

    def _mysql_sql(self, sql: str) -> str:
        return sql.replace("?", "%s")

    def _connect(self):
        try:
            import pymysql
            from pymysql.cursors import DictCursor
        except ImportError as exc:
            raise RuntimeError("MySQL 模式需要安装 PyMySQL") from exc
        password = os.environ.get("MINIAPP_DB_PASSWORD", "")
        if not password:
            raise RuntimeError("缺少 MINIAPP_DB_PASSWORD")
        return pymysql.connect(
            host=os.environ.get("MINIAPP_DB_HOST", ""),
            port=int(os.environ.get("MINIAPP_DB_PORT", "3306")),
            user=os.environ.get("MINIAPP_DB_USER", ""),
            password=password,
            database=os.environ.get("MINIAPP_DB_NAME", ""),
            charset="utf8mb4",
            cursorclass=DictCursor,
            autocommit=False,
            connect_timeout=int(os.environ.get("MINIAPP_DB_CONNECT_TIMEOUT", "8")),
            read_timeout=int(os.environ.get("MINIAPP_DB_READ_TIMEOUT", "10")),
            write_timeout=int(os.environ.get("MINIAPP_DB_WRITE_TIMEOUT", "10")),
        )

    def _query_all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict]:
        conn = self._connect()
        try:
            with conn.cursor() as cursor:
                cursor.execute(self._mysql_sql(sql), params)
                return list(cursor.fetchall())
        finally:
            conn.close()

    def get_category_layout(self) -> dict:
        cached = getattr(self, "_category_layout_cache", None)
        if cached is not None:
            return cached
        conn = self._connect()
        try:
            with conn.cursor() as cursor:
                try:
                    cursor.execute(
                        "SELECT revision FROM miniapp_category_layout_state "
                        "WHERE id = 1"
                    )
                    state = cursor.fetchone()
                    cursor.execute(
                        "SELECT node_id, parent_id, sort_order "
                        "FROM miniapp_category_layout "
                        "ORDER BY parent_id, sort_order, node_id"
                    )
                    rows = cursor.fetchall()
                except Exception as exc:
                    code = exc.args[0] if getattr(exc, "args", None) else None
                    if code != 1146:
                        raise
                    layout = {"revision": 0, "nodes": []}
                else:
                    layout = {
                        "revision": int((state or {}).get("revision") or 0),
                        "nodes": [
                            {
                                "node_id": str(row["node_id"]),
                                "parent_id": str(row["parent_id"] or ""),
                                "sort_order": int(row["sort_order"] or 0),
                            }
                            for row in rows
                        ],
                    }
        finally:
            conn.close()
        self._category_layout_cache = layout
        return layout


def get_repository() -> Repository:
    if os.environ.get("MINIAPP_DB_BACKEND", "sqlite").strip().lower() == "mysql":
        return MySQLRepository()
    return SQLiteRepository()
