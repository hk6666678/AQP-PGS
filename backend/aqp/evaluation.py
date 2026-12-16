"""Immutable simulation rule drafts; activation is separately authorized."""

import hashlib
import json
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from statistics import mean, quantiles
from typing import Any, Literal, Never

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from aqp.analysis import Scope, credit_progress, outcome, sources
from aqp.authorization import allowed, stage_read_allowed, student_allowed
from aqp.exports import excel_report, table_excel_report
from aqp.mentor_groups import relation_allowed
from aqp.model_connection import invoke_model
from aqp.portrait_aggregator import (
    MODULE_LABELS,
    StagePortraitMissing,
    aggregate_group_profiles,
    aggregate_student_multi_source,
    load_effective_stage_portrait,
)
from aqp.research_outputs import current_participant
from aqp.stage_expert_review import (
    StageReview,
    comparison_snapshot,
    review_context,
    review_history,
    score_tier,
)
from aqp.stage_publication import (
    publication_block,
    publish_stage_evaluation,
)
from aqp.store import audit, connection


def _review_context_for(
    db: sqlite3.Connection, actor_id: int, student_id: int, result: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    from aqp.knowledge_base import retrieve_rag_context
    from aqp.stage_review_facts import build_review_facts

    snapshot = comparison_snapshot(result)
    facts, context_hash = build_review_facts(db, actor_id, student_id, result, snapshot)

    rag_query = f"{result['stage']} {score_tier(result['total']) or ''} {snapshot['comparison']['status']} 导师指导 预警 拔尖"
    rag_hits = retrieve_rag_context(db, rag_query, top_k=3)
    facts["rag_knowledge"] = [
        {
            "ref": f"K{idx + 1}",
            "title": h["doc_title"],
            "category": h["category"],
            "content": h["content"],
        }
        for idx, h in enumerate(rag_hits)
    ]
    context_hash = hashlib.sha256(
        (context_hash + json.dumps(facts["rag_knowledge"], ensure_ascii=False, sort_keys=True)).encode()
    ).hexdigest()
    return facts, context_hash


class StagePublication(BaseModel):
    mode: Literal["formal", "simulation"] = "formal"
    reason: str = ""
    corrected_progress_score: float | None = None
    corrected_thesis_score: float | None = None


def simulation_band(total: float | None, dimensions: list[float]) -> str:
    if total is None:
        return "数据不完整"
    if total >= 85:
        return "拔尖潜力（模拟分数段）"
    if total < 70:
        return "常规培养（模拟分数段）"
    if sum(value >= 0.8 for value in dimensions) >= 2:
        return "偏科特长型（模拟分数段）"
    return "待核查维度表现"


def simulation_percentiles(scores: list[float]) -> dict[str, float] | None:
    if len(scores) < 5:
        return None
    cutoffs = quantiles(scores, n=100, method="inclusive")
    return {f"p{p}": round(cutoffs[p - 1], 2) for p in (50, 75, 90)}


def rolling_summary(benchmark_year: int, points: list[tuple[int, float]]) -> dict[str, Any]:
    counts: dict[int, int] = {}
    for year, _ in points:
        counts[year] = counts.get(year, 0) + 1
    return {"count": len(points), "start_year": benchmark_year - 5, "end_year": benchmark_year - 1,
            "covered_years": sorted(counts), "annual_counts": counts,
            "percentiles": simulation_percentiles([score for _, score in points])}


def synthetic_rolling_benchmark(benchmark_year: int) -> dict[str, Any]:
    """Fixed fictitious snapshots. A cohort can be scored again the next year."""
    latest: dict[tuple[int, int], tuple[int, float | None]] = {}
    for year in range(max(2020, benchmark_year - 5), min(2027, benchmark_year)):
        for cohort in (year - 1, year):
            for index in range(24):
                score = None if index == 23 else float(55 + (index * 11 + year * 3 + cohort) % 44)
                latest[cohort, index] = (year, score)
    result = rolling_summary(benchmark_year, [(year, score) for year, score in latest.values() if score is not None])
    return {**result, "scenario": "synthetic-history-v1", "excluded_incomplete": sum(
        score is None for _, score in latest.values()
    )}


def simulation_signals(inputs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    available = {item["feature"]: item for item in inputs}
    definitions = (
        ("学术基础", ("course_pass_ratio",), "入学成绩与同届 GPA 排名待核查"),
        ("科研产出", ("research_paper_count", "patent_count"), "成果质量和产出速度待核查"),
        ("学术影响", ("latest_citation_count", "conference_count"), "引用增长和国际会议口头报告待核查"),
        ("创新突破", (), "选题迭代与中期、盲审创新性评价尚未接入评分证据"),
        ("资源获得", ("award_count",), "奖项仅作参考，人才项目、奖学金和托举计划待核查"),
        ("成长轨迹", (), "成长加速度与关键节点突破速度尚未接入评分证据"),
    )
    return [
        {
            "name": name,
            "note": note,
            "items": [
                {key: available[feature].get(key) for key in ("feature", "value", "missing")}
                for feature in features if feature in available
            ],
        }
        for name, features, note in definitions
    ]


def six_signal_trial(inputs: list[dict[str, Any]], signals: dict[str, Any]) -> dict[str, Any]:
    scores = {item["feature"]: item["normalized"] for item in inputs}
    levels = []
    for row, expected in zip(simulation_signals(inputs), (1, 2, 2, 0, 1, 0), strict=True):
        values = [scores[item["feature"]] for item in row["items"]]
        score = mean(values) if expected and len(values) == expected and all(value is not None for value in values) else None
        levels.append({"name": row["name"], "score": score, "basis": "、".join(
            item["feature"] for item in row["items"]
        )})
    milestones = {
        row["label"]: row["observations"][-1]["mean"]
        for row in signals.get("milestone_trends", []) if row["observations"]
    }
    levels[3].update(
        score=mean(milestones.values()) / 100 if {"选题", "中期"} <= milestones.keys() else None,
        basis="最新有实际日期的百分制选题和中期均分，作为创新突破的演示代理",
    )
    courses = signals.get("course_trend", {}).get("observations", [])
    levels[5].update(
        score=max(0.0, min(1.0, 0.5 + (courses[-1]["mean"] - courses[0]["mean"]) / 100)) if len(courses) >= 2 else None,
        basis="首末学期课程均分差，50 分表示无变化，作为成长轨迹的演示代理",
    )
    values = [level["score"] for level in levels]
    return {"levels": levels, "total": round(100 * mean(values), 2) if all(v is not None for v in values) else None}


def screened_trial_decision(checks: list[dict[str, str]], trial: dict[str, Any]) -> str:
    if any(check["status"] == "未通过" for check in checks):
        return "前置条件未通过，未进入模拟分层"
    if any(check["status"] != "通过" for check in checks):
        return "前置条件待核查，暂不分层"
    if trial["total"] is None:
        return "六类信号证据不足，暂不分层"
    return simulation_band(trial["total"], [level["score"] for level in trial["levels"]])


def course_rank_screening(
    db: Any, actor: int, student: Any, direction: str,
) -> dict[str, str]:
    check = {"name": "同届同方向课程排名", "status": "待核查"}
    if not direction:
        return {**check, "reason": "未登记学生研究方向"}
    scope = student["college"], student["major"]
    if not all(allowed(db, actor, category, op, *scope)
               for category in ("basic", "courses") for op in ("view", "analyze")):
        return {**check, "reason": "当前授权不足以核查同方向课程排名"}
    averages = {}
    for peer in db.execute(
        """SELECT id,payload FROM students
           WHERE active=1 AND college=? AND major=? AND entry_year=?
             AND trim(json_extract(payload,'$.研究方向'))=?""",
        (*scope, student["entry_year"], direction),
    ):
        if not student_allowed(db, actor, peer["id"]):
            continue
        courses: dict[str, list[float]] = {}
        for record in db.execute(
            "SELECT course_code,payload FROM course_records WHERE student_id=? AND active=1 AND state='linked'",
            (peer["id"],),
        ):
            payload = json.loads(record["payload"])
            if payload.get("评分制度") != "百分制" or (
                payload.get("所属学院", payload.get("学院")), payload.get("专业")
            ) != scope:
                continue
            try:
                score = float(payload.get("原始成绩") or "")
            except (TypeError, ValueError):
                continue
            if 0 <= score <= 100:
                courses.setdefault(record["course_code"], []).append(score)
        if courses:
            averages[peer["id"]] = round(mean(mean(values) for values in courses.values()), 2)
    if student["id"] not in averages:
        return {**check, "reason": "该学生没有可比较的百分制课程成绩"}
    count = len(averages)
    if count < 5:
        return {**check, "reason": f"当前只有 {count} 名可比学生，至少需要 5 名"}
    own = averages[student["id"]]
    rank = 1 + sum(value > own for value in averages.values())
    return {
        **check,
        "status": "通过" if rank * 10 <= count * 7 else "未通过",
        "reason": f"均分 {own:.2f}，同院同专业同届同方向第 {rank}/{count} 名；同分并列，前 70% 通过",
    }


SOURCE_CATEGORY = {
    "research_paper_count": "research_papers",
    "patent_count": "patents",
    "award_count": "awards",
    "conference_count": "conferences",
    "latest_citation_count": "research_papers",
    "course_pass_ratio": "courses",
}


class Metric(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    feature: Literal[
        "course_pass_ratio",
        "research_paper_count",
        "patent_count",
        "award_count",
        "conference_count",
        "latest_citation_count",
    ]
    weight: float = Field(gt=0)
    minimum: float = Field(ge=0)
    maximum: float = Field(gt=0)


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, pattern=r".*\S.*")
    college: str = Field(min_length=1)
    major: str = Field(min_length=1)
    mode: Literal["simulation"]
    metrics: list[Metric] = Field(min_length=1, max_length=6)
    previous_id: int | None = Field(default=None, ge=1)
    expected_version: int = Field(ge=0)


class Activation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    confirmed_by: str = Field(min_length=1, pattern=r".*\S.*")
    basis: str = Field(min_length=1, pattern=r".*\S.*")
    acknowledge_simulation: Literal[True]


def builtin_evaluation(college: str, major: str) -> dict[str, Any]:
    dimensions = [
        ("学术基础", [("course_pass_ratio", 1)]),
        ("科研产出", [("research_paper_count", 3), ("patent_count", 2)]),
        ("学术影响", [("award_count", 2), ("conference_count", 2), ("latest_citation_count", 20)]),
    ]
    # Consistent demonstration judgments: foundation and output are equally
    # important and each is twice as important as impact.
    matrix = [[1.0, 1.0, 2.0], [1.0, 1.0, 2.0], [0.5, 0.5, 1.0]]
    size = len(matrix)
    columns = [sum(column) for column in zip(*matrix, strict=True)]
    weights = [sum(value / column for value, column in zip(row, columns, strict=True)) / size for row in matrix]
    eigenvalue = sum(
        sum(value * weight for value, weight in zip(row, weights, strict=True)) / row_weight
        for row, row_weight in zip(matrix, weights, strict=True)
    ) / size
    ratio = max(0.0, (eigenvalue - size) / (size - 1) / 0.58)
    if ratio >= 0.10:
        raise ValueError("内置模拟 AHP 判断矩阵未通过一致性检验")
    return {
        "name": "内置多维模拟评分 v2", "mode": "simulation", "builtin": True,
        "college": college, "major": major,
        "ahp": {"matrix": matrix, "consistency_ratio": ratio, "dimensions": [
            {"name": name, "weight": weight, "features": [feature for feature, _ in metrics]}
            for (name, metrics), weight in zip(dimensions, weights, strict=True)
        ]},
        "metrics": [
            {"feature": feature, "weight": weight / len(metrics), "minimum": 0, "maximum": maximum}
            for (_, metrics), weight in zip(dimensions, weights, strict=True)
            for feature, maximum in metrics
        ],
    }


class OutputIndex:
    """Share decoded source rows within one bulk read; never cache authorization."""

    def __init__(self):
        self.tables = {}
        self.version = None

    def matches(self, db, table, number):
        version = db.execute("PRAGMA data_version").fetchone()[0]
        if version != self.version:
            self.tables.clear()
            self.version = version
        if table not in self.tables:
            by_student = {}
            for row in db.execute(f"SELECT * FROM {table}_outputs WHERE active=1 ORDER BY id"):
                payload = json.loads(row["payload"])
                for participant_number in {p["student_number"] for p in payload["participants"]}:
                    by_student.setdefault(participant_number, []).append((row, payload))
            self.tables[table] = by_student
        return self.tables[table].get(number, ())


def register_evaluation(app: FastAPI, path: Path, current: Callable[..., Any]) -> tuple[Callable[..., dict[str, Any]], Callable[..., dict[str, Any]], Callable[..., dict[str, Any]]]:
    def deny(db: Any, actor: int, target: str, message: str) -> Never:
        # Matches the analysis module: refusals stay auditable.
        audit(db, actor, "evaluation.access", target, "denied")
        db.commit()
        raise HTTPException(403, message)

    def authorize(db: Any, actor: int, config: dict[str, Any], operation: str) -> None:
        if not allowed(
            db,
            actor,
            "talent_evaluation",
            operation,
            config["college"],
            config["major"],
        ):
            deny(db, actor, "restricted", "人才评价授权不足")

    def authorized_stage(
        db: sqlite3.Connection, actor: int, student_id: int,
    ) -> tuple[dict[str, Any] | None, bool]:
        student = db.execute(
            "SELECT id,active,college,major FROM students WHERE id=?", (student_id,)
        ).fetchone()
        if not student or not stage_read_allowed(db, actor, student):
            deny(db, actor, str(student_id), "学生当前范围或阶段评价授权不足")
        scope = student["college"], student["major"]
        try:
            result = load_effective_stage_portrait(db, actor, student_id, published_scores=False)
        except PermissionError:
            deny(db, actor, str(student_id), "导师或课题组不在授权范围")
        return result, allowed(db, actor, "talent_evaluation", "maintain", *scope)

    @app.get("/api/evaluation/institute-profile")
    def institute_profile(
        request: Request, scope: Literal["evaluated", "due"] = "evaluated"
    ) -> dict[str, Any]:
        return load_institute_profile(request, scope)

    def load_institute_profile(request: Request, scope: str, exporting: bool = False) -> dict[str, Any]:
        from aqp.institute_profile import institute_portrait

        with connection(path) as db:
            actor, _ = current(db, request)
            db.execute("BEGIN IMMEDIATE")
            try:
                result = institute_portrait(db, actor["id"], scope, exporting=exporting)
            except PermissionError:
                deny(db, actor["id"], "institute-profile", "阶段评价查看或导出授权不足" if exporting else "阶段评价查看授权不足")
            audit(db, actor["id"], "evaluation.institute_export" if exporting else "evaluation.institute_trial",
                  "institute-profile", details={"scope": scope})
            db.commit()
            return result

    @app.get("/api/evaluation/institute-profile/export.xlsx")
    def export_institute_profile(
        request: Request, scope: Literal["evaluated", "due"] = "evaluated",
    ) -> Response:
        profile = load_institute_profile(request, scope, exporting=True)
        return table_excel_report(
            "研究院总体画像", ["评价周期", "培养阶段", "姓名", "综合分", "分档", "拔尖候选", "培养进度预警"],
            (
                [profile["cycle"], stage["stage"], student["name"], student["total"], student["tier"],
                 "是" if student["candidate"] else "否", "是" if student["warning"] else "否"]
                for stage in profile["stages"] for student in stage["tier_students"]
                if scope == "due" or student["total"] is not None
            ),
            "institute-profile",
        )

    @app.get("/api/evaluation/students/{student_id}/multi-source")
    def student_multi_source(student_id: int, request: Request, include_attribution: bool = True):
        with connection(path) as db:
            db.execute("BEGIN")
            actor, _ = current(db, request)
            try:
                return aggregate_student_multi_source(db, actor["id"], student_id, include_attribution=include_attribution)
            except PermissionError:
                db.rollback()
                deny(db, actor["id"], str(student_id), "学生当前范围或阶段评价授权不足")
            except StagePortraitMissing as error:
                raise HTTPException(404, "暂无阶段试算") from error

    def load_group_profiles(request, scope, group_id=None, *, exporting=False):
        with connection(path) as db:
            db.execute("BEGIN")
            actor, _ = current(db, request)
            try:
                profile = aggregate_group_profiles(db, actor["id"], group_id=group_id, scope=scope, exporting=exporting)
            except PermissionError:
                db.rollback()
                deny(db, actor["id"], "group-profile", "课题组画像查看或导出授权不足")
            if group_id is not None and not profile["items"]:
                raise HTTPException(404, "未找到授权课题组画像")
            return profile

    @app.get("/api/evaluation/group-profile")
    def group_profiles(request: Request, scope: Literal["evaluated", "due"] = "evaluated"):
        return load_group_profiles(request, scope)

    @app.get("/api/evaluation/group-profile/export.xlsx")
    def export_group_profiles(request: Request, scope: Literal["evaluated", "due"] = "evaluated"):
        profile = load_group_profiles(request, scope, exporting=True)
        return table_excel_report(
            "课题组画像评价", ["周期", "课题组", "在读", "已评", "均分", "拔尖率 (%)", "盲审能力指数", "人均顶刊", "人均引用", "培养等级"],
            ([profile["cycle"], row["group_name"], row["student_count"], row["evaluated_count"],
              row["mean_total_score"], row["top_rate"], row["blind_ability"]["ability_index"],
              row["research_summary"]["per_capita_top_journal"], row["research_summary"]["avg_citations"],
              row["group_tier_label"]] for row in profile["items"]),
            "group-profile",
        )

    @app.get("/api/evaluation/group-profile/{group_id}")
    def group_profile_detail(group_id: int, request: Request, scope: Literal["evaluated", "due"] = "evaluated"):
        return load_group_profiles(request, scope, group_id)

    @app.get("/api/students/{student_id}/stage-evaluation")
    def student_stage_evaluation(
        student_id: int, request: Request, mode: Literal["simulation"] = "simulation"
    ) -> dict[str, Any] | None:
        with connection(path) as db:
            actor, _ = current(db, request)
            db.execute("BEGIN IMMEDIATE")
            result, can_write = authorized_stage(db, actor["id"], student_id)
            if result is not None:
                restricted = result["thesis_restricted"] or bool(result["research_restricted"])
                pub = publication_block(
                    db, student_id, result["cycle"],
                    restricted=restricted,
                )
                result = dict(load_effective_stage_portrait(db, actor["id"], student_id) or result)
                snapshot = comparison_snapshot(result)
                result.update(
                    score_tier=score_tier(result["total"], result["top_threshold"], result["warning_threshold"]),
                    mentor_group=_student_mentor_group(db, actor["id"], student_id, result["cycle"]),
                    review_comparison=snapshot["comparison"],
                    review_context=review_context(snapshot),
                    review_can_write=can_write and not restricted,
                    review_history=[] if restricted else review_history(db, student_id, result["cycle"]),
                    **pub,
                )
            audit(db, actor["id"], "evaluation.stage_trial", str(student_id), details={"mode": mode})
            db.commit()
            return result

    @app.post("/api/students/{student_id}/stage-evaluation/publications", status_code=201)
    def publish_stage(student_id: int, body: StagePublication, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            result, can_write = authorized_stage(db, actor["id"], student_id)
            if result is None:
                raise HTTPException(404, "暂无阶段试算")
            if not can_write:
                deny(db, actor["id"], str(student_id), "阶段评价发布授权不足")
            pub = publish_stage_evaluation(
                db,
                actor,
                student_id,
                result["cycle"],
                body.mode,
                body.reason,
                body.corrected_progress_score,
                body.corrected_thesis_score,
            )
            audit(db, actor["id"], "evaluation.stage_publish", str(student_id), details={"mode": body.mode})
            return pub

    @app.post("/api/students/{student_id}/stage-evaluation/reviews", status_code=201)
    def save_stage_review(student_id: int, body: StageReview, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            result, can_write = authorized_stage(db, actor["id"], student_id)
            if result is None:
                raise HTTPException(404, "暂无阶段试算")
            if not can_write or result["thesis_restricted"] or result["research_restricted"]:
                deny(db, actor["id"], str(student_id), "专家复核授权不足")
            snapshot = comparison_snapshot(result)
            if body.context != review_context(snapshot):
                raise HTTPException(409, "试算结果已变化，请重新打开画像后复核")
            cursor = db.execute(
                """INSERT INTO simulation_stage_reviews
                   (student_id, cycle, decision, reason, reviewer_id, reviewer, snapshot)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (student_id, result["cycle"], body.decision, body.reason, actor["id"],
                 actor["username"], json.dumps(snapshot, ensure_ascii=False)),
            )
            audit(db, actor["id"], "evaluation.stage_review", str(cursor.lastrowid))
            return {"review_history": review_history(db, student_id, result["cycle"])}

    @app.post("/api/students/{student_id}/stage-evaluation/explanation")
    def explain_stage_review(student_id: int, request: Request, force: bool = False) -> dict[str, Any]:
        from aqp.model_connection import config_from

        with connection(path) as db:
            actor, _ = current(db, request)
            result, _ = authorized_stage(db, actor["id"], student_id)
            if result is None:
                raise HTTPException(404, "暂无阶段试算")
            facts, context_hash = _review_context_for(db, actor["id"], student_id, result)
            cfg, _ = config_from(db)
            model_name = cfg.model or "default"
            evidence_index = _build_evidence_index(facts)
            for item in facts["rag_knowledge"]:
                evidence_index[item["ref"]] = {
                    "ref": item["ref"],
                    "kind": f"知识库 RAG（{item['category']}）",
                    "title": item["title"],
                    "score": None,
                    "detail": item["content"],
                }
            if not force:
                cached = db.execute(
                    """SELECT explanation, created_at, model FROM stage_explanations
                       WHERE student_id=? AND cycle=? AND context_hash=? AND model=?""",
                    (student_id, result["cycle"], context_hash, model_name),
                ).fetchone()
                if cached is not None:
                    return {
                        "review_explanation": str(cached["explanation"]),
                        "cached": True,
                        "generated_at": int(cached["created_at"]),
                        "model": str(cached["model"]),
                        "evidence_index": evidence_index,
                    }

        explanation = invoke_model(
            path, "review",
            "你是一位资深高校研究生院评审专家。系统已完成该生的百分制多维模拟评分并聚合了脱敏档案事实，"
            "请为导师和研究生院领导撰写一份详实、专业、有据可查的「研究生阶段专家评审意见书」，"
            "便于直接用于师生深度谈话与专家复核。\n"
            "硬性格式与真实性要求：\n"
            "1. 严格输出以下5个自然段，每段独占一行且必须以对应编号和标题原样开头，全文控制在700至900字之间（缺关键材料暂缓出分时可适当精简至450字左右）。\n"
            "2. 严禁使用 Markdown 星号 **、井号 #、竖线表格 | 或无序列表符号；所有数字、排名、百分位、期刊级别和评语引用必须严格来自下方 JSON 事实，严禁编造或估算（例如只有 cohort_benchmark.available 为 true 时才可引用真实排位与均分）。\n"
            "3. 导师组实力属于培养平台条件，不可写成学生个人能力；权重为0%（本阶段不适用）的维度不视为缺项；引用开题/中期评语、科研成果或论文分项时自然带出证据编号（如 M1、R1、T1）。\n"
            "4. 事实未提供的信息写「原因待核」；口径为模拟试算，最终定档由专家人工复核确认。\n\n"
            "1. 综合定档与同届定位：点明当前培养阶段、截止日、模拟综合总分（或暂缓出分）、四档结论及距上一档线差值（gap_to_top / gap_to_pass），结合 cohort_benchmark 说明该生在同阶段有效样本中的真实排位、均分与中位数对比。\n"
            "2. 四维得分拆解与贡献：逐一拆解导师组实力、课程成绩与培养进展、科研成果、学位论文四项的得分、权重、加权贡献（weighted_contribution）与拖累分（drag_points），明确指出哪一维拉高最多、哪一维拖累最重，并结合 course_summary 说明课程通过率、均分及挂科情况。\n"
            "3. 核心优势与代表成果：结合 milestone_comments（如 M1/M2）中的积极评价、research.evidence（如 R1/R2）命中的知名期刊级别与署名折算、以及 thesis_review.items（如 T1–T5）的高分维度，深入剖析该生的核心学术竞争力。\n"
            "4. 短板风险与分歧核查：指出拉低总分的薄弱维度、课程挂科或评语指出的具体不足、必需材料缺项、待匹配成果与逾期节点（overdue_nodes）；重点核查规则分档与分类模型（决策树/神经网络）推荐是否一致或存在分歧，点明人工复核应优先核验的证据。\n"
            "5. 分阶段导师指导清单：结合 drag_points 最大的提分杠杆与具体薄弱证据，给出2至3条具体可落地的指导行动（写清针对的短板、建议推进节点、具体交付物与下次复核判断标准），拔尖生侧重冲刺顶刊与拔尖培育，普通生侧重精准补短板，预警生侧重约谈督导与限期整改。\n"
            + json.dumps(facts, ensure_ascii=False),
            external_review_text="请依据以下脱敏模拟计分事实解释评价结果。\n" + json.dumps({
                "comparison": {key: facts["comparison"][key] for key in
                               ("rule_total", "top_threshold", "pass_threshold", "gap_to_top", "gap_to_pass")},
                "dimensions": [{key: item[key] for key in ("name", "score", "weight_percent")}
                               for item in facts["dimensions"]],
            }, ensure_ascii=False),
        )
        now = int(time.time())
        with connection(path) as db:
            # 模型生成耗时数秒至数十秒，期间授权可能被撤销：
            # 交付前复核，未通过则丢弃输出且不写缓存。
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            latest, _ = authorized_stage(db, actor["id"], student_id)
            if latest is None or _review_context_for(db, actor["id"], student_id, latest)[1] != context_hash:
                raise HTTPException(409, "评审依据已变化，请重新生成")
            db.execute(
                """INSERT INTO stage_explanations (student_id, cycle, context_hash, model, explanation, created_at)
                   VALUES (?,?,?,?,?,?)
                   ON CONFLICT(student_id, cycle, context_hash, model)
                   DO UPDATE SET explanation=excluded.explanation, created_at=excluded.created_at""",
                (student_id, result["cycle"], context_hash, model_name, explanation, now),
            )
            db.commit()
        return {
            "review_explanation": explanation,
            "cached": False,
            "generated_at": now,
            "model": model_name,
            "evidence_index": evidence_index,
        }

    @app.get("/api/students/{student_id}/stage-evaluation/dossier")
    def export_stage_dossier(student_id: int, request: Request) -> Response:
        import io
        from datetime import datetime
        from urllib.parse import quote

        from docx import Document

        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            result, _ = authorized_stage(db, actor["id"], student_id)
            if result is None:
                raise HTTPException(404, "暂无阶段试算")
            # students.level is the imported 培养层次 (硕士/博士); there is no degree_level column.
            stu = db.execute(
                "SELECT student_number, name, college, major, level, entry_year FROM students WHERE id=?",
                (student_id,),
            ).fetchone()
            if not allowed(db, actor["id"], "talent_evaluation", "export", stu["college"], stu["major"]):
                deny(db, actor["id"], str(student_id), "缺少阶段评价导出授权")
            _, context_hash = _review_context_for(db, actor["id"], student_id, result)
            mg = _student_mentor_group(db, actor["id"], student_id, result["cycle"])
            history = (
                []
                if result["thesis_restricted"] or result["research_restricted"]
                else review_history(db, student_id, result["cycle"])
            )
            exp_row = db.execute(
                """SELECT explanation, model, created_at FROM stage_explanations
                   WHERE student_id=? AND cycle=? AND context_hash=? ORDER BY created_at DESC LIMIT 1""",
                (student_id, result["cycle"], context_hash),
            ).fetchone()
            snapshot = comparison_snapshot(result)
            multi_source = aggregate_student_multi_source(db, actor["id"], student_id, include_attribution=False)
            result = load_effective_stage_portrait(db, actor["id"], student_id) or result
            report_no = f"AQP-REV-{student_id}-{result['cycle']}-{review_context(snapshot)[:8].upper()}"

        doc = Document()
        doc.add_heading("研究生阶段专家评审意见书（模拟归档版）", level=0)
        doc.add_paragraph(
            f"报告编号：{report_no}    |    培养周期：{result['cycle']}    |    培养阶段：{result['stage']}"
        )
        doc.add_paragraph(
            f"数据截止日：{result['cutoff']}    |    规则版本：{result['rule_version']}    |    导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}"
        )

        doc.add_heading("一、学生与导师组概况", level=1)
        if stu:
            doc.add_paragraph(
                f"姓名：{stu['name'] or '—'}    学号：{stu['student_number'] or '—'}    "
                f"学院/专业：{stu['college'] or '—'} / {stu['major'] or '—'}    "
                f"层次/年级：{stu['level'] or '—'} {stu['entry_year'] or ''}级"
            )
        if mg:
            mentor_str = "、".join(
                f"{m['name']}（{m['title']}）" if m.get("title") else m["name"]
                for m in mg.get("mentors", [])
            ) or "—"
            doc.add_paragraph(
                f"所属课题组：{mg.get('group_name') or '—'}（{mg.get('group_number') or '—'}）    "
                f"指导教师：{mentor_str}    导师组实力分：{mg.get('score') if mg.get('score') is not None else '—'}"
            )

        doc.add_heading("二、多维评分与模型对照", level=1)
        tier = score_tier(result["total"], result["top_threshold"], result["warning_threshold"]) or "待补材料（暂缓分档）"
        doc.add_paragraph(
            f"规则综合总分：{result['total'] if result['total'] is not None else '暂缓出分'}    |    "
            f"分档结论：{tier}    |    对照状态：{snapshot['comparison']['status']}"
        )
        tbl = doc.add_table(rows=1, cols=5)
        for idx, h in enumerate(["评价维度", "得分", "权重", "状态", "依据"]):
            tbl.rows[0].cells[idx].text = h
        for item in result.get("items", []):
            r = tbl.add_row().cells
            r[0].text = str(item.get("name", ""))
            r[1].text = str(item["score"]) if item.get("score") is not None else "—"
            r[2].text = f"{item.get('weight', 0)}%"
            r[3].text = str(item.get("status", ""))
            r[4].text = str(item.get("basis", ""))

        summary = doc.add_table(rows=1, cols=3)
        for cell, heading in zip(summary.rows[0].cells, ("多源模块", "状态", "结论")):
            cell.text = heading
        for key, module in multi_source["modules"].items():
            for cell, value in zip(summary.add_row().cells, (MODULE_LABELS[key], module["status"], module["headline"])):
                cell.text = value
        inference = multi_source["modules"]["triclass_inference"]["metrics"]
        if inference.get("probabilities"):
            doc.add_paragraph("小模型预测 · " + " / ".join(f"{label} {value:.1%}" for label, value in inference["probabilities"].items()))
        if rag := inference.get("llm_rag"):
            doc.add_paragraph(f"大模型 RAG 识别 · {rag['llm_label']}（置信度 {rag['confidence']}）")

        doc.add_heading("三、AI 评审专家详评报告", level=1)
        if exp_row:
            for para in str(exp_row["explanation"]).splitlines():
                if para.strip():
                    doc.add_paragraph(para.strip())
        else:
            doc.add_paragraph("尚未生成 AI 评审专家详评，请先在个人画像页生成后重新导出。")

        doc.add_heading("四、专家人工复核记录", level=1)
        if history:
            for h in history:
                doc.add_paragraph(
                    f"复核结论：{h['decision']}    复核人：{h['reviewer']}    时间：{h['reviewed_at']}\n"
                    f"复核理由：{h['reason']}"
                )
        else:
            doc.add_paragraph("暂无专家人工复核记录。")

        doc.add_paragraph("\n评审专家签字：____________________        复核日期：____年____月____日")

        buf = io.BytesIO()
        doc.save(buf)
        filename = quote(f"专家评审意见书_{stu['name'] if stu and stu['name'] else student_id}_{report_no}.docx")
        return Response(
            content=buf.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
        )

    @app.get("/api/evaluation-rules")
    def listing(request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            items = []
            for row in db.execute("SELECT * FROM evaluation_rules ORDER BY id DESC"):
                config = json.loads(row["config"])
                if allowed(
                    db,
                    actor["id"],
                    "talent_evaluation",
                    "view",
                    config["college"],
                    config["major"],
                ):
                    items.append({**dict(row), "config": config})
            audit(db, actor["id"], "evaluation.list", "rules")
            db.commit()
            return {"items": items}

    def inputs(
        db: Any, actor: int, student_id: int, config: dict[str, Any], output_index: OutputIndex | None = None
    ) -> tuple[list[dict[str, Any]], str]:
        student = db.execute(
            "SELECT * FROM students WHERE id=? AND active=1", (student_id,)
        ).fetchone()
        if student is None or not student_allowed(db, actor, student_id):
            deny(db, actor, str(student_id), "学生当前范围不可访问")
        if (
            student["college"] != config["college"]
            or student["major"] != config["major"]
        ):
            deny(db, actor, str(student_id), "学生不在规则范围")
        for category in ["basic", "talent_evaluation"]:
            for operation in ["view", "identity", "analyze"]:
                if not allowed(
                    db, actor, category, operation, student["college"], student["major"]
                ):
                    deny(db, actor, str(student_id), "评价当前授权不足")
        result = []
        for metric in config["metrics"]:
            feature = metric["feature"]
            category = SOURCE_CATEGORY[feature]
            for operation in ["view", "identity", "analyze"]:
                if not allowed(
                    db, actor, category, operation, student["college"], student["major"]
                ):
                    deny(db, actor, str(student_id), "指标来源授权不足")
            evidence = []
            value = None
            missing = "尚无可查证来源记录"
            if category != "courses":
                table = "research" if category == "research_papers" else category
                records = output_index.matches(db, table, student["student_number"]) if output_index else (
                    (row, json.loads(row["payload"])) for row in db.execute(
                        f"SELECT * FROM {table}_outputs WHERE active=1 ORDER BY id"
                    )
                )
                for row, payload in records:
                    matches = [
                        p
                        for p in payload["participants"]
                        if p["student_number"] == student["student_number"]
                    ]
                    if not matches:
                        continue
                    for participant in matches:
                        for operation in ["view", "identity", "analyze"]:
                            if not current_participant(
                                db, actor, category, operation, participant
                            )[0]:
                                deny(db, actor, str(row["id"]), "来源记录当前范围不可访问")
                    item = {
                        "category": category,
                        "record_id": row["id"],
                        "business_key": row["business_key"],
                        "title": payload.get("title"),
                        "source_department": (
                            source[0]
                            if (
                                source := db.execute(
                                    f"SELECT source_department FROM {table}_output_versions WHERE output_id=? ORDER BY version DESC LIMIT 1",
                                    (row["id"],),
                                ).fetchone()
                            )
                            else None
                        ),
                        "version": row["version"],
                    }
                    if feature == "latest_citation_count":
                        citation = db.execute(
                            "SELECT snapshot_date,version,count FROM research_citations WHERE output_id=? ORDER BY snapshot_date DESC,version DESC LIMIT 1",
                            (row["id"],),
                        ).fetchone()
                        item["citation"] = dict(citation) if citation else None
                    evidence.append(item)
                if evidence:
                    if feature == "latest_citation_count":
                        if all(e["citation"] is not None for e in evidence):
                            value = sum(e["citation"]["count"] for e in evidence)
                        else:
                            missing = "部分成果缺少引用快照"
                    else:
                        value = len(evidence)
            else:
                rules = [
                    dict(r)
                    for r in db.execute(
                        "SELECT * FROM pass_rules WHERE college=? AND category='courses' ORDER BY id",
                        (student["college"],),
                    )
                ]
                statuses = []
                for row in db.execute(
                    "SELECT * FROM course_records WHERE student_id=? AND state='linked' AND active=1 ORDER BY id",
                    (student_id,),
                ):
                    payload = json.loads(row["payload"])
                    if (
                        payload.get("所属学院", payload.get("学院")) != student["college"]
                        or payload.get("专业") != student["major"]
                    ):
                        # 学生档案更正学院/专业后，旧课程记录口径不一致：
                        # 排除出通过比例并在证据中披露，交由数据纠错流程处理。
                        evidence.append(
                            {
                                "category": "courses",
                                "record_id": row["id"],
                                "course_code": row["course_code"],
                                "term": row["term"],
                                "attempt": row["attempt"],
                                "version": row["version"],
                                "source_row_id": row["source_row_id"],
                                "status": "范围不一致已排除",
                                "pass_rule_id": None,
                            }
                        )
                        continue
                    status, pass_rule = outcome(payload, rules)
                    statuses.append(status)
                    evidence.append(
                        {
                            "category": "courses",
                            "record_id": row["id"],
                            "course_code": row["course_code"],
                            "term": row["term"],
                            "attempt": row["attempt"],
                            "version": row["version"],
                            "source_row_id": row["source_row_id"],
                            "status": status,
                            "pass_rule_id": pass_rule,
                        }
                    )
                if statuses and "未知" not in statuses:
                    value = statuses.count("通过") / len(statuses)
                else:
                    missing = "课程记录缺失或存在通过状态未知"

            normalized = (
                None
                if value is None
                else min(
                    1.0,
                    max(
                        0.0,
                        (value - metric["minimum"])
                        / (metric["maximum"] - metric["minimum"]),
                    ),
                )
            )
            result.append(
                {
                    "feature": feature,
                    "value": value,
                    "normalized": normalized,
                    "weight": metric["weight"],
                    "evidence": evidence,
                    "missing": missing if value is None else None,
                }
            )
        # The digest covers only semantic data identity (which records and
        # versions produced which values). Presentation-only evidence fields
        # may evolve without marking every stored snapshot stale.
        stable = [
            {
                "feature": v["feature"],
                "value": v["value"],
                "normalized": v["normalized"],
                "weight": v["weight"],
                "records": [
                    {
                        "category": e["category"],
                        "record_id": e["record_id"],
                        "version": e["version"],
                    }
                    for e in v["evidence"]
                ],
                **(
                    {"citations": [e.get("citation") for e in v["evidence"]]}
                    if v["feature"] == "latest_citation_count"
                    else {}
                ),
            }
            for v in result
        ]
        digest = hashlib.sha256(
            json.dumps(stable, sort_keys=True, allow_nan=False).encode()
        ).hexdigest()
        return result, digest

    def load_snapshot(db: Any, actor: int, ident: int, export: bool = False, *, output_index: OutputIndex | None = None) -> dict[str, Any]:
        saved = db.execute(
            "SELECT * FROM evaluation_snapshots WHERE id=?", (ident,)
        ).fetchone()
        if saved is None:
            raise HTTPException(404, "评分快照不存在")
        rule = db.execute(
            "SELECT * FROM evaluation_rules WHERE id=?", (saved["rule_id"],)
        ).fetchone()
        config = json.loads(rule["config"])
        if export:
            for category in {"basic", "talent_evaluation"} | {
                SOURCE_CATEGORY[m["feature"]] for m in config["metrics"]
            }:
                if not allowed(db, actor, category, "export", config["college"], config["major"]):
                    deny(db, actor, str(ident), "评价或指标来源导出授权不足")
        current_inputs, digest = inputs(
            db, actor, saved["student_id"], config, output_index
        )
        result = json.loads(saved["result"])
        current_by_feature = {
            item["feature"]: item
            for item in current_inputs
            if isinstance(item, dict) and "feature" in item
        }
        if isinstance(result.get("inputs"), list):
            stale = digest != saved["data_digest"]
            for metric in result["inputs"]:
                if not isinstance(metric, dict) or not isinstance(metric.get("evidence"), list):
                    continue
                current_metric = current_by_feature.get(metric.get("feature"))
                current_evidence = (
                    current_metric.get("evidence", [])
                    if isinstance(current_metric, dict) and isinstance(current_metric.get("evidence"), list)
                    else []
                )
                allowed_by_key = {
                    (ev.get("category"), ev.get("record_id")): ev
                    for ev in current_evidence
                    if isinstance(ev, dict)
                    and ev.get("category") is not None
                    and ev.get("record_id") is not None
                }
                if stale or any(
                    not isinstance(ev, dict)
                    or (ev.get("category"), ev.get("record_id")) not in allowed_by_key
                    for ev in metric["evidence"]
                ):
                    metric["evidence"] = [
                        allowed_by_key[(ev.get("category"), ev.get("record_id"))]
                        for ev in metric["evidence"]
                        if isinstance(ev, dict)
                        and (ev.get("category"), ev.get("record_id")) in allowed_by_key
                    ]
        return {
            "id": ident,
            **result,
            "band": simulation_band(result["total"], [
                dimension["normalized"]
                for dimension in result.get("ahp", {}).get("dimensions", [])
                if dimension["normalized"] is not None
            ]),
            "family_id": rule["family_id"],
            "stale": digest != saved["data_digest"],
            "rule_currently_enabled": bool(rule["enabled"]),
        }

    @app.post("/api/evaluation-snapshots")
    def score(body: ScoreInput, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            if body.rule_id is None:
                student = db.execute("SELECT college,major FROM students WHERE id=? AND active=1", (body.student_id,)).fetchone()
                if student is None or not student_allowed(db, actor["id"], body.student_id):
                    deny(db, actor["id"], str(body.student_id), "学生当前范围不可访问")
                rule = db.execute(
                    """SELECT * FROM evaluation_rules WHERE enabled=1
                    AND json_extract(config,'$.college')=? AND json_extract(config,'$.major')=?
                    AND (COALESCE(json_extract(config,'$.builtin'),0)=0 OR json_type(config,'$.ahp')='object')
                    ORDER BY COALESCE(json_extract(config,'$.builtin'),0), id DESC LIMIT 1""",
                    (student["college"], student["major"]),
                ).fetchone()
                config = json.loads(rule["config"]) if rule else builtin_evaluation(student["college"], student["major"])
            else:
                rule = db.execute("SELECT * FROM evaluation_rules WHERE id=?", (body.rule_id,)).fetchone()
                if rule is None:
                    raise HTTPException(404, "规则不存在")
                config = json.loads(rule["config"])
            authorize(db, actor["id"], config, "analyze")
            if rule is not None and not rule["enabled"]:
                raise HTTPException(409, "规则尚未启用")
            values, digest = inputs(db, actor["id"], body.student_id, config)
            if rule is None:
                family = db.execute("SELECT COALESCE(MAX(family_id),0)+1 FROM evaluation_rules").fetchone()[0]
                cursor = db.execute(
                    """INSERT INTO evaluation_rules(family_id,version,config,enabled,confirmed_by,basis,created_by,created_at,enabled_at)
                    VALUES(?,1,?,1,'系统内置','仅供模拟研究',?,?,?)""",
                    (family, json.dumps(config), actor["id"], int(time.time()), int(time.time())),
                )
                rule = db.execute("SELECT * FROM evaluation_rules WHERE id=?", (cursor.lastrowid,)).fetchone()
            max_weight = max(v["weight"] for v in values)
            total = (
                None
                if any(v["missing"] for v in values)
                else sum(v["normalized"] * (v["weight"] / max_weight) for v in values)
                / sum(v["weight"] / max_weight for v in values)
                * 100
            )
            now = int(time.time())
            result = {
                "mode": config["mode"],
                "notice": "模拟演示，不构成正式人才识别",
                "student_id": body.student_id,
                "rule_id": rule["id"],
                "rule_name": config["name"],
                "family_id": rule["family_id"],
                "rule_version": rule["version"],
                "scope": {"college": config["college"], "major": config["major"]},
                "as_of": now,
                "inputs": values,
                "total": total,
                "data_digest": digest,
            }
            if ahp := config.get("ahp"):
                by_feature = {value["feature"]: value for value in values}
                dimensions = []
                for dimension in ahp["dimensions"]:
                    members = [by_feature[feature] for feature in dimension["features"]]
                    normalized = (
                        None if any(member["missing"] for member in members)
                        else sum(member["normalized"] for member in members) / len(members)
                    )
                    dimensions.append({**dimension, "normalized": normalized})
                result["ahp"] = {**ahp, "dimensions": dimensions}
            result["band"] = simulation_band(total, [
                dimension["normalized"] for dimension in result.get("ahp", {}).get("dimensions", [])
                if dimension["normalized"] is not None
            ])
            cursor = db.execute(
                "INSERT INTO evaluation_snapshots(student_id,rule_id,result,data_digest,created_by,created_at) VALUES(?,?,?,?,?,?)",
                (
                    body.student_id,
                    rule["id"],
                    json.dumps(result, allow_nan=False),
                    digest,
                    actor["id"],
                    now,
                ),
            )
            audit(
                db, actor["id"], "evaluation.score", str(cursor.lastrowid), details={"mode": "simulation"}
            )
            db.commit()
            return {"id": cursor.lastrowid, **result, "signals": simulation_signals(values), "stale": False}

    def dashboard_data(db: Any, actor: int) -> dict[str, Any]:
        items = []
        output_index = OutputIndex()
        for row in db.execute(
            "SELECT e.id,e.rule_id,st.research_id,st.college,st.major,st.entry_year "
            "FROM evaluation_snapshots e JOIN students st ON st.id=e.student_id "
            "WHERE st.active=1 AND e.id=(SELECT MAX(id) FROM evaluation_snapshots WHERE student_id=e.student_id)"
        ).fetchall():
            try:
                result = load_snapshot(db, actor, row["id"], output_index=output_index)
            except HTTPException as exc:
                if exc.status_code == 403:
                    continue
                raise
            if result["mode"] != "simulation":
                continue
            current_score = not result["stale"] and result["rule_currently_enabled"]
            items.append({
                **dict(row), "rule_version": result["rule_version"], "as_of": result["as_of"],
                "total": result["total"] if current_score else None,
                "current": current_score,
                "band": result["band"] if current_score else None,
            })
        audit(db, actor, "evaluation.dashboard", "simulation")
        db.commit()
        benchmarks = {}
        for rule_id in {row["rule_id"] for row in items}:
            scores = [row["total"] for row in items if row["rule_id"] == rule_id and row["total"] is not None]
            benchmarks[rule_id] = {"count": len(scores), "percentiles": simulation_percentiles(scores)}
        roster: dict[tuple[str, str], dict[int, int]] = {}
        for student in db.execute("SELECT id,college,major,entry_year FROM students WHERE active=1"):
            college, major = student["college"], student["major"]
            if student_allowed(db, actor, student["id"]) and allowed(db, actor, "basic", "view", college, major):
                counts = roster.setdefault((college, major), {})
                year = student["entry_year"]
                counts[year] = counts.get(year, 0) + 1
        trends: dict[int, list[dict[str, Any]]] = {}
        for rule_id in benchmarks:
            scored = [row for row in items if row["rule_id"] == rule_id]
            scope = (scored[0]["college"], scored[0]["major"])
            year_rows = []
            for year, enrolled in sorted(roster.get(scope, {}).items()):
                valid = [row for row in scored if row["entry_year"] == year and row["total"] is not None]
                potential = sum(row["band"] == "拔尖潜力（模拟分数段）" for row in valid)
                specialist = sum(row["band"] == "偏科特长型（模拟分数段）" for row in valid)
                year_rows.append({
                    "entry_year": year, "enrolled": enrolled, "scored": len(valid),
                    "potential": potential, "specialist": specialist,
                    "potential_share": round(potential * 100 / len(valid), 2) if valid else None,
                    "specialist_share": round(specialist * 100 / len(valid), 2) if valid else None,
                })
            trends[rule_id] = year_rows
        return {"items": items, **({"cohort_trends": trends} if trends else {}), **({"benchmarks": benchmarks} if benchmarks else {})}

    @app.get("/api/evaluation-snapshots/dashboard")
    def dashboard(request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            return dashboard_data(db, actor["id"])

    def rolling_data(db: Any, actor: int, rule_id: int, benchmark_year: int) -> dict[str, Any]:
        points = []
        for row in db.execute(
            """WITH ranked AS (
                SELECT e.id, CAST(strftime('%Y',e.created_at,'unixepoch','+8 hours') AS INTEGER) AS year,
                       ROW_NUMBER() OVER (PARTITION BY e.student_id ORDER BY e.created_at DESC,e.id DESC) AS position
                FROM evaluation_snapshots e JOIN students s ON s.id=e.student_id
                WHERE e.rule_id=? AND s.active=1 AND
                      date(e.created_at,'unixepoch','+8 hours')>=? AND date(e.created_at,'unixepoch','+8 hours')<?
            ) SELECT id,year FROM ranked WHERE position=1""",
            (rule_id, f"{benchmark_year - 5}-01-01", f"{benchmark_year}-01-01"),
        ):
            try:
                result = load_snapshot(db, actor, row["id"])
            except HTTPException as exc:
                if exc.status_code == 403:
                    continue
                raise
            if result["mode"] == "simulation" and not result["stale"] and result["rule_currently_enabled"] and result["total"] is not None:
                points.append((row["year"], result["total"]))
        audit(db, actor, "evaluation.rolling_benchmark", f"{rule_id}/{benchmark_year}")
        return rolling_summary(benchmark_year, points)

    @app.get("/api/evaluation-snapshots/rolling-benchmark")
    def rolling_benchmark(
        request: Request, rule_id: int, benchmark_year: int = Query(ge=1905, le=2100),
        synthetic_history: bool = False,
    ) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            if synthetic_history:
                audit(db, actor["id"], "evaluation.rolling_benchmark", "synthetic-history-v1")
                return synthetic_rolling_benchmark(benchmark_year)
            return rolling_data(db, actor["id"], rule_id, benchmark_year)

    def screening(db: Any, actor: int, student_id: int) -> list[dict[str, str]]:
        student = db.execute(
            "SELECT id,college,major,entry_year,payload FROM students WHERE id=?", (student_id,)
        ).fetchone()
        payload = json.loads(student["payload"])
        state = payload.get("学籍状态")
        mobility = payload.get("学籍异动类型")
        enrollment = "未通过" if state in {"退学", "休学"} else "通过" if state == "正常" and not mobility else "待核查"
        credits = {"name": "学分进度", "status": "待核查", "reason": "缺少课程查看或分析权限"}
        if all(allowed(db, actor, "courses", op, student["college"], student["major"])
               for op in ("view", "analyze")):
            scope = Scope(college=student["college"], major=student["major"], student_id=student_id)
            try:
                rows, _, rules, _, requirements = sources(db, scope, actor)
            except HTTPException as exc:
                if exc.status_code != 403:
                    raise
            else:
                evidence = [
                    {**row, "status": outcome(row["payload"], rules)[0]}
                    for row in rows
                ]
                progress = credit_progress(evidence, requirements, scope)
                if progress["students"]:
                    percentage = progress["students"][0]["progress_percent"]
                    credits.update(status="通过" if percentage >= 100 else "未通过",
                                   reason=f"已完成培养要求总学分的 {percentage:.2f}%")
                else:
                    credits["reason"] = "缺少可比较条件：" + "、".join(progress["missing_conditions"])
        return [
            credits,
            {"name": "学籍状态", "status": enrollment,
             "reason": f"登记状态：{state or '缺失'}" + (f"；异动：{mobility}" if mobility else "")},
            course_rank_screening(db, actor, student, str(payload.get("研究方向") or "").strip()),
        ]

    @app.get("/api/evaluation-snapshots/{ident}")
    def snapshot(ident: int, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            result = load_snapshot(db, actor["id"], ident)
            result["signals"] = simulation_signals(result["inputs"])
            result["screening"] = screening(db, actor["id"], result["student_id"])
            audit(db, actor["id"], "evaluation.read", str(ident))
            db.commit()
            return result

    @app.get("/api/evaluation-snapshots/{ident}/cluster-demo")
    def cluster_demo(ident: int, request: Request, model_version: str = "synthetic-kmeans-v1") -> dict[str, Any]:
        from aqp.simulation_model_artifacts import load_or_train
        from aqp.student_clustering_demo import (
            STUDENT_MODEL_VERSIONS,
            cluster_artifact,
            cluster_student_demo,
        )

        with connection(path) as db:
            actor, _ = current(db, request)
            result = load_snapshot(db, actor["id"], ident)
            if model_version not in STUDENT_MODEL_VERSIONS:
                raise HTTPException(422, "未知的学生分群模型版本")
            artifact, trained_at = load_or_train(db, model_version, cluster_artifact)
            audit(db, actor["id"], "evaluation.cluster_demo", f"{ident}/{model_version}")
            return {**cluster_student_demo(result, model_version, artifact), "trained_at": trained_at}

    @app.get("/api/evaluation-snapshots/{ident}/six-signal-trial")
    def signal_trial(ident: int, request: Request) -> dict[str, Any]:
        from aqp.cultivation_models import student_signals
        from aqp.milestones import scope as milestone_scope

        with connection(path) as db:
            actor, _ = current(db, request)
            result = load_snapshot(db, actor["id"], ident)
            if result["stale"] or not result["rule_currently_enabled"]:
                raise HTTPException(409, "评分来源已变化或规则已停用，请重新生成快照")
            current_signals = student_signals(db, actor["id"], result["student_id"])
            audit(db, actor["id"], "evaluation.six_signal_trial", str(ident))
            trial = six_signal_trial(result["inputs"], current_signals)
            topic_evidence = []
            for trend in current_signals.get("milestone_trends", []):
                if trend["label"] != "选题":
                    continue
                for observation in trend["observations"]:
                    for record_id in observation["record_ids"]:
                        revisions = []
                        for row in db.execute(
                            """SELECT version,before_payload,after_payload FROM record_revisions
                               WHERE category='topic' AND record_id=? AND operation='correct' ORDER BY version""",
                            (record_id,),
                        ):
                            before, after = json.loads(row["before_payload"]), json.loads(row["after_payload"])
                            if not all(milestone_scope(db, actor["id"], op, payload, "topic")
                                       for op in ("view", "analyze") for payload in (before, after)):
                                continue
                            if before.get("选题标题") != after.get("选题标题"):
                                revisions.append(row["version"])
                        topic_evidence.append({"record_id": record_id, "title_revisions": revisions})
            checks = screening(db, actor["id"], result["student_id"])
            evidence_updates = []
            categories = {
                "research_paper_count": ("research_outputs", "发表日期"),
                "patent_count": ("patents_outputs", "申请日期"),
                "award_count": ("awards_outputs", "获奖日期"),
                "conference_count": ("conferences_outputs", "会议日期"),
            }
            marks = {
                entry["label"]: entry["observations"][-1]["date"]
                for entry in current_signals.get("milestone_trends", []) if entry["observations"]
            }
            seen = set()
            for metric in result["inputs"]:
                if metric["feature"] not in categories:
                    continue
                table, date_key = categories[metric["feature"]]
                for item in metric["evidence"]:
                    key = (table, item["record_id"])
                    if key in seen:
                        continue
                    seen.add(key)
                    record = db.execute(f"SELECT payload FROM {table} WHERE id=?", (item["record_id"],)).fetchone()
                    if not record:
                        continue
                    details = json.loads(record["payload"]).get("details", {})
                    when = details.get(date_key)
                    facts = []
                    if when and marks.get("选题") and marks.get("中期") and marks["选题"] < when <= marks["中期"]:
                        facts.append("选题至中期新增成果")
                    if table == "conferences_outputs" and details.get("会议范围") == "国际" and details.get("报告类型") == "口头报告":
                        facts.append("国际会议口头报告")
                    if table == "awards_outputs" and details.get("资源类型") in ("奖学金", "人才项目"):
                        facts.append(details["资源类型"])
                    if table == "research_outputs":
                        dates = db.execute(
                            """SELECT snapshot_date,count,version FROM research_citations c
                               WHERE output_id=? AND version=(SELECT MAX(v.version) FROM research_citations v
                               WHERE v.output_id=c.output_id AND v.snapshot_date=c.snapshot_date)
                               ORDER BY snapshot_date""", (item["record_id"],),
                        ).fetchall()
                        if len(dates) >= 2:
                            first, last = dates[0], dates[-1]
                            facts.append(f"引用变化 {last['count'] - first['count']:+d}（{first['snapshot_date']} 至 {last['snapshot_date']}）")
                    if facts:
                        evidence_updates.append({"title": item["title"], "facts": facts})
            return {**trial, "screening": checks, "decision": screened_trial_decision(checks, trial),
                    "topic_evidence": topic_evidence, "additional_evidence": evidence_updates}

    @app.get("/api/evaluation-snapshots")
    def snapshot_listing(request: Request) -> dict[str, Any]:
        output_index = OutputIndex()
        with connection(path) as db:
            actor, _ = current(db, request)
            items = []
            # Re-check the student and rule scope now: history never bypasses
            # deactivation or grant changes since the snapshot was saved.
            for row in db.execute(
                "SELECT s.id, s.student_id, st.research_id, s.result, r.family_id "
                "FROM evaluation_snapshots s "
                "JOIN students st ON st.id=s.student_id AND st.active=1 "
                "JOIN evaluation_rules r ON r.id=s.rule_id "
                "ORDER BY s.id DESC"
            ).fetchall():
                result = json.loads(row["result"])
                scope = result.get("scope") or {}
                if not student_allowed(db, actor["id"], row["student_id"]):
                    continue
                if not allowed(
                    db,
                    actor["id"],
                    "talent_evaluation",
                    "view",
                    scope.get("college", ""),
                    scope.get("major", ""),
                ):
                    continue
                try:
                    load_snapshot(db, actor["id"], row["id"], output_index=output_index)
                except HTTPException as exc:
                    if exc.status_code == 403:
                        continue
                    raise
                items.append(
                    {
                        "id": row["id"],
                        "student_id": row["student_id"],
                        "research_id": row["research_id"],
                        "rule_id": result["rule_id"],
                        "family_id": row["family_id"],
                        "rule_version": result["rule_version"],
                        "mode": result["mode"],
                        "total": result["total"],
                        "as_of": result["as_of"],
                    }
                )
            audit(db, actor["id"], "evaluation.list", "snapshots")
            db.commit()
            return {"items": items}

    @app.get("/api/evaluation-snapshots/{ident}/export")
    def snapshot_export(ident: int, request: Request) -> Response:
        with connection(path) as db:
            actor, _ = current(db, request)
            report = load_snapshot(db, actor["id"], ident, export=True)
            audit(db, actor["id"], "evaluation.export", str(ident))
            db.commit()
            return excel_report(report, f"evaluation-snapshot-{ident}")

    @app.post("/api/evaluation-rules")
    def draft(body: Draft, request: Request) -> dict[str, Any]:
        config = body.model_dump(exclude={"previous_id", "expected_version"})
        if len({m.feature for m in body.metrics}) != len(body.metrics) or any(
            m.maximum <= m.minimum for m in body.metrics
        ):
            raise HTTPException(422, "指标须唯一且归一化上限须大于下限")
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            authorize(db, actor["id"], config, "maintain")
            family = db.execute(
                "SELECT COALESCE(MAX(family_id),0)+1 FROM evaluation_rules"
            ).fetchone()[0]
            version = 1
            if body.previous_id is not None:
                previous = db.execute(
                    "SELECT * FROM evaluation_rules WHERE id=?", (body.previous_id,)
                ).fetchone()
                if previous is None:
                    raise HTTPException(404, "规则不存在")
                previous_config = json.loads(previous["config"])
                authorize(db, actor["id"], previous_config, "maintain")
                if (
                    previous_config["college"],
                    previous_config["major"],
                ) != (config["college"], config["major"]):
                    # Activating a family version disables the whole family;
                    # a scope change would silently retire another scope's
                    # enabled rule.
                    raise HTTPException(409, "修订不得改变规则范围")
                family = previous["family_id"]
                latest = db.execute(
                    "SELECT MAX(version) FROM evaluation_rules WHERE family_id=?",
                    (family,),
                ).fetchone()[0]
                if latest != body.expected_version or previous["version"] != latest:
                    raise HTTPException(409, "规则版本冲突")
                version = latest + 1
            elif body.expected_version != 0:
                raise HTTPException(409, "新规则版本须为0")
            cursor = db.execute(
                "INSERT INTO evaluation_rules(family_id,version,config,created_by,created_at) VALUES(?,?,?,?,?)",
                (family, version, json.dumps(config), actor["id"], int(time.time())),
            )
            audit(
                db, actor["id"], "evaluation.draft", str(cursor.lastrowid), "simulation"
            )
            db.commit()
            return {
                "id": cursor.lastrowid,
                "version": version,
                "enabled": False,
                "config": config,
            }

    @app.post("/api/evaluation-rules/{ident}/activate")
    def activate(ident: int, body: Activation, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            row = db.execute(
                "SELECT * FROM evaluation_rules WHERE id=?", (ident,)
            ).fetchone()
            if row is None:
                raise HTTPException(404, "规则不存在")
            authorize(db, actor["id"], json.loads(row["config"]), "activate_evaluation")
            latest = db.execute(
                "SELECT MAX(version) FROM evaluation_rules WHERE family_id=?",
                (row["family_id"],),
            ).fetchone()[0]
            if (
                row["enabled_at"] is not None
                or row["version"] != latest
                or latest != body.expected_version
            ):
                raise HTTPException(409, "规则版本冲突或已确认")
            db.execute(
                "UPDATE evaluation_rules SET enabled=0 WHERE family_id=?",
                (row["family_id"],),
            )
            db.execute(
                "UPDATE evaluation_rules SET enabled=1,confirmed_by=?,basis=?,enabled_by=?,enabled_at=? WHERE id=?",
                (body.confirmed_by, body.basis, actor["id"], int(time.time()), ident),
            )
            audit(
                db,
                actor["id"],
                "evaluation.activate",
                str(ident),
                details=body.model_dump(),
            )
            db.commit()
            return {
                "id": ident,
                "version": latest,
                "mode": "simulation",
                "enabled": True,
                "notice": "模拟演示，不构成正式人才识别",
            }

    return load_snapshot, dashboard_data, rolling_data


class ScoreInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    student_id: int = Field(ge=1)
    rule_id: int | None = Field(default=None, ge=1)


def _student_mentor_group(db: sqlite3.Connection, actor: int, student_id: int, cycle: str) -> dict[str, Any] | None:
    rows = db.execute(
        """SELECT r.student_id, r.mentor_id, r.group_id, r.start_date, r.end_date,
                  g.name AS group_name, g.group_number, g.college AS group_college, g.major AS group_major,
                  m.name AS mentor_name,
                  p.title AS mentor_title, p.direction AS mentor_direction
           FROM mentor_group_relations r
           LEFT JOIN research_groups g ON g.id = r.group_id
           LEFT JOIN mentor_directory m ON m.id = r.mentor_id
           LEFT JOIN mentor_profiles p ON p.mentor_id = r.mentor_id
           WHERE r.student_id = ?
           ORDER BY (r.end_date IS NOT NULL), r.start_date DESC, r.id DESC""",
        (student_id,),
    ).fetchall()
    rows = [row for row in rows if all(relation_allowed(db, actor, op, row) for op in ("view", "identity", "analyze"))]
    if not rows:
        return None
    first = rows[0]
    score_row = (
        db.execute(
            "SELECT score, basis FROM stage_simulation_group_scores WHERE cycle = ? AND group_id = ?",
            (cycle, first["group_id"]),
        ).fetchone()
        if first["group_id"] is not None
        else None
    )
    mentors = []
    seen: set[str] = set()
    for row in rows:
        name = row["mentor_name"]
        if not name or name in seen:
            continue
        seen.add(name)
        mentors.append(
            {
                "name": name,
                "title": row["mentor_title"],
                "direction": row["mentor_direction"],
                "start_date": row["start_date"],
                "end_date": row["end_date"],
            }
        )
    return {
        "group_name": first["group_name"],
        "group_number": first["group_number"],
        "college": first["group_college"],
        "major": first["group_major"],
        "score": float(score_row["score"]) if score_row and score_row["score"] is not None else None,
        "basis": score_row["basis"] if score_row else None,
        "mentors": mentors,
    }


def _build_evidence_index(facts: dict[str, Any]) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for m in facts.get("milestone_comments", []) or []:
        ref = m.get("ref")
        if ref:
            index[str(ref)] = {
                "ref": str(ref),
                "kind": "培养节点评语",
                "title": f"{m.get('stage') or '培养节点'}（{m.get('batch') or '—'}）",
                "score": m.get("score"),
                "detail": m.get("comment") or "暂无评语明细",
            }
    research = facts.get("research") or {}
    for r in research.get("evidence", []) or []:
        ref = r.get("ref")
        if ref:
            matches = r.get("matches") or []
            match_str = f"命中期刊目录：{', '.join(matches)}" if matches else "未命中期刊目录"
            index[str(ref)] = {
                "ref": str(ref),
                "kind": "科研成果",
                "title": f"{r.get('kind') or '成果'} · {r.get('role') or '参与'}（{r.get('status') or '已核定'}）",
                "score": r.get("personal"),
                "detail": f"基础分 {r.get('base')} → 个人折算 {r.get('personal')} · {match_str} · {r.get('basis') or ''}".strip(" ·"),
            }
    thesis = facts.get("thesis_review") or {}
    for t in thesis.get("items", []) or []:
        ref = t.get("ref")
        if ref:
            index[str(ref)] = {
                "ref": str(ref),
                "kind": "学位论文评阅",
                "title": str(t.get("dimension") or t.get("name") or "评阅分项"),
                "score": t.get("score"),
                "detail": str(t.get("comment") or t.get("basis") or "详见学位论文评阅明细"),
            }
    return index
