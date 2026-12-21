"""每日数据任务清单与统一人审材料。"""
from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import config
import store
from weibo_links import markdown_link, original_url

ROOT = Path(__file__).resolve().parent
CST = timezone(timedelta(hours=8))
MANIFEST_SCHEMA_VERSION = 2
PROPOSAL_SCHEMA_VERSION = "semantic-proposals-v1"
PROPOSAL_KINDS = {
    "entity_alias",
    "search_term",
    "category_boundary",
    "subcategory",
    "new_category",
    "semantic_document",
}


def _write_json(path: Path, payload: dict | list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def capture_classification_counts(connection=None) -> dict:
    """Capture category and N宗罪 association counts for delta reporting."""
    own_connection = connection is None
    if connection is None:
        store.init_db()
        connection = store.connect()
    try:
        category_rows = connection.execute(
            """
            SELECT category, COUNT(*) AS associations,
                   COUNT(DISTINCT post_id) AS unique_posts
            FROM post_categories
            GROUP BY category
            ORDER BY category
            """
        ).fetchall()
        meme_rows = connection.execute(
            """
            SELECT meme_slug, COUNT(*) AS associations,
                   COUNT(DISTINCT post_id) AS unique_posts
            FROM post_memes
            GROUP BY meme_slug
            ORDER BY meme_slug
            """
        ).fetchall()
        alias_rows = connection.execute(
            """
            SELECT alias_key, COUNT(*) AS associations,
                   COUNT(DISTINCT post_id) AS unique_posts
            FROM post_aliases
            GROUP BY alias_key
            ORDER BY alias_key
            """
        ).fetchall()
    finally:
        if own_connection:
            connection.close()

    return {
        "categories": {
            str(row["category"]): {
                "associations": int(row["associations"]),
                "unique_posts": int(row["unique_posts"]),
            }
            for row in category_rows
        },
        "memes": {
            str(row["meme_slug"]): {
                "associations": int(row["associations"]),
                "unique_posts": int(row["unique_posts"]),
            }
            for row in meme_rows
        },
        "aliases": {
            str(row["alias_key"]): {
                "associations": int(row["associations"]),
                "unique_posts": int(row["unique_posts"]),
            }
            for row in alias_rows
        },
    }


def _validated_count_map(value, label: str) -> dict[str, dict[str, int]]:
    if value in (None, {}):
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{label} 必须是对象")
    normalized = {}
    for key in sorted(value):
        counts = value[key]
        if not isinstance(counts, dict):
            raise ValueError(f"{label}.{key} 必须是对象")
        associations = int(counts.get("associations") or 0)
        unique_posts = int(counts.get("unique_posts") or 0)
        if associations < 0 or unique_posts < 0:
            raise ValueError(f"{label}.{key} 不能为负数")
        normalized[str(key)] = {
            "associations": associations,
            "unique_posts": unique_posts,
        }
    return normalized


def _validated_classification_counts(
    value,
) -> dict[str, dict[str, dict[str, int]]]:
    if value in (None, {}):
        return {"categories": {}, "memes": {}, "aliases": {}}
    if not isinstance(value, dict):
        raise ValueError("classification_counts 必须是对象")
    return {
        "categories": _validated_count_map(
            value.get("categories"), "classification_counts.categories"
        ),
        "memes": _validated_count_map(
            value.get("memes"), "classification_counts.memes"
        ),
        "aliases": _validated_count_map(
            value.get("aliases"), "classification_counts.aliases"
        ),
    }


def _delta_rows(
    before: dict[str, dict[str, int]],
    after: dict[str, dict[str, int]],
    key_name: str,
) -> list[dict]:
    rows = []
    for key in sorted(set(before) | set(after)):
        previous = before.get(key, {})
        current = after.get(key, {})
        before_associations = int(previous.get("associations") or 0)
        after_associations = int(current.get("associations") or 0)
        before_posts = int(previous.get("unique_posts") or 0)
        after_posts = int(current.get("unique_posts") or 0)
        rows.append(
            {
                key_name: key,
                "before_associations": before_associations,
                "after_associations": after_associations,
                "association_delta": after_associations - before_associations,
                "before_unique_posts": before_posts,
                "after_unique_posts": after_posts,
                "unique_posts_delta": after_posts - before_posts,
            }
        )
    return rows


def classification_deltas(before: dict, after: dict) -> dict:
    """Return signed deltas for categories and N宗罪 meme associations."""
    previous = _validated_classification_counts(before)
    current = _validated_classification_counts(after)
    return {
        "category_deltas": _delta_rows(
            previous["categories"], current["categories"], "category"
        ),
        "meme_deltas": _delta_rows(
            previous["memes"], current["memes"], "meme_slug"
        ),
        "alias_deltas": _delta_rows(
            previous["aliases"], current["aliases"], "alias_key"
        ),
    }


def write_run_manifest(output_dir: str | Path, state: dict) -> dict:
    """校验并写入每日任务完成清单。"""
    if state.get("status") not in {"success", "failed"}:
        raise ValueError("status 必须是 success 或 failed")
    if not str(state.get("stamp") or "").strip():
        raise ValueError("stamp 不能为空")
    if not isinstance(state.get("request_ledger"), dict):
        raise ValueError("request_ledger 必须是对象")
    if not isinstance(state.get("data"), dict):
        raise ValueError("data 必须是对象")

    before_counts = state.get("classification_before") or {}
    after_counts = state.get("classification_after") or {}
    has_before = before_counts not in ({}, None)
    has_after = after_counts not in ({}, None)
    if state["status"] == "success" and bool(has_before) != bool(has_after):
        raise ValueError(
            "成功清单必须同时提供 classification_before 和 classification_after"
        )
    checked_before = _validated_classification_counts(before_counts)
    checked_after = _validated_classification_counts(after_counts)
    deltas = (
        classification_deltas(checked_before, checked_after)
        if has_before and has_after
        else {
            "category_deltas": [],
            "meme_deltas": [],
            "alias_deltas": [],
        }
    )

    request_ledger = state["request_ledger"]
    used = int(request_ledger.get("used") or 0)
    limit = int(request_ledger.get("limit") or 1000)
    if used < 0 or limit <= 0 or used > limit:
        raise ValueError("request_ledger 必须满足 0 <= used <= limit")

    manifest = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "stamp": str(state["stamp"]),
        "status": state["status"],
        "started_at": str(state.get("started_at") or ""),
        "finished_at": str(state.get("finished_at") or ""),
        "request_ledger": {
            "used": used,
            "limit": limit,
            "remaining": limit - used,
            "by_category": request_ledger.get("by_category") or {},
        },
        "data": state["data"],
        "baseline": state.get("baseline") or {},
        "artifacts": state.get("artifacts") or {},
        "classification_counts": {
            "before": checked_before if has_before else {},
            "after": checked_after if has_after else {},
        },
        "classification": state.get("classification") or {},
        "stages": state.get("stages") or {},
        **deltas,
        "failed_stage": state.get("failed_stage") or "",
        "error": state.get("error") or "",
    }
    if manifest["status"] == "success":
        data = manifest["data"]
        if str(data.get("target") or "").strip().lower() != "mysql":
            raise ValueError("成功清单必须记录 data.target=mysql")
        for key in ("posts", "comments"):
            value = data.get(key)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"成功清单缺少有效的 data.{key}")
        if not str((manifest["baseline"] or {}).get("version") or "").strip():
            raise ValueError("成功清单缺少 baseline.version")
    else:
        if not manifest["failed_stage"]:
            raise ValueError("失败清单必须提供 failed_stage")

    path = Path(output_dir) / "run-manifest.json"
    _write_json(path, manifest)
    return {"path": str(path), "status": manifest["status"]}


def _validate_evidence(evidence: list, proposal_key: str) -> list[dict]:
    if not evidence:
        raise ValueError(f"{proposal_key} 至少需要一条证据")
    normalized = []
    for item in evidence:
        if not isinstance(item, dict):
            raise ValueError(f"{proposal_key} 的证据必须是对象")
        post_id = str(item.get("post_id") or "").strip()
        if not post_id:
            raise ValueError(f"{proposal_key} 的证据缺少 post_id")
        normalized.append(
            {
                "post_id": post_id,
                "comment_id": str(item.get("comment_id") or ""),
                "quote": str(item.get("quote") or ""),
                "url": original_url({"id": post_id}),
            }
        )
    return normalized


def load_semantic_proposals(path: str | Path) -> list[dict]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    proposals = payload.get("proposals") if isinstance(payload, dict) else payload
    if not isinstance(proposals, list):
        raise ValueError("语义建议文件必须包含 proposals 数组")

    seen: set[str] = set()
    normalized = []
    for raw in proposals:
        if not isinstance(raw, dict):
            raise ValueError("每条语义建议必须是对象")
        key = str(raw.get("proposal_key") or "").strip()
        kind = str(raw.get("kind") or "").strip()
        title = str(raw.get("title") or "").strip()
        target = str(raw.get("target") or "").strip()
        change = raw.get("proposed_change")
        confidence = float(raw.get("confidence"))
        if not key or key in seen:
            raise ValueError("proposal_key 不能为空或重复")
        if kind not in PROPOSAL_KINDS:
            raise ValueError(f"{key} 的建议类型无效：{kind}")
        if not title or not target or change in ("", None, {}, []):
            raise ValueError(f"{key} 缺少 title、target 或 proposed_change")
        if not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError(f"{key} 的 confidence 必须在 0–1 之间")
        seen.add(key)
        normalized.append(
            {
                "proposal_key": key,
                "kind": kind,
                "title": title,
                "target": target,
                "proposed_change": change,
                "reason": str(raw.get("reason") or ""),
                "confidence": confidence,
                "evidence": _validate_evidence(raw.get("evidence") or [], key),
                "status": "pending",
            }
        )
    return normalized


def _review_markdown(
    stamp: str,
    human_items: list[dict],
    proposals: list[dict],
) -> str:
    lines = [
        f"# 每日统一人审清单（{stamp}）",
        "",
        "说明：规则、分类和文档建议只供审核，不会自动应用。",
        "",
        f"## 第一部分：待确认微博（{len(human_items)}）",
        "",
    ]
    for item in human_items:
        evidence = item.get("evidence")
        if evidence is None:
            try:
                evidence = json.loads(item.get("evidence_json") or "[]")
            except ValueError:
                evidence = item.get("evidence_json") or ""
        post_link = markdown_link(
            item["post_id"], item.get("url") or ""
        )
        lines.extend(
            [
                f"- {post_link} · `{item['candidate_key']}` · "
                f"{item.get('meme_slug') or ''} · 置信度 "
                f"{float(item.get('confidence') or 0):.2f}",
                f"  - 理由：{item.get('reason') or ''}",
                f"  - 证据：`{json.dumps(evidence, ensure_ascii=False)}`",
            ]
        )
    if not human_items:
        lines.append("无。")

    lines.extend(["", f"## 第二部分：规则与内容建议（{len(proposals)}）", ""])
    for proposal in proposals:
        evidence = "、".join(
            (
                f"[微博原文（{item['post_id']}"
                + (f"/{item['comment_id']}" if item["comment_id"] else "")
                + f"）]({item['url']})"
                if item.get("url")
                else (
                    item["post_id"]
                    + (
                        f"/{item['comment_id']}"
                        if item["comment_id"]
                        else ""
                    )
                )
            )
            for item in proposal["evidence"]
        )
        lines.extend(
            [
                f"### {proposal['title']}",
                "",
                f"- 编号：`{proposal['proposal_key']}`",
                f"- 类型：`{proposal['kind']}`",
                f"- 对象：`{proposal['target']}`",
                f"- 建议：{json.dumps(proposal['proposed_change'], ensure_ascii=False)}",
                f"- 理由：{proposal['reason']}",
                f"- 证据：{evidence}",
                f"- 置信度：{proposal['confidence']:.2f}",
                "",
            ]
        )
    if not proposals:
        lines.append("无。")
    lines.append("")
    return "\n".join(lines)


def build_review_dossier(
    candidate_dir: str | Path,
    output_dir: str | Path,
    stamp: str,
    proposals_path: str | Path | None = None,
    manifest_path: str | Path | None = None,
    post_lookup=None,
) -> dict:
    """合并待确认微博和语义建议，生成统一人审清单。"""
    post_lookup = post_lookup or store.get_post
    human_path = Path(candidate_dir) / "human-review.json"
    grouped = (
        json.loads(human_path.read_text(encoding="utf-8"))
        if human_path.exists()
        else {}
    )
    human_items = [
        item
        for items in grouped.values()
        for item in (items if isinstance(items, list) else [])
    ]
    for item in human_items:
        post = post_lookup(str(item.get("post_id") or "")) or {}
        item["url"] = (
            original_url(post)
            or item.get("url")
            or original_url({"id": item.get("post_id")})
        )
    proposals = (
        load_semantic_proposals(proposals_path) if proposals_path else []
    )
    for proposal in proposals:
        for evidence in proposal["evidence"]:
            post = post_lookup(str(evidence["post_id"])) or {}
            evidence["url"] = (
                original_url(post)
                or evidence.get("url")
                or original_url({"id": evidence["post_id"]})
            )
    manifest = (
        json.loads(Path(manifest_path).read_text(encoding="utf-8"))
        if manifest_path
        else {}
    )
    payload = {
        "schema_version": "daily-review-v1",
        "stamp": stamp,
        "run_manifest": manifest,
        "human_candidates": human_items,
        "semantic_proposals": proposals,
    }
    output = Path(output_dir)
    json_path = output / "daily-review.json"
    markdown_path = output / "daily-review.md"
    _write_json(json_path, payload)
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.write_text(
        _review_markdown(stamp, human_items, proposals),
        encoding="utf-8",
    )
    return {
        "human_candidates": len(human_items),
        "semantic_proposals": len(proposals),
        "json": str(json_path),
        "markdown": str(markdown_path),
    }


def _request_ledger_state(request_day: str) -> dict:
    try:
        stats = store.weibo_request_stats(request_day)
    except Exception:
        stats = {"total": 0, "categories": {}}
    return {
        "used": int(stats.get("total") or 0),
        "limit": int(config.DAILY_MAX_REQUESTS),
        "by_category": stats.get("categories") or {},
    }


def _write_preview(path: Path, payload: dict) -> None:
    _write_json(path, payload)


def run_daily_pipeline(
    *,
    output_dir: str | Path | None = None,
    stamp: str = "",
    fetch: bool = False,
    fetch_comments: bool = False,
    fetch_mode: str = "auto",
    resume: bool = False,
    max_requests: int = 800,
    comment_limit: int = 20,
    candidate_count: int = 12,
    apply_mysql: bool = False,
    allow_large_delete: bool = False,
    reclassify_all: bool = False,
    db_env_file: str | Path | None = None,
    batch_id: str = "",
) -> dict:
    """运行每日运营编排；默认不联网、不写生产 MySQL。"""
    stamp = stamp.strip() or datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )
    output = Path(output_dir) if output_dir else ROOT / "dist" / "daily-ops" / stamp
    output.mkdir(parents=True, exist_ok=True)
    request_day = datetime.now(CST).date().isoformat()
    batch_id = batch_id.strip() or f"daily-sync-{stamp}"
    started_at = datetime.now(timezone.utc).isoformat()
    stages: dict[str, dict] = {}
    stage = "config"
    classification_before: dict = {}
    classification_after: dict = {}
    classification_info: dict = {}
    state: dict = {
        "stamp": stamp,
        "status": "failed",
        "started_at": started_at,
        "request_ledger": _request_ledger_state(request_day),
        "data": {"target": "mysql", "posts": 0, "comments": 0},
        "artifacts": {"output": str(output)},
    }
    try:
        if not 1 <= max_requests <= config.DAILY_MAX_REQUESTS:
            raise ValueError(
                f"max_requests 必须在 1 到 {config.DAILY_MAX_REQUESTS} 之间"
            )
        if fetch_mode not in {"auto", "snapshot", "incremental"}:
            raise ValueError("fetch_mode 只能是 auto、snapshot 或 incremental")
        if db_env_file:
            import mysql_import

            mysql_import.load_mysql_env_file(db_env_file)
            stages["environment"] = {"status": "loaded"}
        else:
            stages["environment"] = {"status": "process-env"}

        import baseline
        import candidate_review
        import classify
        import comment_pilot
        import memes
        import mysql_sync

        stage = "init"
        store.init_db()
        classification_before = capture_classification_counts()

        stage = "fetch"
        if fetch:
            import fetch_weibo

            try:
                fetch_weibo.run(
                    fetch_mode,
                    resume=bool(resume or fetch_mode == "auto"),
                    limit=None,
                    max_requests=max_requests,
                )
                stages["fetch"] = {"status": "success"}
            except fetch_weibo.StageBudgetExhausted as exc:
                stages["fetch"] = {
                    "status": "budget_exhausted",
                    "message": str(exc),
                }
        else:
            stages["fetch"] = {"status": "skipped"}

        stage = "baseline"
        baseline_version = f"baseline-{stamp}"
        baseline.build(baseline_version)
        stages["baseline"] = {
            "status": "success",
            "version": baseline_version,
        }

        stage = "classification"
        classification_result = classify.run_daily(all_posts=reclassify_all)
        classification_info = {
            "rules_fingerprint": classification_result.get(
                "rules_fingerprint", ""
            ),
            "full_reclassification": bool(
                classification_result.get("full_reclassification")
            ),
        }
        stages["classification"] = {
            "status": "success",
            "processed": int(classification_result.get("processed") or 0),
            **classification_info,
        }

        stage = "candidate_review"
        candidate_dir = output / "candidate-review"
        candidate_manifest = candidate_review.export_batches(
            candidate_dir,
            limit=150,
            batch_size=50,
        )
        human_review = candidate_review.export_human_review(candidate_dir)
        stages["candidate_review"] = {
            "status": "success",
            "pending": int(candidate_manifest.get("total_pending") or 0),
            "batches": len(candidate_manifest.get("batches") or []),
        }

        stage = "comments"
        comment_posts = comment_pilot.select_posts(
            limit=comment_limit,
            strategy="candidate-first",
            candidate_count=candidate_count,
        )
        comment_fetch_result: dict = {"skipped": not fetch_comments}
        if fetch_comments:
            comment_fetch_result = comment_pilot.fetch(comment_posts)
        comment_export = comment_pilot.export(
            comment_posts,
            output / "comment-pilot",
            strategy="candidate-first",
        )
        stages["comments"] = {
            "status": "success" if not fetch_comments else "fetched",
            "selected": len(comment_posts),
            "fetch": comment_fetch_result,
        }

        classification_after = capture_classification_counts()

        stage = "mysql_sync"
        sync_result = mysql_sync.sync_sqlite(
            store.DB_PATH,
            apply=apply_mysql,
            batch_id=batch_id,
            allow_large_delete=allow_large_delete,
        )
        stages["mysql_sync"] = {
            "status": sync_result["mode"],
            "totals": sync_result["totals"],
        }

        artifacts = {
            "output": str(output),
            "comment_pilot": comment_export,
            "candidate_review": candidate_manifest,
            "human_review": human_review,
            "daily_review": {
                "json": str(output / "daily-review" / "daily-review.json"),
                "markdown": str(output / "daily-review" / "daily-review.md"),
            },
            "mysql_sync": {
                "batch_id": batch_id,
                "mode": sync_result["mode"],
                "totals": sync_result["totals"],
            },
        }

        if not apply_mysql:
            preview_path = output / "run-preview.json"
            _write_preview(
                preview_path,
                {
                    "schema_version": "daily-preview-v1",
                    "stamp": stamp,
                    "status": "dry-run",
                    "started_at": started_at,
                    "finished_at": datetime.now(timezone.utc).isoformat(),
                    "request_day": request_day,
                    "request_ledger": _request_ledger_state(request_day),
                    "stages": stages,
                    "classification_before": classification_before,
                    "classification_after": classification_after,
                    "classification": classification_info,
                    "mysql_sync": sync_result,
                    "artifacts": artifacts,
                },
            )
            return {
                "status": "dry-run",
                "output": str(output),
                "preview": str(preview_path),
                "stages": stages,
            }

        state.update(
            {
                "status": "success",
                "finished_at": datetime.now(timezone.utc).isoformat(),
                "request_ledger": _request_ledger_state(request_day),
                "data": {
                    "target": "mysql",
                    "posts": int(sync_result["target_counts"]["posts"]),
                    "comments": int(sync_result["target_counts"]["comments"]),
                },
                "baseline": {"version": baseline_version},
                "artifacts": artifacts,
                "classification_before": classification_before,
                "classification_after": classification_after,
                "classification": classification_info,
                "stages": stages,
            }
        )
        manifest_result = write_run_manifest(output, state)
        stage = "daily_review"
        daily_review = build_review_dossier(
            candidate_dir,
            output / "daily-review",
            stamp,
            manifest_path=manifest_result["path"],
        )
        return {
            "status": "success",
            "output": str(output),
            "manifest": manifest_result["path"],
            "daily_review": daily_review,
            "mysql_sync": {
                "batch_id": batch_id,
                "totals": sync_result["totals"],
            },
        }
    except Exception as exc:
        if not classification_after and classification_before:
            try:
                classification_after = capture_classification_counts()
            except Exception:
                pass
        state.update(
            {
                "status": "failed",
                "finished_at": datetime.now(timezone.utc).isoformat(),
                "request_ledger": _request_ledger_state(request_day),
                "classification_before": classification_before,
                "classification_after": classification_after,
                "classification": classification_info,
                "stages": {
                    **stages,
                    stage: {"status": "failed", "error": str(exc)},
                },
                "failed_stage": stage,
                "error": f"{type(exc).__name__}: {exc}",
            }
        )
        try:
            failure_manifest = write_run_manifest(output, state)
            manifest_path = failure_manifest["path"]
        except Exception as manifest_exc:
            manifest_path = ""
            state["error"] = (
                f"{state['error']}; 失败清单写入失败："
                f"{type(manifest_exc).__name__}: {manifest_exc}"
            )
        return {
            "status": "failed",
            "output": str(output),
            "manifest": manifest_path,
            "failed_stage": stage,
            "error": state["error"],
        }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="每日任务清单与人审材料")
    sub = parser.add_subparsers(dest="command", required=True)

    manifest = sub.add_parser("manifest", help="生成每日任务完成清单")
    manifest.add_argument("--output", required=True)
    manifest.add_argument("--state", required=True, help="任务状态 JSON")

    counts = sub.add_parser("counts", help="采集当前分类和 N宗罪关联数量")
    counts.add_argument("--output", required=True)

    review = sub.add_parser("review", help="生成统一人审清单")
    review.add_argument("--candidate-dir", required=True)
    review.add_argument("--output", required=True)
    review.add_argument("--stamp", required=True)
    review.add_argument("--proposals", default=None)
    review.add_argument("--manifest", default=None)

    run = sub.add_parser(
        "run",
        help="执行每日抓取、分类、审核材料与 MySQL 增量同步（默认只读）",
    )
    run.add_argument("--output", default=None, help="运行产物目录")
    run.add_argument("--stamp", default="", help="运行标识，默认当前 UTC 时间")
    run.add_argument("--fetch", action="store_true", help="执行微博抓取")
    run.add_argument(
        "--fetch-comments",
        action="store_true",
        help="执行候选优先评论首页抓取",
    )
    run.add_argument(
        "--fetch-mode",
        choices=("auto", "snapshot", "incremental"),
        default="auto",
    )
    run.add_argument("--resume", action="store_true")
    run.add_argument("--max-requests", type=int, default=800)
    run.add_argument("--comment-limit", type=int, default=20)
    run.add_argument("--candidate-count", type=int, default=12)
    run.add_argument(
        "--apply-mysql",
        action="store_true",
        help="把增量同步结果正式写入生产 MySQL",
    )
    run.add_argument(
        "--allow-large-delete",
        action="store_true",
        help="允许核心表删除或超过默认阈值的派生表删除",
    )
    run.add_argument(
        "--reclassify-all",
        action="store_true",
        help="本次强制重分类全部微博",
    )
    run.add_argument(
        "--db-env-file",
        default=None,
        help="只读取 MINIAPP_DB_* 变量的本地私有文件",
    )
    run.add_argument("--batch-id", default="")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "manifest":
        state = json.loads(Path(args.state).read_text(encoding="utf-8"))
        result = write_run_manifest(args.output, state)
    elif args.command == "counts":
        counts = capture_classification_counts()
        output = Path(args.output)
        _write_json(output, counts)
        result = {
            "path": str(output),
            "categories": len(counts["categories"]),
            "memes": len(counts["memes"]),
            "aliases": len(counts["aliases"]),
        }
    elif args.command == "review":
        result = build_review_dossier(
            args.candidate_dir,
            args.output,
            args.stamp,
            proposals_path=args.proposals,
            manifest_path=args.manifest,
        )
    else:
        result = run_daily_pipeline(
            output_dir=args.output,
            stamp=args.stamp,
            fetch=args.fetch,
            fetch_comments=args.fetch_comments,
            fetch_mode=args.fetch_mode,
            resume=args.resume,
            max_requests=args.max_requests,
            comment_limit=args.comment_limit,
            candidate_count=args.candidate_count,
            apply_mysql=args.apply_mysql,
            allow_large_delete=args.allow_large_delete,
            reclassify_all=args.reclassify_all,
            db_env_file=args.db_env_file,
            batch_id=args.batch_id,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("status") != "failed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
