"""Permission-scoped student evidence and group evaluation rollups."""

import json
import sqlite3
from collections import Counter, defaultdict
from statistics import mean, median
from typing import Any, Literal

from aqp.analysis import Scope, credit_progress, outcome, reminder
from aqp.authorization import (
    allowed,
    has_category_grant,
    stage_read_allowed,
    student_allowed,
)
from aqp.candidate_warning import _course_mean_score
from aqp.eval_params import thresholds
from aqp.mentor_groups import relation_allowed
from aqp.research_outputs import current_participant
from aqp.research_scoring import _active_output_rows, normalize_issn
from aqp.stage_expert_review import score_tier
from aqp.stage_publication import current_publication, live_stage_portrait
from aqp.stage_scoring import stage_portrait
from aqp.store import memo
from aqp.student_process_insights import (
    build_student_process_insight,
    process_warnings,
    warning_risk_level,
)
from aqp.thesis_insights import (
    compute_mentor_group_blind_ability,
    visible_student_blind_score,
)
from aqp.triclass_model import CLASS_LABELS, infer_student_from_latest

MODULE_LABELS = {
    "courses": "课程与学分进展", "milestones": "选题与中期里程碑", "research": "科研成果、期刊与引用",
    "thesis": "学位论文质量", "mentor_group": "导师与课题组学术能力", "process_monitoring": "单生培养过程监测",
    "triclass_inference": "三分类模型与大模型 RAG",
}
RESEARCH_CATEGORIES = {"papers": "research_papers", "patents": "patents", "awards": "awards", "conferences": "conferences"}
DIMENSIONS = {
    "mentor_score": "导师组实力", "progress_score": "课程成绩与培养进展",
    "research_score": "科研成果", "thesis_score": "学位论文",
}
EVIDENCE_ANCHORS = {
    "courses": "portrait-dimensions", "milestones": "portrait-warning", "research": "portrait-research",
    "thesis": "portrait-thesis", "mentor_group": "portrait-mentor", "process_monitoring": "portrait-timeline",
}
PLATFORM_NOTICE = "导师组实力反映培养平台条件，学生个人能力由其自身证据评价。"


class StagePortraitMissing(LookupError):
    """The authorized student has no simulation-stage record."""


def load_effective_stage_portrait(
    db: sqlite3.Connection, actor_id: int, student_id: int, cycle: str | None = None, *, published_scores: bool = True,
) -> dict[str, Any] | None:
    def load() -> dict[str, Any] | None:
        portrait = memo(db, ("raw_stage_portrait", actor_id, student_id, cycle),
                        lambda: stage_portrait(db, actor_id, student_id, cycle))
        if not portrait or portrait["thesis_restricted"] or portrait["research_restricted"]:
            return portrait
        publication = memo(db, ("portrait_publication", student_id, portrait["cycle"]),
                           lambda: current_publication(db, student_id, portrait["cycle"]))
        if not publication:
            return portrait
        effective = live_stage_portrait(db, actor_id, student_id, portrait, publication)
        if effective is publication["snapshot"]:
            if not published_scores:
                return portrait
            return {**portrait, **{key: effective[key] for key in ("total", "items", "research_weighted_total")
                                  if key in effective}}
        return effective
    return memo(db, ("effective_stage", actor_id, student_id, cycle, published_scores), load)


def _permitted(db, actor, student, category, operations=("view", "identity", "analyze")):
    return all(allowed(db, actor, category, op, student["college"], student["major"]) for op in operations)


def _module(key, status, headline, metrics=None, contribution=None, tone=None):
    return {
        "status": status, "headline": headline, "metrics": metrics or {},
        "badge_tone": tone or {"ok": "ok", "restricted": "restricted", "not_applicable": "normal"}.get(status, "pending"),
        "score_contribution": {field: contribution[field] for field in ("score", "weight")} if contribution else None,
        "evidence_ref": {"anchor": EVIDENCE_ANCHORS[key]} if key in EVIDENCE_ANCHORS and status != "restricted" else None,
    }


def _records_by_student(db, table, columns, where):
    def load():
        records = defaultdict(list)
        for row in db.execute(f"SELECT student_id, {columns} FROM {table} WHERE {where} ORDER BY id"):
            records[row["student_id"]].append(row)
        return records
    return memo(db, ("portrait_records", table, columns, where), load)


def _courses(db, actor, student, dim):
    key = "courses"
    if not _permitted(db, actor, student, key, ("view", "analyze")):
        return _module(key, "restricted", "缺少课程查看或分析授权")
    sid = student["id"]
    college, major = student["college"], student["major"]
    rules = memo(db, ("portrait_pass_rules", college, major), lambda: [dict(row) for row in db.execute(
        "SELECT * FROM pass_rules WHERE college=? AND major=? AND category='courses' ORDER BY id", (college, major),
    )])
    rows = _records_by_student(db, "course_records", "course_code,payload", "active=1 AND state='linked'").get(sid, [])
    evidence = []
    failed = []
    for row in rows:
        payload = json.loads(row["payload"])
        if not isinstance(payload, dict):
            continue
        status, _ = outcome(payload, rules)
        evidence.append({"student_id": sid, "status": status, "payload": payload})
        if status == "不通过":
            failed.append(payload.get("课程名称") or row["course_code"])
    passed = sum(row["status"] == "通过" for row in evidence)
    known = passed + len(failed)
    trainings = memo(db, ("portrait_training", college), lambda: db.execute(
        "SELECT * FROM training_requirements WHERE college=? ORDER BY id", (college,),
    ).fetchall())
    credit = credit_progress(evidence, trainings, Scope(college=college, major=major, student_id=sid))
    progress = next(iter(credit["students"]), {}).get("progress_percent")
    metrics = {
        "total_courses": len(evidence), "passed_count": passed, "failed_count": len(failed),
        "unknown_count": len(evidence) - known, "pass_ratio": passed / known if known else None,
        "mean_score": _course_mean_score(db, sid), "failed_courses": failed[:5],
        "credit_progress_percent": progress, "progress_score": dim["score"], "progress_weight": dim["weight"],
    }
    return _module(key, "ok" if evidence else "missing",
                   f"修读 {len(evidence)} 门课程，{passed} 门通过，{len(failed)} 门未通过",
                   metrics, dim, "warning" if failed else None)


def _milestones(db, actor, student, portrait):
    key = "milestones"
    visible = {category for category in ("topic", "midterm") if _permitted(db, actor, student, category, ("view", "analyze"))}
    if not visible:
        return _module(key, "restricted", "缺少选题与中期查看或分析授权")
    records = _records_by_student(db, "milestone_records", "id,category,payload", "active=1").get(student["id"], [])
    metrics = {}
    for row in records:
        category = row["category"]
        if category not in visible:
            continue
        payload = json.loads(row["payload"])
        timing = reminder({"id": row["id"], "payload": payload, "dependency_token": None})
        for field, value in {
            "status": payload.get("完成状态"), "score": payload.get("原始成绩"),
            "planned": payload.get("计划日期"), "actual": payload.get("实际日期"),
            "overdue": timing["overdue"], "comment": payload.get("评语"), "result": payload.get("业务通过结果"),
        }.items():
            metrics[f"{category}_{field}"] = value
    nodes = portrait["warning_nodes"] if len(visible) == 2 else []
    timing = [value for field, value in metrics.items() if field.endswith("_overdue") and value is not None]
    overdue = sum(node["overdue"] for node in nodes) if nodes else sum(timing)
    due = [node for node in nodes if node["due_on"] and node["due_on"] <= portrait["cutoff"]]
    on_time = sum(bool(node["completed_on"] and node["completed_on"] <= node["due_on"]) for node in due)
    on_time_rate = _rate(on_time, len(due)) if due else _rate(len(timing) - sum(timing), len(timing)) if timing else None
    metrics.update(warning_nodes=nodes, overdue_count=overdue, on_time_rate=on_time_rate)
    status = "partial" if len(visible) == 1 else "ok" if records or nodes else "missing"
    return _module(key, status, f"授权范围内有 {overdue} 项培养节点逾期", metrics, tone="warning" if overdue else None)


def build_journal_citation_enrichment(
    db: sqlite3.Connection, actor_id: int, student_row: sqlite3.Row, research_scores_list: list[dict[str, Any]],
) -> dict[str, Any]:
    if not _permitted(db, actor_id, student_row, "research_papers"):
        return {}
    def journal_index():
        rows = [dict(row) for row in db.execute("SELECT * FROM journal_knowledge ORDER BY id")]
        return ({row["name"].strip().casefold(): row for row in rows},
                {normalize_issn(row["issn"]): row for row in rows if row["issn"].strip()})

    names, issns = memo(db, "journal_knowledge_index", journal_index)
    citations = memo(db, "latest_citations_map", lambda: {
        row["output_id"]: row["count"] for row in db.execute(
            "SELECT output_id,count FROM research_citations ORDER BY snapshot_date,version",
        )
    })
    outputs = memo(db, "portrait_paper_outputs", lambda: {
        row["business_key"]: (row["id"], json.loads(row["payload"]))
        for row in db.execute("SELECT id,business_key,payload FROM research_outputs WHERE active=1")
    })
    matches = []
    top_count = 0
    citation_counts = []
    for score in research_scores_list:
        if score["kind"] != "论文" or score["key"] not in outputs:
            continue
        output_id, payload = outputs[score["key"]]
        participant = next((item for item in payload.get("participants", [])
                            if item.get("student_number") == student_row["student_number"]), None)
        if participant is None or not all(
            current_participant(db, actor_id, "research_papers", operation, participant)[0]
            for operation in ("view", "identity", "analyze")
        ):
            continue
        details = payload.get("details", {})
        journal = issns.get(normalize_issn(details.get("ISSN") or "")) or names.get(
            (details.get("期刊名称") or "").strip().casefold(),
        )
        citation_count = citations.get(output_id)
        if citation_count is not None:
            citation_counts.append(citation_count)
        match = {"key": score["key"], "citation_count": citation_count}
        if journal:
            match.update({key: journal[key] for key in (
                "name", "cas_quartile", "ccf_rank", "impact_factor", "importance_points", "catalogue",
            )})
            top_count += (journal["cas_quartile"] in ("1", "1区", "一区", "Q1")
                          or journal["ccf_rank"].upper() in ("A", "CCF-A") or journal["importance_points"] >= 80)
        matches.append(match)
    return {
        "journal_matches": matches, "top_journal_count": top_count, "total_citations": sum(citation_counts),
        "max_citation": max(citation_counts, default=None), "cited_paper_count": sum(count > 0 for count in citation_counts),
    }


def _research(db, actor, student, portrait, dim):
    key = "research"
    restricted = [kind for kind, category in RESEARCH_CATEGORIES.items() if not _permitted(db, actor, student, category)]
    restricted.extend(kind for kind, label in (("papers", "论文"), ("patents", "专利"))
                      if label in portrait["research_restricted"] and kind not in restricted)
    if len(restricted) == len(RESEARCH_CATEGORIES):
        return _module(key, "restricted", "缺少科研成果授权", {"restricted_categories": restricted})
    scores = portrait["research_scores"]
    counts = {kind: sum(row["kind"] == label for row in scores) for kind, label in (("papers", "论文"), ("patents", "专利"))
              if kind not in restricted}
    for kind, table, date_key in (("awards", "awards_outputs", "获奖日期"),
                                   ("conferences", "conferences_outputs", "会议日期")):
        if kind in restricted:
            continue
        count = 0
        for _, payload in _active_output_rows(db, table):
            datestring = payload.get("details", {}).get(date_key) or ""
            if datestring and datestring > portrait["cutoff"]:
                continue
            participant = next((p for p in payload.get("participants", []) if p.get("student_number") == student["student_number"]), None)
            if participant:
                visible, linked = current_participant(db, actor, kind, "view", participant)
                if visible and linked is not None:
                    count += 1
                elif kind not in restricted:
                    restricted.append(kind)
        counts[kind] = count
    scored_categories_visible = not ({"papers", "patents"} & set(restricted))
    metrics = {
        "research_score": dim["score"] if scored_categories_visible else None, "research_weight": dim["weight"],
        "confirmed_points": portrait["research_confirmed_points"] if scored_categories_visible else None,
        "score_cap": portrait["research_cap"], "counts": counts, "restricted_categories": restricted,
        **build_journal_citation_enrichment(db, actor, student, scores),
    }
    return _module(key, "partial" if restricted else "ok" if any(counts.values()) else "missing",
                   f"授权成果 {sum(counts.values())} 项", metrics, dim if scored_categories_visible else None)


def _thesis(db, actor, student, portrait, dim):
    key = "thesis"
    if (portrait["thesis_restricted"] or not _permitted(db, actor, student, "papers")
            or not _permitted(db, actor, student, "blind_reviews", ("view", "analyze"))):
        return _module(key, "restricted", "缺少论文评阅或盲审授权")
    if dim["weight"] == 0:
        return _module(key, "not_applicable", "本阶段学位论文评阅不计分")
    source = portrait["thesis_source"] or ""
    priority = ("formal_blind_review" if source.startswith("真实盲审") else
                "simulation_fallback" if source.startswith("模拟论文") else
                "approved_model_5dim" if source and dim["score"] is not None else "none")
    items = portrait["thesis_items"]
    paper = portrait["thesis_paper"]
    has_reference_reviews = paper is not None and db.execute(
        """SELECT 1 FROM paper_thesis_reviews WHERE version_id=? AND json_valid(result)
           AND json_extract(result,'$.review_role') NOT IN ('','standard') LIMIT 1""",
        (paper["version_id"],),
    ).fetchone() is not None
    metrics = {
        "thesis_status": portrait["thesis_status"], "source_priority": priority, "thesis_score": dim["score"],
        "thesis_weight": dim["weight"], "summary": portrait["thesis_summary"], "paper_meta": portrait["thesis_paper"],
        "verified_items_count": sum(item.get("status") == "已核验" for item in items), "total_items_count": len(items),
        "blind_review_count": portrait.get("thesis_official_blind_count", 0),
        "verdict": portrait.get("thesis_verdict"), "has_reference_reviews": has_reference_reviews,
    }
    return _module(key, "ok" if dim["score"] is not None else "missing", portrait["thesis_summary"], metrics, dim)


def _group_relations(db):
    return _records_by_student(db, "mentor_group_relations", "group_id,mentor_id,start_date,end_date", "1=1")


def _groups_for_student(db, actor, sid, cutoff):
    return [row for row in _group_relations(db).get(sid, []) if row["start_date"] <= cutoff
            and (row["end_date"] is None or row["end_date"] >= cutoff)
            and all(relation_allowed(db, actor, op, row) for op in ("view", "identity", "analyze"))]


def _group_directory(db):
    return memo(db, "portrait_group_directory", lambda: {
        row["id"]: dict(row) for row in db.execute("SELECT id,group_number,name,college,major FROM research_groups")
    })


def _mentor_directory(db):
    return memo(db, "portrait_mentor_directory", lambda: {
        row["id"]: dict(row) for row in db.execute(
            """SELECT m.id,m.name,p.title,p.direction FROM mentor_directory m
               LEFT JOIN mentor_profiles p ON p.mentor_id=m.id""",
        )
    })


def _student_group_ability(db, actor, group_id, cutoff):
    students = memo(db, "portrait_student_directory", lambda: {
        row["id"]: row for row in db.execute("SELECT id,active,college,major FROM students WHERE active=1")
    })
    scores = defaultdict(list)
    for sid in _group_relations(db):
        student = students.get(sid)
        if not student or not student_allowed(db, actor, sid) or not stage_read_allowed(db, actor, student):
            continue
        for gid in dict.fromkeys(row["group_id"] for row in _groups_for_student(db, actor, sid, cutoff)):
            scores[gid].append(visible_student_blind_score(db, actor, student, sid))
    abilities = {gid: compute_mentor_group_blind_ability(db, gid, values) for gid, values in scores.items()}
    ordered = sorted(abilities, key=lambda gid: (-abilities[gid]["ability_index"], gid))
    return {**abilities[group_id], "rank": ordered.index(group_id) + 1}


def aggregate_student_multi_source(
    db: sqlite3.Connection, actor_id: int, student_id: int, *, include_attribution: bool = True,
) -> dict[str, Any]:
    student = db.execute("SELECT * FROM students WHERE id=?", (student_id,)).fetchone()
    if student is None or not stage_read_allowed(db, actor_id, student):
        raise PermissionError
    portrait = load_effective_stage_portrait(db, actor_id, student_id)
    if not portrait:
        raise StagePortraitMissing
    dims = {item["name"]: item for item in portrait["items"]}
    courses = _courses(db, actor_id, student, dims[DIMENSIONS["progress_score"]])
    milestones = _milestones(db, actor_id, student, portrait)
    research = _research(db, actor_id, student, portrait, dims[DIMENSIONS["research_score"]])
    thesis = _thesis(db, actor_id, student, portrait, dims[DIMENSIONS["thesis_score"]])
    rels = _groups_for_student(db, actor_id, student_id, portrait["cutoff"])
    group_id = rels[0]["group_id"] if len({r["group_id"] for r in rels}) == 1 else None
    group = _group_directory(db).get(group_id)
    metrics = {"platform_notice": PLATFORM_NOTICE}
    if group:
        dim = dims[DIMENSIONS["mentor_score"]]
        ability = _student_group_ability(db, actor_id, group_id, portrait["cutoff"])
        metrics.update(group_id=group_id, group_number=group["group_number"], group_name=group["name"],
                       mentors=[_mentor_directory(db)[mid] for mid in dict.fromkeys(r["mentor_id"] for r in rels)],
                       group_strength_score=dim["score"], mentor_weight=dim["weight"],
                       blind_ability_index=ability["ability_index"], blind_mean_score=ability["mean_blind_score"],
                       potential_tag=ability["potential_tag"], ability_rank=ability["rank"])
    mentor = _module("mentor_group", "ok" if group else "missing", group["name"] if group else "待核对课题组归属",
                     metrics, dims[DIMENSIONS["mentor_score"]] if group else None)
    process = build_student_process_insight(db, actor_id, student_id, include_attribution=include_attribution)
    process_metrics = {key: process[key] for key in ("risk_level", "warnings", "top_signals", "attributions")}
    process_metrics.update(
        timeline_count=len(process["timeline"]),
        top_positive_factor=next((row for row in process["attributions"] if row["weighted_delta"] > 0), None),
        top_negative_factor=next((row for row in process["attributions"] if row["weighted_delta"] < 0), None),
    )
    inference = infer_student_from_latest(db, actor_id, student_id, explain=include_attribution)
    if (courses["status"] != "restricted" and milestones["status"] == "ok"
            and research["status"] not in ("restricted", "partial") and thesis["status"] != "restricted"):
        inference["binary_candidate"] = {
            "recommended": portrait["candidate_recommended"], "disagreement": portrait["candidate_model_disagreement"],
            "models": portrait["candidate_models"],
        }
    modules = {
        "courses": courses, "milestones": milestones, "research": research, "thesis": thesis, "mentor_group": mentor,
        "process_monitoring": _module("process_monitoring", "ok", process["risk_level"], process_metrics,
                                      tone="warning" if process["warnings"] else None),
        "triclass_inference": _module("triclass_inference", "ok" if inference["model_available"] else
                                      "partial" if inference["llm_rag"] else "missing",
                                      inference.get("predicted_label") or "暂无生效小模型预测", inference),
    }
    top, warning = thresholds(db)
    tier = score_tier(portrait["total"], top, warning)
    counts = Counter(module["status"] for module in modules.values())
    llm = inference["llm_rag"] or {}
    return {
        "student": {key: student[key] for key in ("id", "research_id", "name", "student_number", "college", "major", "level", "entry_year")},
        "cycle": portrait["cycle"], "stage": portrait["stage"], "cutoff": portrait["cutoff"],
        "params_version": portrait["params_version"], "top_threshold": top, "warning_threshold": warning,
        "overall_verdict": {
            "total_score": portrait["total"], "rule_tier": tier, "rule_label_triclass": inference.get("rule_label"),
            "triclass_model_label": inference.get("predicted_label"),
            "triclass_top_probability": inference.get("probabilities", {}).get("拔尖学生"),
            "llm_rag_label": llm.get("llm_label"), "three_way_consistency": inference.get("three_way_consistency"),
            "risk_level": process["risk_level"],
            "warning_triggered": any(node["overdue"] for node in milestones["metrics"].get("warning_nodes", [])),
            "evidence_coverage": {"ready": counts["ok"] + counts["partial"], "total": len(modules),
                                  "restricted": counts["restricted"], "missing": counts["missing"]},
            "summary_sentence": f"综合得分 {portrait['total']}（{tier}）" if tier else "综合评价待补充材料",
            "caliber_notice": "模拟口径 · 多源结论用于辅助评价，最终定档以专家人工复核为准。",
        },
        "modules": modules,
    }


def _mean(values):
    present = [value for value in values if value is not None]
    return round(mean(present), 2) if present else None


def _rate(count, total):
    return round(count * 100 / total, 1) if total else 0.0


def _statistics(rows, scope):
    evaluated = [row for row in rows if row["total"] is not None]
    selected = evaluated if scope == "evaluated" else rows
    tiers = Counter(row["tier"] for row in selected)
    pending = len(rows) - len(evaluated)
    return {
        "student_count": len(rows), "evaluated_count": len(evaluated), "pending_count": pending,
        "tier_counts": {"top": tiers["拔尖学生"], "normal": tiers["普通学生"], "warning": tiers["预警学生"], "pending": pending},
        "top_rate": _rate(tiers["拔尖学生"], len(selected)), "warning_rate": _rate(tiers["预警学生"], len(selected)),
        "mean_total_score": _mean(row["total"] for row in evaluated),
        "median_total_score": median(row["total"] for row in evaluated) if evaluated else None,
        "dim_means": {key: _mean(row[key] for row in selected) for key in (*DIMENSIONS, "course_mean")},
    }


def aggregate_group_profiles(
    db: sqlite3.Connection, actor_id: int, *, group_id: int | None = None,
    scope: Literal["evaluated", "due"] = "evaluated", exporting: bool = False,
) -> dict[str, Any]:
    return memo(db, ("group_portraits", actor_id, group_id, scope, exporting),
                lambda: _aggregate_group_profiles(db, actor_id, group_id, scope, exporting))


def _aggregate_group_profiles(db, actor, group_id, scope, exporting):
    if not all(has_category_grant(db, actor, cat, op) for cat in ("basic", "mentor_groups", "talent_evaluation")
               for op in ("view", "identity", "analyze")) or (
        exporting and not has_category_grant(db, actor, "talent_evaluation", "export")
    ):
        raise PermissionError
    user = db.execute("SELECT roles,school_view FROM users WHERE id=?", (actor,)).fetchone()
    mentor_scoped = "mentor" in json.loads(user["roles"]) and not user["school_view"]
    cycle_row = db.execute("SELECT cycle FROM stage_simulation_rules ORDER BY cutoff DESC,cycle DESC LIMIT 1").fetchone()
    cycle = cycle_row["cycle"] if cycle_row else None
    top, warning = thresholds(db)
    group_rows = defaultdict(list)
    group_mentors = defaultdict(dict)
    authorized = []
    for student in db.execute(
        """SELECT s.* FROM students s WHERE s.active=1 AND EXISTS
           (SELECT 1 FROM stage_simulation_students e WHERE e.student_id=s.id AND e.cycle=?) ORDER BY s.id""", (cycle,),
    ):
        sid = student["id"]
        if not stage_read_allowed(db, actor, student) or (exporting and not _permitted(db, actor, student, "talent_evaluation", ("export",))):
            continue
        try:
            portrait = load_effective_stage_portrait(db, actor, sid, cycle)
        except PermissionError:
            continue
        if not portrait:
            continue
        rels = _groups_for_student(db, actor, sid, portrait["cutoff"])
        dims = {item["name"]: item for item in portrait["items"]}
        scores = {key: dims[name]["score"] for key, name in DIMENSIONS.items()}
        course = _courses(db, actor, student, dims[DIMENSIONS["progress_score"]])
        if not _permitted(db, actor, student, "courses"):
            scores["progress_score"] = None
        research = _research(db, actor, student, portrait, dims[DIMENSIONS["research_score"]])
        blind_allowed = _permitted(db, actor, student, "blind_reviews", ("view",))
        if not blind_allowed or not _permitted(db, actor, student, "papers"):
            scores["thesis_score"] = None
        scores["research_score"] = research["metrics"].get("research_score")
        milestones = _milestones(db, actor, student, portrait)["metrics"]
        nodes = milestones.get("warning_nodes", [])
        failed = course["metrics"].get("failed_count", 0) if _permitted(db, actor, student, "courses") else 0
        warnings = process_warnings(portrait["total"], warning, failed, nodes)
        inference = infer_student_from_latest(db, actor, sid, explain=False, cycle=cycle)
        item = {
            "student_id": sid, **{key: student[key] for key in ("research_id", "name", "student_number", "level", "entry_year")},
            "stage": portrait["stage"], "total": portrait["total"], "tier": score_tier(portrait["total"], top, warning) or "待补材料",
            **scores, "course_mean": course["metrics"].get("mean_score"),
            "warning_triggered": any(node["overdue"] for node in nodes), "risk_level": warning_risk_level(warnings),
            "triclass_label": inference.get("predicted_label"), "triclass_top_prob": inference.get("probabilities", {}).get("拔尖学生"),
            "llm_label": (inference["llm_rag"] or {}).get("llm_label"),
        }
        aggregate_row = (item, research["metrics"], course["metrics"], inference, blind_allowed, visible_student_blind_score(db, actor, student, sid))
        authorized.append(item)
        for gid in dict.fromkeys(relation["group_id"] for relation in rels):
            group_rows[gid].append(aggregate_row)
        for relation in rels:
            mid = relation["mentor_id"]
            group_mentors[relation["group_id"]][mid] = _mentor_directory(db)[mid]
    groups = _group_directory(db)
    items = []
    for gid, rows in group_rows.items():
        students, researches, courses, inferences, blind_grants, blind_scores = zip(*rows)
        group = groups[gid]
        stats = _statistics(students, scope)
        ability = compute_mentor_group_blind_ability(db, gid, blind_scores)
        ability["blind_restricted"] = not all(blind_grants)
        if stats["mean_total_score"] is None:
            tier = "待补充评价数据"
        elif stats["top_rate"] >= 30 and stats["mean_total_score"] >= 84 and ability["ability_index"] >= 85:
            tier = "卓越拔尖培育组"
        elif stats["warning_rate"] >= 25 or stats["mean_total_score"] < 74 or ability["ability_index"] < 78:
            tier = "重点督导帮扶组"
        else:
            tier = "稳健发展培养组"
        top_papers = sum(row.get("top_journal_count", 0) for row in researches)
        citations = sum(row.get("total_citations", 0) for row in researches)
        counts = Counter(row.get("predicted_label") for row in inferences)
        items.append({
            "group_id": gid, "group_number": group["group_number"], "group_name": group["name"],
            "college": group["college"], "major": group["major"], "mentors": list(group_mentors[gid].values()),
            **stats, "stage_breakdown": dict(Counter(row["stage"] for row in students)),
            "group_tier_label": tier, "blind_ability": ability,
            "research_summary": {
                "avg_research_score": stats["dim_means"]["research_score"],
                **{f"{kind.removesuffix('s')}_count": sum(r.get("counts", {}).get(kind, 0) for r in researches)
                   for kind in RESEARCH_CATEGORIES},
                "top_journal_paper_count": top_papers, "per_capita_top_journal": round(top_papers / len(rows), 2),
                "total_citations": citations, "avg_citations": round(citations / len(rows), 2),
                "restricted_categories": sorted({c for r in researches for c in r.get("restricted_categories", [])}),
            },
            "process_risk": {
                "overdue_student_count": sum(row["warning_triggered"] for row in students),
                "failed_course_student_count": sum(course.get("failed_count", 0) > 0 for course in courses),
                "risk_high_count": sum(row["risk_level"] == "高风险" for row in students),
                "risk_medium_count": sum(row["risk_level"] == "中风险" for row in students),
                "warning_triggered_count": sum(row["warning_triggered"] for row in students),
            },
            "triclass_distribution": {
                "model_available": any(row["model_available"] for row in inferences),
                "counts": {label: counts[label] for label in CLASS_LABELS},
                "disagreement_count": sum(bool(row.get("disagreement")) for row in inferences),
            },
            "students": list(students),
        })
    for rank, item in enumerate(sorted(items, key=lambda row: (-row["blind_ability"]["ability_index"], row["group_id"])), 1):
        item["blind_ability"]["rank"] = rank
    items.sort(key=lambda row: (row["mean_total_score"] is None, -(row["mean_total_score"] or 0), row["group_id"]))
    benchmark = _statistics(authorized, scope)
    return {
        "mode": "simulation", "cycle": cycle, "scope": scope, "top_threshold": top, "warning_threshold": warning,
        "is_mentor_scoped": mentor_scoped,
        "scope_notice": ("当前为导师视角，仅汇总您指导及授权范围内的组内学生。" if mentor_scoped
                         else "按当前授权范围内在读学生汇总。") + PLATFORM_NOTICE,
        "institute_benchmark": {"mean_total": benchmark["mean_total_score"], "dim_means": benchmark["dim_means"],
                                "top_rate": benchmark["top_rate"], "warning_rate": benchmark["warning_rate"]},
        "summary": {
            "group_count": len(items), "total_students": benchmark["student_count"], "evaluated_students": benchmark["evaluated_count"],
            "highest_top_rate_group": max(items, key=lambda row: row["top_rate"])["group_name"] if items else None,
            "highest_ability_group": max(items, key=lambda row: row["blind_ability"]["ability_index"])["group_name"] if items else None,
            "attention_group_count": sum(row["group_tier_label"] == "重点督导帮扶组" for row in items),
        },
        "items": [row for row in items if group_id is None or row["group_id"] == group_id],
    }
