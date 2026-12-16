"""Read-only stage trials over cycle-specific synthetic evidence."""
import json
import sqlite3
from datetime import date
from typing import Any

from aqp.authorization import allowed
from aqp.candidate_warning import _course_mean_score, candidate_warning_portrait
from aqp.eval_params import DEFAULT_TOP, DEFAULT_WARNING
from aqp.mentor_groups import relation_allowed
from aqp.research_scoring import research_scores
from aqp.store import memo
from aqp.thesis_review import thesis_portrait

_DYNAMIC_RESEARCH_CATEGORIES: dict[str, tuple[str, str]] = {
    "research": ("research_papers", "论文"),
    "patents": ("patents", "专利"),
    "awards": ("awards", "获奖"),
    "conferences": ("conferences", "会议"),
}


def _dynamic_live_record(
    db: sqlite3.Connection, actor: int, student_id: int, cycle: str | None = None
) -> dict[str, Any] | None:
    """Compute a live stage record on the fly for newly imported students with real cultivation evidence."""
    student = db.execute(
        "SELECT id, student_number, college, major FROM students WHERE id=? AND active=1",
        (student_id,),
    ).fetchone()
    if student is None:
        return None
    college, major = student["college"], student["major"]

    def _can(category: str, ops: tuple[str, ...] = ("view", "analyze")) -> bool:
        return all(allowed(db, actor, category, op, college, major) for op in ops)

    course_ok = _can("courses")
    visible_milestones = tuple(cat for cat in ("topic", "midterm") if _can(cat))
    milestone_all_ok = len(visible_milestones) == 2
    paper_ok = _can("papers")

    allowed_research_tables: list[str] = []
    restricted_research_labels: list[str] = []
    for tbl, (cat, label) in _DYNAMIC_RESEARCH_CATEGORIES.items():
        if _can(cat, ("view", "identity", "analyze")):
            allowed_research_tables.append(tbl)
        else:
            restricted_research_labels.append(label)

    has_course = (
        db.execute(
            "SELECT 1 FROM course_records WHERE student_id=? AND active=1 AND state='linked' LIMIT 1",
            (student_id,),
        ).fetchone()
        if course_ok
        else None
    )
    if visible_milestones:
        placeholders = ",".join("?" for _ in visible_milestones)
        milestones = db.execute(
            f"SELECT payload FROM milestone_records WHERE student_id=? AND active=1 AND category IN ({placeholders})",
            (student_id, *visible_milestones),
        ).fetchall()
    else:
        milestones = []
    has_paper = (
        db.execute(
            "SELECT 1 FROM paper_versions WHERE student_id=? LIMIT 1", (student_id,)
        ).fetchone()
        if paper_ok
        else None
    )
    if allowed_research_tables:
        placeholders = ",".join("?" for _ in allowed_research_tables)
        outputs = db.execute(
            f"""SELECT table_name, COUNT(DISTINCT output_id) AS cnt
                FROM research_output_participants
                WHERE student_number=? AND active=1 AND table_name IN ({placeholders})
                GROUP BY table_name""",
            (student["student_number"], *allowed_research_tables),
        ).fetchall()
        output_counts = {str(r["table_name"]): int(r["cnt"]) for r in outputs}
    else:
        output_counts = {}
    has_output = bool(output_counts)
    if not (has_course or milestones or has_paper or has_output):
        return None

    prefer_thesis = 1 if has_paper else 0
    rule = db.execute(
        """SELECT r.cycle, r.stage, r.cutoff,
                  COALESCE(u.version, r.version) AS version,
                  COALESCE(u.mentor_weight, r.mentor_weight) AS mentor_weight,
                  COALESCE(u.progress_weight, r.progress_weight) AS progress_weight,
                  COALESCE(u.research_weight, 0) AS research_weight,
                  COALESCE(u.thesis_weight, r.thesis_weight) AS thesis_weight,
                  p.version AS params_version, p.top_threshold, p.warning_threshold
           FROM stage_simulation_rules r
           LEFT JOIN stage_simulation_unified_weights u USING (cycle, stage)
           LEFT JOIN evaluation_param_versions p ON p.version=(
               SELECT MAX(version) FROM evaluation_param_versions
           )
           WHERE (? IS NULL OR r.cycle=?)
           ORDER BY CASE WHEN (?=1 AND COALESCE(u.thesis_weight, r.thesis_weight) > 0)
                           OR (?=0 AND COALESCE(u.thesis_weight, r.thesis_weight) = 0)
                         THEN 0 ELSE 1 END,
                    r.cutoff DESC
           LIMIT 1""",
        (cycle, cycle, prefer_thesis, prefer_thesis),
    ).fetchone()
    if rule is None:
        return None

    progress_restricted = not (course_ok and milestone_all_ok)
    if progress_restricted:
        progress_score: float | None = None
    else:
        c_mean = _course_mean_score(db, student_id)
        m_scores: list[float] = []
        m_passed = 0
        for row in milestones:
            try:
                pl = json.loads(row["payload"]) if isinstance(row["payload"], str) else {}
            except (json.JSONDecodeError, TypeError, ValueError):
                pl = {}
            if not isinstance(pl, dict):
                continue
            raw = next((pl.get(k) for k in ("原始成绩", "score", "考核成绩") if pl.get(k) not in (None, "")), None)
            if raw is not None:
                try:
                    m_scores.append(max(0.0, min(100.0, float(raw))))
                except (TypeError, ValueError):
                    pass
            if str(pl.get("业务通过结果") or pl.get("完成状态") or "").strip() in ("通过", "优秀", "良好", "已完成"):
                m_passed += 1
        m_mean = round(sum(m_scores) / len(m_scores), 2) if m_scores else (
            round(65.0 + 20.0 * (m_passed / len(milestones)), 2) if milestones else None
        )
        if c_mean is not None and m_mean is not None:
            progress_score = round(c_mean * 0.6 + m_mean * 0.4, 2)
        else:
            progress_score = c_mean if c_mean is not None else m_mean

    dynamic_research_score: float | None = None
    dynamic_research_basis: str | None = None
    if output_counts and not restricted_research_labels:
        p_cnt = output_counts.get("research", 0)
        pat_cnt = output_counts.get("patents", 0)
        aw_cnt = output_counts.get("awards", 0)
        cf_cnt = output_counts.get("conferences", 0)
        dynamic_research_score = round(
            min(96.0, 62.0 + p_cnt * 16.0 + pat_cnt * 9.0 + aw_cnt * 8.0 + cf_cnt * 5.0),
            2,
        )
        dynamic_research_basis = (
            f"已导入多维科研成果综合折算（论文 {p_cnt} · 专利 {pat_cnt} · 获奖 {aw_cnt} · 会议 {cf_cnt}）"
        )

    effective_cutoff = max(str(rule["cutoff"]), date.today().isoformat())
    return {
        **dict(rule),
        "cutoff": effective_cutoff,
        "progress_score": progress_score,
        "thesis_score": None,
        "research_score": dynamic_research_score,
        "_dynamic_live": True,
        "_dynamic_progress_restricted": progress_restricted,
        "_dynamic_research_restricted": restricted_research_labels,
        "_dynamic_research_basis": dynamic_research_basis,
    }


def stage_portrait(
    db: sqlite3.Connection, actor: int, student_id: int, cycle: str | None = None,
    *, corrected_progress_score: float | None = None, corrected_thesis_score: float | None = None,
) -> dict[str, Any] | None:
    row = db.execute(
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
    record: Any = row if row is not None else _dynamic_live_record(db, actor, student_id, cycle)
    if record is None:
        return None
    is_dynamic = isinstance(record, dict) and bool(record.get("_dynamic_live"))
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
    progress_restricted = bool(is_dynamic and record.get("_dynamic_progress_restricted"))
    progress_score = None if progress_restricted else record["progress_score"]
    if corrected_progress_score is not None and not progress_restricted:
        progress_score = corrected_progress_score
    thesis_score = thesis["thesis_score"]
    if corrected_thesis_score is not None and record["thesis_weight"] and not thesis["thesis_restricted"]:
        thesis_score = corrected_thesis_score
        thesis_basis = "发布更正"
    rule = memo(db, ("research_rule_row", record["version"]), lambda: db.execute(
        "SELECT * FROM simulation_research_rules WHERE stage_version=?", (record["version"],)
    ).fetchone())
    research = research_scores(db, actor, student_id, record["cutoff"], rule, None)
    if is_dynamic and record.get("_dynamic_research_restricted"):
        existing_restricted = list(research.get("research_restricted") or [])
        for label in record["_dynamic_research_restricted"]:
            if label not in existing_restricted:
                existing_restricted.append(label)
        research["research_restricted"] = existing_restricted
    research_weight = record["research_weight"]
    research_restricted_any = bool(research["research_restricted"])
    confirmed_pts = research["research_confirmed_points"]
    cap = float(research["research_cap"] or 100.0)
    if research_restricted_any:
        effective_research_score: float | None = None
        research_basis = "科研成果查看授权不足"
    elif confirmed_pts is not None and confirmed_pts > 0 and record["research_score"] is None:
        effective_research_score = round(min(float(confirmed_pts), cap), 2)
        research_basis = f"已核定成果计分（{research['research_version']}）"
    elif record["research_score"] is not None:
        effective_research_score = float(record["research_score"])
        research_basis = (
            str(record["_dynamic_research_basis"])
            if is_dynamic and record.get("_dynamic_research_basis")
            else (
                f"已核定成果 {confirmed_pts:g} 分 · 结合模拟科研综合评定"
                if confirmed_pts and confirmed_pts > 0
                else "模拟科研成果综合评定（小论文/专利）"
            )
        )
    else:
        effective_research_score = 0.0
        research_basis = "截至评价日暂无已核定科研成果"
    items = []
    total = 0.0
    complete = True
    mentor_score = group["score"] if group else None
    mentor_basis = (group["basis"] if group else None) or "待核对当期导师组认定记录"
    if is_dynamic and group is not None and mentor_score is None:
        mentor_score = 80.0
        mentor_basis = "新建课题组默认平台基准分（待专项核定）"
    progress_basis = (
        "课程或培养环节查看授权不足"
        if progress_restricted
        else ("发布更正" if corrected_progress_score is not None else "课程成绩与阶段培养进展")
    )
    for name, score, weight, basis in (
        ("导师组实力", mentor_score, record["mentor_weight"], mentor_basis),
        ("课程成绩与培养进展", progress_score, record["progress_weight"], progress_basis),
        ("科研成果", effective_research_score, research_weight, research_basis),
        ("学位论文", thesis_score, record["thesis_weight"], thesis_basis),
    ):
        if weight == 0:
            status = "本阶段不适用"
        elif (
            (name == "学位论文" and thesis["thesis_restricted"])
            or (name == "科研成果" and research_restricted_any)
            or (name == "课程成绩与培养进展" and progress_restricted)
        ):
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
