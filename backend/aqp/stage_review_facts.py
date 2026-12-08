"""Structured SQL fact aggregation and deterministic metrics for expert review LLM."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from statistics import median
from typing import Any

from aqp.stage_scoring import stage_portrait


def _safe_float(value: Any) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _cohort_benchmark(
    db: sqlite3.Connection, actor: int, student_id: int, cycle: str, stage: str, own_total: float | None
) -> dict[str, Any]:
    rows = db.execute(
        "SELECT student_id FROM stage_simulation_students WHERE cycle=? AND stage=?",
        (cycle, stage),
    ).fetchall()
    totals: list[float] = []
    for row in rows:
        try:
            p = stage_portrait(db, actor, int(row["student_id"]), cycle)
        except PermissionError:
            continue
        if p and p.get("total") is not None:
            totals.append(float(p["total"]))
    if len(totals) < 3:
        return {"available": False, "reason": "同阶段有效样本不足3人，暂无可比基线"}
    totals.sort(reverse=True)
    result: dict[str, Any] = {
        "available": True,
        "stage": stage,
        "sample_size": len(totals),
        "mean": round(sum(totals) / len(totals), 2),
        "median": round(float(median(totals)), 2),
        "max": round(totals[0], 2),
        "min": round(totals[-1], 2),
    }
    if own_total is not None:
        higher = sum(1 for v in totals if v > own_total)
        rank = higher + 1
        top_pct = round((rank / len(totals)) * 100, 1)
        result["rank"] = rank
        result["top_percent"] = top_pct
    return result


def _course_summary(db: sqlite3.Connection, student_id: int) -> dict[str, Any]:
    rows = db.execute(
        "SELECT payload FROM course_records WHERE student_id=? AND active=1 ORDER BY id",
        (student_id,),
    ).fetchall()
    if not rows:
        return {"total": 0, "passed": 0, "failed": 0, "mean_score": None, "failed_courses": []}
    scores: list[float] = []
    passed = 0
    failed = 0
    failed_courses: list[str] = []
    for row in rows:
        payload = json.loads(row["payload"])
        score = _safe_float(payload.get("原始成绩"))
        name = str(payload.get("课程名称") or payload.get("课程编号") or "未命名课程")
        # An explicit business outcome wins over the score fallback, mirroring analysis.outcome().
        status = str(payload.get("业务通过结果") or payload.get("是否通过") or "")
        if score is not None:
            scores.append(score)
        if status == "不通过":
            is_failed = True
        elif status == "通过":
            is_failed = False
        elif score is not None:
            is_failed = score < 60
        else:
            continue
        if is_failed:
            failed += 1
            failed_courses.append(f"{name}({score:g}分)" if score is not None else name)
        else:
            passed += 1
    return {
        "total": len(rows),
        "passed": passed,
        "failed": failed,
        "mean_score": round(sum(scores) / len(scores), 1) if scores else None,
        "failed_courses": failed_courses[:5],
    }


def _milestone_comments(db: sqlite3.Connection, student_id: int) -> list[dict[str, Any]]:
    rows = db.execute(
        "SELECT category, assessment_batch, payload FROM milestone_records WHERE student_id=? AND active=1 ORDER BY id",
        (student_id,),
    ).fetchall()
    items: list[dict[str, Any]] = []
    for idx, row in enumerate(rows, start=1):
        payload = json.loads(row["payload"])
        cat_label = "开题选题" if row["category"] == "topic" else "中期考核"
        items.append({
            "ref": f"M{idx}",
            "type": cat_label,
            "date": payload.get("实际日期") or "",
            "score": _safe_float(payload.get("原始成绩")),
            "status": payload.get("完成状态") or "",
            "comment": str(payload.get("评语") or "")[:160],
        })
    return items


def build_review_facts(
    db: sqlite3.Connection,
    actor: int,
    student_id: int,
    result: dict[str, Any],
    snapshot: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    """Assemble de-identified structured facts + deterministic leverage metrics and stable hash."""
    comp = snapshot["comparison"]
    total = comp["rule_total"]
    top_threshold = float(comp["rule_threshold"])
    pass_threshold = float(comp.get("rule_pass_threshold", 60))

    # Deterministic leverage & drag calculation so the LLM never guesses math
    dimension_analysis: list[dict[str, Any]] = []
    for item in result["items"]:
        w = int(item["weight"])
        sc = _safe_float(item["score"])
        weighted = round(sc * w / 100.0, 2) if (sc is not None and w > 0) else None
        drag = round((100.0 - sc) * w / 100.0, 2) if (sc is not None and w > 0) else None
        dimension_analysis.append({
            "name": item["name"],
            "score": sc,
            "weight_percent": w,
            "weighted_contribution": weighted,
            "drag_points": drag,
            "status": item["status"],
            "basis": item["basis"],
        })

    gap_to_top = round(max(0.0, top_threshold - total), 2) if total is not None else None
    gap_to_pass = round(max(0.0, pass_threshold - total), 2) if total is not None else None

    # Numbered representative research outputs (de-identified: no titles/student numbers)
    research_evidence: list[dict[str, Any]] = []
    for idx, item in enumerate(result["research_scores"][:8], start=1):
        research_evidence.append({
            "ref": f"R{idx}",
            "kind": item["kind"],
            "role": item["role"],
            "status": item["status"],
            "base": item["base"],
            "personal": item["personal"],
            "basis": item["basis"],
            "catalogue_hits": item.get("matches") or [],
        })

    # Numbered thesis five-dimension review items with comments
    thesis_items: list[dict[str, Any]] = []
    for idx, item in enumerate(result.get("thesis_items") or [], start=1):
        thesis_items.append({
            "ref": f"T{idx}",
            "name": item.get("name"),
            "score": item.get("score"),
            "weight": item.get("weight"),
            "status": item.get("status"),
            "comment": str(item.get("comment") or "")[:140],
        })

    facts = {
        "cycle": result["cycle"],
        "cutoff": result["cutoff"],
        "stage": snapshot["stage"],
        "comparison": {
            "rule_total": total,
            "rule_tier": comp.get("rule_tier") or "待补材料（暂缓出分）",
            "top_threshold": top_threshold,
            "pass_threshold": pass_threshold,
            "gap_to_top": gap_to_top,
            "gap_to_pass": gap_to_pass,
            "rule_recommended": comp.get("rule_recommended"),
            "candidate_recommended": comp.get("candidate_recommended"),
            "candidate_models": comp.get("candidate_models"),
            "status": comp.get("status"),
            "progress_score": (result.get("candidate_evidence") or {}).get("progress_score"),
        },
        "cohort_benchmark": _cohort_benchmark(db, actor, student_id, result["cycle"], snapshot["stage"], total),
        "dimensions": dimension_analysis,
        "course_summary": _course_summary(db, student_id),
        "milestone_comments": _milestone_comments(db, student_id),
        "research": {
            "research_score": result.get("research_score"),
            "confirmed_points": result.get("research_confirmed_points"),
            "cap": result.get("research_cap"),
            "restricted": result.get("research_restricted") or [],
            "evidence": research_evidence,
        },
        "thesis_review": {
            "status": result.get("thesis_status"),
            "score": result.get("thesis_score"),
            "summary": result.get("thesis_summary"),
            "items": thesis_items,
        },
        "warnings": {
            "triggered": result.get("warning_triggered"),
            "overdue_nodes": [n["node"] for n in result.get("warning_nodes") or [] if n.get("overdue")],
            "nodes": [
                {"node": n["node"], "due_on": n["due_on"], "completed_on": n.get("completed_on"), "overdue": n["overdue"]}
                for n in result.get("warning_nodes") or []
            ],
        },
    }
    digest = hashlib.sha256(
        json.dumps(facts, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:24]
    return facts, digest
