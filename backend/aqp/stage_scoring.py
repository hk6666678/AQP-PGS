"""Read-only stage trials over cycle-specific synthetic evidence."""
import sqlite3
from typing import Any

from aqp.candidate_warning import candidate_warning_portrait
from aqp.eval_params import DEFAULT_TOP, DEFAULT_WARNING
from aqp.mentor_groups import relation_allowed
from aqp.research_scoring import research_scores
from aqp.store import memo
from aqp.thesis_review import thesis_portrait


def stage_portrait(
    db: sqlite3.Connection, actor: int, student_id: int, cycle: str | None = None,
    *, corrected_progress_score: float | None = None, corrected_thesis_score: float | None = None,
) -> dict[str, Any] | None:
    record = db.execute(
        """SELECT r.cycle, r.stage, r.cutoff,
                  COALESCE(u.version, r.version) AS version,
                  COALESCE(u.mentor_weight, r.mentor_weight) AS mentor_weight,
                  COALESCE(u.progress_weight, r.progress_weight) AS progress_weight,
                  COALESCE(u.research_weight, 0) AS research_weight,
                  COALESCE(u.thesis_weight, r.thesis_weight) AS thesis_weight,
                  s.progress_score, s.thesis_score, s.research_score,
                  p.version AS params_version, p.top_threshold, p.warning_threshold
           FROM stage_simulation_students s
           JOIN stage_simulation_rules r USING (cycle, stage)
           LEFT JOIN stage_simulation_unified_weights u USING (cycle, stage)
           LEFT JOIN evaluation_param_versions p ON p.version=(
               SELECT MAX(version) FROM evaluation_param_versions
           )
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
    rule = memo(db, ("research_rule_row", record["version"]), lambda: db.execute(
        "SELECT * FROM simulation_research_rules WHERE stage_version=?", (record["version"],)
    ).fetchone())
    research = research_scores(db, actor, student_id, record["cutoff"], rule, None)
    research_weight = record["research_weight"] if "research_weight" in record.keys() else 0
    research_restricted_all = set(research["research_restricted"]) >= {"论文", "专利"}
    confirmed_pts = research["research_confirmed_points"]
    cap = float(research["research_cap"] or 100.0)
    if research_restricted_all:
        effective_research_score: float | None = None
        research_basis = "科研成果查看授权不足"
    elif confirmed_pts is not None and confirmed_pts > 0 and record["research_score"] is None:
        effective_research_score = round(min(float(confirmed_pts), cap), 2)
        research_basis = f"已核定成果计分（{research['research_version']}）"
    elif record["research_score"] is not None:
        effective_research_score = float(record["research_score"])
        research_basis = (
            f"已核定成果 {confirmed_pts:g} 分 · 结合模拟科研综合评定"
            if confirmed_pts and confirmed_pts > 0
            else "模拟科研成果综合评定（小论文/专利）"
        )
    else:
        effective_research_score = 0.0
        research_basis = "截至评价日暂无已核定科研成果"
    items = []
    total = 0.0
    complete = True
    for name, score, weight, basis in (
        ("导师组实力", group["score"] if group else None, record["mentor_weight"],
         (group["basis"] if group else None) or "待核对当期导师组认定记录"),
        ("课程成绩与培养进展", progress_score, record["progress_weight"],
         "发布更正" if corrected_progress_score is not None else "课程成绩与阶段培养进展"),
        ("科研成果", effective_research_score, research_weight, research_basis),
        ("学位论文", thesis_score, record["thesis_weight"], thesis_basis),
    ):
        if weight == 0:
            status = "本阶段不适用"
        elif name == "学位论文" and thesis["thesis_restricted"]:
            status = "授权不足"
            complete = False
        elif name == "科研成果" and research_restricted_all:
            status = "授权不足"
            complete = False
        elif score is None:
            status = "必需材料待补"
            complete = False
        else:
            status = "已计分"
            total += score * weight / 100
        items.append({"name": name, "score": score, "weight": weight, "status": status, "basis": basis})
    stage_total = round(total, 2) if complete else None
    research["research_weighted_total"] = None if research["research_restricted"] else stage_total
    return {"mode": "simulation", "cycle": record["cycle"], "stage": record["stage"],
            "cutoff": record["cutoff"], "rule_version": record["version"], "items": items,
            "total": stage_total,
            "params_version": record["params_version"] or 0,
            "top_threshold": record["top_threshold"] if record["top_threshold"] is not None else DEFAULT_TOP,
            "warning_threshold": record["warning_threshold"] if record["warning_threshold"] is not None else DEFAULT_WARNING,
            "research_score": effective_research_score,
            **thesis,
            **candidate_warning_portrait(db, student_id, record["cycle"], record["cutoff"]),
            **research}
