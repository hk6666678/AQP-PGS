"""学生成长视图：仅本人可见的培养事实与改进建议。

不含内部分档标签、综合总分排名与专家复核内部理由，也不含导师组实力分；
盲审意见只保留评语与分项，不保留任何评阅人身份字段。
"""

import json
import re
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from aqp.analysis import outcome, reminder
from aqp.authorization import mentor_student_allowed
from aqp.research_outputs import participant_identity_matches
from aqp.store import audit, connection

OUTPUT_CATEGORY_TABLE = [
    ("research_papers", "research"),
    ("patents", "patents"),
    ("awards", "awards"),
    ("conferences", "conferences"),
]
YEAR_KEY = {
    "patents": "申请日期",
    "awards": "获奖年份",
    "conferences": "会议日期",
    "research_papers": "发表年份",
}
SAFE_PROFILE_FIELDS = ("学籍状态", "学制", "学位类型", "入学日期", "研究方向")
def _year_of(payload: dict[str, Any], category: str) -> str | None:
    raw = payload.get("details", {}).get(YEAR_KEY[category]) or payload.get(
        YEAR_KEY[category], ""
    )
    text = str(raw)
    return text[:4] if re.fullmatch(r"\d{4}(?:-\d{2}-\d{2})?", text) else None


def feedback_for(db: sqlite3.Connection, student_id: int) -> list[dict[str, Any]]:
    return [dict(row) for row in db.execute(
        "SELECT id,message,reply FROM student_feedback WHERE student_id=? ORDER BY id DESC", (student_id,)
    )]


def build_portal(db: sqlite3.Connection, student: sqlite3.Row) -> dict[str, Any]:
    payload = json.loads(student["payload"])
    profile = {
        "name": student["name"],
        "student_number": student["student_number"],
        "research_id": student["research_id"],
        "college": student["college"],
        "major": student["major"],
        "level": student["level"],
        "entry_year": student["entry_year"],
        **{key: payload.get(key) for key in SAFE_PROFILE_FIELDS if payload.get(key)},
    }
    mentors = [
        {
            "mentor_name": row["mentor_name"],
            "mentor_number": row["mentor_number"],
            "group_name": row["group_name"],
            "start_date": row["start_date"],
        }
        for row in db.execute(
            "SELECT m.name AS mentor_name, m.mentor_number AS mentor_number, "
            "g.name AS group_name, r.start_date AS start_date "
            "FROM mentor_group_relations r "
            "JOIN mentor_directory m ON m.id=r.mentor_id "
            "JOIN research_groups g ON g.id=r.group_id "
            "WHERE r.student_id=? AND r.start_date<=date('now','localtime') AND (r.end_date IS NULL OR r.end_date>=date('now','localtime')) "
            "ORDER BY r.start_date DESC",
            (student["id"],),
        )
    ]

    rules = [
        dict(r)
        for r in db.execute(
            "SELECT * FROM pass_rules WHERE college=? AND major=? AND category='courses' ORDER BY id",
            (student["college"], student["major"]),
        )
    ]
    course_items: list[dict[str, Any]] = []
    statuses: list[str] = []
    for row in db.execute(
        "SELECT * FROM course_records WHERE student_id=? AND active=1 AND state='linked' ORDER BY id",
        (student["id"],),
    ):
        course_payload = json.loads(row["payload"])
        status, _ = outcome(course_payload, rules)
        statuses.append(status)
        course_items.append(
            {
                "course_code": row["course_code"],
                "course_name": course_payload.get("课程名称") or row["course_code"],
                "term": row["term"],
                "attempt": row["attempt"],
                "status": status,
            }
        )
    unknown = statuses.count("未知")
    courses = {
        "count": len(statuses),
        "passed": statuses.count("通过"),
        "failed": statuses.count("不通过"),
        "unknown": unknown,
        "pass_ratio": None if unknown or not statuses else statuses.count("通过") / len(statuses),
        "items": course_items,
    }

    milestones: dict[str, list[dict[str, Any]]] = {"topic": [], "midterm": []}
    milestone_alerts: list[str] = []
    for row in db.execute(
        "SELECT * FROM milestone_records WHERE student_id=? AND active=1 ORDER BY assessment_batch",
        (student["id"],),
    ):
        category = row["category"]
        if category not in milestones:
            continue
        milestone_payload = json.loads(row["payload"])
        timing = reminder({"id": row["id"], "payload": milestone_payload, "dependency_token": ""})
        label = "选题" if category == "topic" else "中期"
        item = {
            "batch": row["assessment_batch"],
            "planned": milestone_payload.get("计划日期"),
            "actual": milestone_payload.get("实际日期"),
            "result": milestone_payload.get("业务通过结果", "未知"),
            "overdue": timing["overdue"],
            "timing_note": timing["timing_note"],
        }
        milestones[category].append(item)
        if timing["overdue"] and not item["actual"] and milestone_payload.get("完成状态") != "已完成":
            milestone_alerts.append(f"{label}节点{timing['timing_note']}请尽快与导师沟通推进。")

    outputs: dict[str, list[dict[str, Any]]] = {}
    for category, table in OUTPUT_CATEGORY_TABLE:
        items = []
        for output in db.execute(
            f"SELECT o.* FROM {table}_outputs o "
            "WHERE o.active=1 AND o.id IN ("
            "  SELECT DISTINCT output_id FROM research_output_participants "
            "  WHERE table_name=? AND student_number=? AND active=1"
            ") ORDER BY o.id",
            (table, student["student_number"]),
        ):
            output_payload = json.loads(output["payload"])
            matches = [
                p
                for p in output_payload.get("participants", [])
                if p.get("student_number") == student["student_number"] and participant_identity_matches(student, p)
            ]
            if not matches:
                continue
            items.append(
                {
                    "title": output_payload.get("title"),
                    "year": _year_of(output_payload, category),
                    "role": matches[0].get("role"),
                    "status": matches[0].get("status"),
                }
            )
        outputs[category] = items

    papers = []
    for paper in db.execute(
        "SELECT * FROM paper_versions WHERE student_id=? ORDER BY version", (student["id"],)
    ):
        if set(json.loads(paper["covered_student_ids"] or "[]")) - {student["id"]}:
            continue
        assessments = {"blind_reviews": [], "defenses": []}
        for review in db.execute(
            "SELECT category, batch, scores, comment, template_version FROM external_assessments "
            "WHERE paper_version_id=? ORDER BY id",
            (paper["id"],),
        ):
            try:
                scores: Any = json.loads(review["scores"])
            except (TypeError, ValueError):
                scores = review["scores"]
            template = db.execute("SELECT items FROM external_assessment_templates WHERE version=?", (review["template_version"],)).fetchone()
            score_keys = json.loads(template["items"]) if template else {}
            category = "blind_reviews" if review["category"] == "blind" else review["category"]
            if category not in assessments:
                continue
            assessments[category].append(
                {
                    "category": review["category"],
                    "batch": review["batch"],
                    "scores": {k: v for k, v in scores.items() if k in score_keys and type(v) in (int, float)} if isinstance(scores, dict) else {},
                    "comment": review["comment"],
                }
            )
        thesis_review = None
        latest = db.execute(
            "SELECT status, overall_score, summary, result FROM paper_thesis_reviews "
            "WHERE version_id=? AND id IN (SELECT json_extract(snapshot,'$.thesis_review_id') "
            "FROM stage_evaluation_publications WHERE student_id=? AND is_current=1 AND mode='formal') "
            "ORDER BY id DESC LIMIT 1",
            (paper["id"], student["id"]),
        ).fetchone()
        if latest is not None and latest["status"] in {"completed", "succeeded"}:
            try:
                raw = json.loads(latest["result"])
                items = raw.get("items", raw.get("criteria", []))
                review_result = {"items": [
                    {k: v for k, v in item.items() if k in {"name", "score", "comment", "suggestion"} and type(v) in (str, int, float)}
                    for item in items if isinstance(item, dict)
                ]}
            except (TypeError, ValueError):
                review_result = None
            thesis_review = {
                "status": latest["status"],
                "overall_score": latest["overall_score"],
                "summary": latest["summary"],
                "result": review_result,
            }
        papers.append(
            {
                "version": paper["version"],
                "title": paper["title"],
                "status": paper["status"],
                **assessments,
                "thesis_review": thesis_review,
            }
        )

    suggestions: list[str] = list(milestone_alerts)
    if courses["failed"]:
        suggestions.append(f"有 {courses['failed']} 门课程未通过，建议制定重修计划。")
    if courses["unknown"]:
        suggestions.append(f"有 {courses['unknown']} 门课程成绩待补，请及时与学院教务核对。")
    if not any(outputs.values()):
        suggestions.append("尚无已登记科研成果，建议结合课题进展及时登记论文与成果。")
    if not papers:
        suggestions.append("学位论文尚未上传，请按培养进度准备并提交论文材料。")
    elif any(r["category"] in {"blind", "blind_reviews"} for p in papers for r in p["blind_reviews"]):
        suggestions.append("盲审修改建议已随论文版本汇总，请对照意见逐条修改完善。")
    if not suggestions:
        suggestions.append("当前培养记录完整，请继续保持并与导师定期沟通。")

    return {
        "feedback": feedback_for(db, student["id"]),
        "student": profile,
        "mentor_group": mentors,
        "courses": courses,
        "milestones": milestones,
        "milestone_alerts": milestone_alerts,
        "research_outputs": outputs,
        "thesis": {"papers": papers},
        "suggestions": suggestions,
        "notice": "本页面仅展示本人培养事实与改进建议，内部分档、排名与复核信息不在展示范围。",
    }


class FeedbackMessage(BaseModel):
    message: str = Field(min_length=1, max_length=2000, pattern=r"\S")


class FeedbackReply(BaseModel):
    reply: str = Field(min_length=1, max_length=2000, pattern=r"\S")


def register_student_portal(
    app: FastAPI,
    path: Path,
    current: Callable[[sqlite3.Connection, Request], tuple[sqlite3.Row, str]],
) -> None:
    def own_student(db: sqlite3.Connection, request: Request) -> sqlite3.Row:
        user, _ = current(db, request)
        if "student" not in json.loads(user["roles"]) or user["student_id"] is None:
            raise HTTPException(403, "仅学生账号可查看本人成长视图")
        student = db.execute("SELECT * FROM students WHERE id=? AND active=1", (user["student_id"],)).fetchone()
        if student is None:
            raise HTTPException(404, "学籍档案不存在或已停用")
        return student

    @app.get("/api/student/me/portal")
    def my_portal(request: Request):
        with connection(path) as db:
            return build_portal(db, own_student(db, request))

    @app.get("/api/student/me/feedback")
    def my_feedback(request: Request):
        with connection(path) as db:
            return feedback_for(db, own_student(db, request)["id"])

    @app.post("/api/student/me/feedback")
    def submit_feedback(body: FeedbackMessage, request: Request):
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            user, _ = current(db, request)
            student = own_student(db, request)
            cursor = db.execute("INSERT INTO student_feedback(student_id,message) VALUES (?,?)", (student["id"], body.message.strip()))
            audit(db, user["id"], "student_feedback.submit", str(student["id"]))
            return {"id": cursor.lastrowid}

    def handler(db: sqlite3.Connection, request: Request) -> tuple[sqlite3.Row, bool]:
        user, _ = current(db, request)
        roles = json.loads(user["roles"])
        if "platform_admin" not in roles and "mentor" not in roles:
            raise HTTPException(403, "仅导师或管理员可处理反馈")
        return user, "platform_admin" in roles

    @app.get("/api/feedback")
    def list_feedback(request: Request):
        with connection(path) as db:
            actor, admin = handler(db, request)
            return [dict(r) for r in db.execute(
                "SELECT f.id,f.student_id,s.name,f.message,f.reply FROM student_feedback f JOIN students s ON s.id=f.student_id ORDER BY f.id DESC"
            ) if admin or mentor_student_allowed(db, actor, r["student_id"])]

    @app.patch("/api/feedback/{feedback_id}")
    def handle_feedback(feedback_id: int, body: FeedbackReply, request: Request):
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, admin = handler(db, request)
            row = db.execute("SELECT student_id FROM student_feedback WHERE id=?", (feedback_id,)).fetchone()
            if not row or not (admin or mentor_student_allowed(db, actor, row["student_id"])):
                raise HTTPException(404, "反馈不存在")
            db.execute("UPDATE student_feedback SET reply=?,handled_by=? WHERE id=?", (body.reply.strip(), actor["id"], feedback_id))
            audit(db, actor["id"], "student_feedback.handle", str(feedback_id))
            return {"id": feedback_id}
