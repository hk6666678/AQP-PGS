"""Stage evaluation publication and revision-based correction."""

import json
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException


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


def publication_block(
    db: sqlite3.Connection, student_id: int, cycle: str
) -> dict[str, Any]:
    missing = missing_formal_rules(db)
    history = publication_history(db, student_id, cycle)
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
    portrait_fn: Callable[[sqlite3.Connection, int, int, str | None], dict[str, Any] | None],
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

    if corrected_progress_score is not None:
        db.execute(
            "UPDATE stage_simulation_students SET progress_score=? WHERE student_id=? AND cycle=?",
            (corrected_progress_score, student_id, cycle),
        )
    if corrected_thesis_score is not None:
        db.execute(
            "UPDATE stage_simulation_students SET thesis_score=? WHERE student_id=? AND cycle=?",
            (corrected_thesis_score, student_id, cycle),
        )

    portrait = portrait_fn(db, actor["id"], student_id, cycle)
    if portrait is None:
        raise HTTPException(404, "暂无阶段试算")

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
    return publication_block(db, student_id, cycle)
