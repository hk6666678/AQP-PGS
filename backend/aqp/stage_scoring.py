"""Read-only stage trials over cycle-specific synthetic evidence."""
import sqlite3
from typing import Any

from aqp.candidate_warning import candidate_warning_portrait
from aqp.mentor_groups import relation_allowed
from aqp.research_scoring import research_scores
from aqp.thesis_review import thesis_portrait


def stage_portrait(
    db: sqlite3.Connection, actor: int, student_id: int, cycle: str | None = None,
    *, corrected_progress_score: float | None = None, corrected_thesis_score: float | None = None,
) -> dict[str, Any] | None:
    record = db.execute(
        """SELECT r.*, s.progress_score, s.thesis_score
           FROM stage_simulation_students s JOIN stage_simulation_rules r USING (cycle,stage)
           WHERE s.student_id=? AND (? IS NULL OR s.cycle=?)
           ORDER BY r.cutoff DESC LIMIT 1""", (student_id, cycle, cycle)
    ).fetchone()
    if record is None:
        return None
    groups = db.execute(
        """SELECT r.student_id, r.mentor_id, r.group_id, g.score, g.basis
           FROM mentor_group_relations r LEFT JOIN stage_simulation_group_scores g
           ON g.group_id=r.group_id AND g.cycle=?
           WHERE r.student_id=? AND r.start_date<=? AND (r.end_date IS NULL OR r.end_date>=?)""",
        (record["cycle"], student_id, record["cutoff"], record["cutoff"]),
    ).fetchall()
    for relation in groups:
        if not all(relation_allowed(db, actor, op, relation) for op in ("view", "identity", "analyze")):
            raise PermissionError
    group = groups[0] if len({row["group_id"] for row in groups}) == 1 else None
    thesis = thesis_portrait(db, actor, student_id, record)
    thesis_basis = (
        thesis["thesis_source"]
        if thesis["thesis_status"] == "已计分" and thesis["thesis_source"]
        else thesis["thesis_summary"]
    )
    progress_score = record["progress_score"]
    if corrected_progress_score is not None:
        progress_score = corrected_progress_score
    thesis_score = thesis["thesis_score"]
    if corrected_thesis_score is not None and record["thesis_weight"] and not thesis["thesis_restricted"]:
        thesis_score = corrected_thesis_score
        thesis_basis = "发布更正"
    items = []
    total = 0.0
    complete = True
    for name, score, weight, basis in (
        ("导师组实力", group["score"] if group else None, record["mentor_weight"],
         (group["basis"] if group else None) or "待核对当期导师组认定记录"),
        ("培养进展", progress_score, record["progress_weight"],
         "发布更正" if corrected_progress_score is not None else "模拟阶段评议"),
        ("学位论文", thesis_score, record["thesis_weight"], thesis_basis),
    ):
        if weight == 0:
            status = "本阶段不适用"
        elif name == "学位论文" and thesis["thesis_restricted"]:
            status = "授权不足"
            complete = False
        elif score is None:
            status = "必需材料待补"
            complete = False
        else:
            status = "已计分"
            total += score * weight / 100
        items.append({"name": name, "score": score, "weight": weight, "status": status, "basis": basis})
    rule = db.execute("SELECT * FROM simulation_research_rules WHERE stage_version=?", (record["version"],)).fetchone()
    stage_total = round(total, 2) if complete else None
    return {"mode": "simulation", "cycle": record["cycle"], "stage": record["stage"],
            "cutoff": record["cutoff"], "rule_version": record["version"], "items": items,
            "total": stage_total,
            **thesis,
            **candidate_warning_portrait(db, student_id, record["cycle"], record["cutoff"]),
            **research_scores(db, actor, student_id, record["cutoff"], rule, stage_total)}
