"""Stage evaluation publication and revision-based correction."""

import json
import math
import sqlite3
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from aqp.stage_scoring import stage_portrait


def missing_formal_rules(db: sqlite3.Connection) -> list[str]:
    """Return names of formal rules required before formal publication."""
    _ = db
    return ["阶段评价规则", "科研成果折算规则"]


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "student_id": row["student_id"],
        "cycle": row["cycle"],
        "version": row["version"],
        "is_current": bool(row["is_current"]),
        "mode": row["mode"],
        "caliber": row["caliber"],
        "rule_version": row["rule_version"],
        "total": row["total"],
        "research_weighted_total": row["research_weighted_total"],
        "snapshot": json.loads(row["snapshot"]),
        "published_by": row["published_by"],
        "published_at": row["published_at"],
        "parent_id": row["parent_id"],
        "correction_reason": row["correction_reason"],
        "corrected_by": row["corrected_by"],
        "corrected_at": row["corrected_at"],
        "diff_summary": json.loads(row["diff_summary"]),
    }


def publication_history(
    db: sqlite3.Connection, student_id: int, cycle: str
) -> list[dict[str, Any]]:
    rows = db.execute(
        """SELECT * FROM stage_evaluation_publications
           WHERE student_id=? AND cycle=?
           ORDER BY version DESC""",
        (student_id, cycle),
    ).fetchall()
    return [_row_to_dict(row) for row in rows]


def current_publication(
    db: sqlite3.Connection, student_id: int, cycle: str
) -> dict[str, Any] | None:
    row = db.execute(
        """SELECT * FROM stage_evaluation_publications
           WHERE student_id=? AND cycle=? AND is_current=1
           ORDER BY version DESC LIMIT 1""",
        (student_id, cycle),
    ).fetchone()
    return _row_to_dict(row) if row is not None else None


def live_stage_portrait(
    db: sqlite3.Connection, actor: int, student_id: int, portrait: dict[str, Any],
    publication: dict[str, Any] | None,
) -> dict[str, Any]:
    if publication is None:
        return portrait
    snapshot = publication["snapshot"]
    if snapshot.get("params_version", 0) == portrait["params_version"]:
        return snapshot
    corrections = snapshot.get("corrections", {})
    if not corrections:
        return portrait
    return stage_portrait(
        db, actor, student_id, portrait["cycle"],
        corrected_progress_score=corrections.get("progress_score"),
        corrected_thesis_score=corrections.get("thesis_score"),
    ) or portrait


def publication_block(
    db: sqlite3.Connection, student_id: int, cycle: str, *, restricted: bool
) -> dict[str, Any]:
    missing = missing_formal_rules(db)
    history = [] if restricted else publication_history(db, student_id, cycle)
    current = next((item for item in history if item["is_current"]), None)
    return {
        "publication_caliber": current["caliber"] if current else "模拟口径",
        "publication_missing_rules": missing,
        "publication_can_publish_formal": len(missing) == 0,
        "publication_current": current,
        "publication_history": history,
    }


def publish_stage_evaluation(
    db: sqlite3.Connection,
    actor: dict[str, Any],
    student_id: int,
    cycle: str,
    mode: str,
    reason: str,
    corrected_progress_score: float | None,
    corrected_thesis_score: float | None,
) -> dict[str, Any]:
    if mode == "formal":
        missing = missing_formal_rules(db)
        if missing:
            raise HTTPException(
                422,
                f"缺少已批准的正式规则版本：{'、'.join(missing)}；当前仅可模拟试算",
            )

    prev = current_publication(db, student_id, cycle)
    if prev is not None and not reason.strip():
        raise HTTPException(422, "更正已发布评价必须填写更正原因")

    corrections = dict(prev["snapshot"].get("corrections", {})) if prev else {}
    for field, score in (
        ("progress_score", corrected_progress_score),
        ("thesis_score", corrected_thesis_score),
    ):
        if score is not None:
            if not math.isfinite(score) or not 0 <= score <= 100:
                raise HTTPException(422, f"{field} 更正分必须为 0–100 之间的有限数值")
            corrections[field] = score

    portrait = stage_portrait(
        db, actor["id"], student_id, cycle,
        corrected_progress_score=corrections.get("progress_score"),
        corrected_thesis_score=corrections.get("thesis_score"),
    )
    if portrait is None:
        raise HTTPException(404, "暂无阶段试算")
    if portrait.get("thesis_restricted") or portrait.get("research_restricted"):
        raise HTTPException(403, "当前账号缺少部分论文或科研材料查看权限，不能发布或更正全局评价快照")
    portrait["corrections"] = corrections

    caliber = "正式口径" if mode == "formal" else "模拟口径"
    now_iso = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
    version = (prev["version"] + 1) if prev is not None else 1
    diff_summary: dict[str, Any] = {}
    if prev is not None:
        diff_summary = {
            "before_total": prev["total"],
            "after_total": portrait["total"],
            "before_research_weighted_total": prev["research_weighted_total"],
            "after_research_weighted_total": portrait["research_weighted_total"],
        }
        db.execute(
            "UPDATE stage_evaluation_publications SET is_current=0 WHERE id=?",
            (prev["id"],),
        )

    db.execute(
        """INSERT INTO stage_evaluation_publications
           (student_id, cycle, version, is_current, mode, caliber, rule_version,
            total, research_weighted_total, snapshot, published_by_id, published_by,
            published_at, parent_id, correction_reason, corrected_by, corrected_at, diff_summary)
           VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            student_id,
            cycle,
            version,
            mode,
            caliber,
            portrait["rule_version"],
            portrait["total"],
            portrait["research_weighted_total"],
            json.dumps(portrait, ensure_ascii=False),
            actor["id"],
            actor["username"],
            now_iso,
            prev["id"] if prev is not None else None,
            reason.strip() if prev is not None else "",
            actor["username"] if prev is not None else "",
            now_iso if prev is not None else "",
            json.dumps(diff_summary, ensure_ascii=False),
        ),
    )
    return publication_block(
        db, student_id, cycle,
        restricted=portrait["thesis_restricted"] or bool(portrait["research_restricted"]),
    )
