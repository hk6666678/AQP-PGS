"""Read-only adapters for the current evaluation workbenches."""

import json
import sqlite3
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from fastapi import HTTPException

from aqp.accounts import ROLES
from aqp.authorization import (
    allowed,
    has_category_grant,
    stage_read_allowed,
    student_allowed,
)
from aqp.eval_params import params_snapshot
from aqp.import_wizard import completeness_report
from aqp.institute_profile import institute_portrait
from aqp.journal_knowledge import citation_papers, journal_catalogue
from aqp.knowledge_base import retrieve_rag_context
from aqp.portrait_aggregator import (
    StagePortraitMissing,
    aggregate_group_profiles,
    aggregate_student_multi_source,
    load_effective_stage_portrait,
)
from aqp.student_process_insights import build_student_process_insight
from aqp.thesis_review import _paper_access_allowed, stored_paper_review
from aqp.triclass_model import GOVERNANCE_NOTICE, load_active_model, predict_cohort

if TYPE_CHECKING:
    from aqp.agent import AgentPlan

TOOL_LABELS = {
    "student_portrait_evaluation": "学生画像评价",
    "institute_evaluation_overview": "研究院总体画像",
    "group_profile_evaluation": "课题组画像评价",
    "triclass_model_summary": "三分类模型与三方比对",
    "student_process_attribution": "培养过程与归因",
    "thesis_blind_review_summary": "学位论文盲审",
    "knowledge_base_search": "评价知识库",
    "journal_citation_lookup": "期刊知识库与论文引用",
    "platform_params_and_quality": "评价参数与导入完整性",
}

SIMULATION_NOTICE = "模拟口径，不构成正式评审或学位决定。导师组实力表示培养平台条件。"


def result(data, links=(), actions=()):
    return {**data, "ui_actions": list(actions)}, [
        {"label": label, "url": url} for label, url in links
    ]


def page(page_id, label):
    return {"kind": "open_page", "page": page_id, "label": label}


def portrait_action(student_id):
    return {"kind": "open_portrait", "student_id": student_id, "label": "打开学生画像评价"}


def student_for_plan(db, actor, plan, student_number):
    if lookup := plan.student_lookup.strip():
        matches = [
            row for row in db.execute(
                "SELECT * FROM students WHERE active=1 AND (name=? OR student_number=?) ORDER BY id",
                (lookup, lookup),
            )
            if (not student_number or row["student_number"] == student_number)
            and (not plan.college or row["college"] == plan.college)
            and (not plan.major or row["major"] == plan.major)
            and student_allowed(db, actor, row["id"])
            and all(allowed(db, actor, "basic", op, row["college"], row["major"]) for op in ("view", "identity"))
        ]
        if len(matches) > 1:
            return None, True
        if not matches:
            raise HTTPException(404, "当前授权范围内未找到学生")
        return matches[0], False
    if plan.student_id or plan.research_id:
        row = db.execute(
            "SELECT * FROM students WHERE active=1 AND (id=? OR research_id=?) ORDER BY id LIMIT 1",
            (plan.student_id, plan.research_id),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "学生档案不存在")
        if not student_allowed(db, actor, row["id"]) or not allowed(
            db, actor, "basic", "view", row["college"], row["major"],
        ):
            raise PermissionError
        return row, False
    return None, False


def thesis_summary(db, actor, student, version_id):
    paper = None
    if version_id:
        paper = db.execute("SELECT * FROM paper_versions WHERE id=?", (version_id,)).fetchone()
        if paper is None:
            raise HTTPException(404, "未找到学位论文版本")
        if student is not None and paper["student_id"] != student["id"]:
            raise HTTPException(404, "未找到学生对应的学位论文版本")
        student = db.execute("SELECT * FROM students WHERE id=?", (paper["student_id"],)).fetchone()
    if student is None or not stage_read_allowed(db, actor, student) or not _paper_access_allowed(db, actor, student, paper):
        raise PermissionError
    if not all(allowed(db, actor, "blind_reviews", op, student["college"], student["major"]) for op in ("view", "analyze")):
        raise PermissionError
    sid = student["id"]
    portrait = load_effective_stage_portrait(db, actor, sid)
    if paper is not None and (not portrait or (portrait["thesis_paper"] or {}).get("version_id") != version_id):
        return result(stored_paper_review(db, paper), [
            ("指定学位论文版本评阅", f"/api/papers/{version_id}/thesis-review"),
        ], [page("thesis_quality", "打开论文质量评价")])
    if not portrait:
        raise StagePortraitMissing
    if portrait["thesis_restricted"]:
        raise PermissionError
    data = {key: portrait.get(key) for key in (
        "stage", "cycle", "thesis_status", "thesis_source", "thesis_version", "thesis_summary",
        "thesis_score", "thesis_items", "thesis_paper", "thesis_verdict", "thesis_official_blind_count",
    )}
    return result(data, [("学位论文阶段评价", f"/api/students/{sid}/stage-evaluation")],
                  [page("thesis_quality", "打开论文质量评价")])


def execute_module_tool(
    db: sqlite3.Connection, actor: int, plan: "AgentPlan", student_number: str = "",
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    try:
        return read_module(db, actor, plan, student_number)
    except PermissionError as error:
        raise HTTPException(403, "当前账号无权查看此模块或指定对象") from error
    except StagePortraitMissing as error:
        raise HTTPException(404, "当前阶段暂无可用评价资料") from error


def read_module(db, actor, plan, student_number):
    tool = plan.tool
    user = db.execute("SELECT roles FROM users WHERE id=?", (actor,)).fetchone()
    roles = json.loads(user["roles"])
    admin = "platform_admin" in roles
    student, ambiguous = student_for_plan(db, actor, plan, student_number) if tool in {
        "student_portrait_evaluation", "student_process_attribution", "thesis_blind_review_summary",
        "triclass_model_summary", "journal_citation_lookup",
    } else (None, False)
    if ambiguous:
        return result({"notice": "匹配到多名同名学生，请补充学号并按回车。", "needs_student_number": True})
    sid = student["id"] if student is not None else None
    if tool == "student_portrait_evaluation":
        data = aggregate_student_multi_source(db, actor, sid)
        return result(data, [
            ("学生多源画像", f"/api/evaluation/students/{sid}/multi-source"),
            ("学生阶段评价", f"/api/students/{sid}/stage-evaluation"),
        ], [portrait_action(sid)])
    if tool == "institute_evaluation_overview":
        data = institute_portrait(db, actor, plan.scope)
        return result(data, [("研究院总体画像", f"/api/evaluation/institute-profile?scope={plan.scope}")],
                      [page("evaluation", "打开研究院总体画像")])
    if tool == "group_profile_evaluation":
        data = aggregate_group_profiles(db, actor, group_id=plan.group_id, scope=plan.scope)
        if plan.group_id is not None and not data["items"]:
            raise HTTPException(404, "当前授权范围内未找到该课题组画像")
        if any(group["blind_ability"]["blind_restricted"] for group in data["items"]):
            data = {
                **data,
                "summary": {**data["summary"], "highest_ability_group": None},
                "items": [
                    {**group, "blind_ability": {"blind_restricted": True}}
                    if group["blind_ability"]["blind_restricted"] else group
                    for group in data["items"]
                ],
            }
        query = urlencode({"scope": plan.scope, **({"group_id": plan.group_id} if plan.group_id else {})})
        return result(data, [("课题组画像评价", f"/api/evaluation/group-profile?{query}")],
                      [{"kind": "open_group_profile", "group_id": plan.group_id, "label": "打开课题组画像评价"}])
    if tool == "triclass_model_summary":
        if not has_category_grant(db, actor, "talent_evaluation", "analyze"):
            raise PermissionError
        if student is not None and not stage_read_allowed(db, actor, student):
            raise PermissionError
        model = load_active_model(db, actor)
        data = predict_cohort(db, actor, model, major=plan.major or None, group_id=plan.group_id,
                              student_id=sid, only_disagreement=plan.only_disagreement)
        for row in data["predictions"]:
            if rag := row.get("llm_result"):
                row["llm_result"] = {key: rag[key] for key in ("llm_label", "confidence")}
        if not (sid or plan.only_disagreement):
            data.pop("predictions")
        return result({**data, "governance_notice": GOVERNANCE_NOTICE}, [
            ("当前生效模型与验证报告", "/api/triclass/models/latest"),
            ("三分类模型预测", "/api/triclass/predict"),
        ], [page("triclass", "打开三分类模型"), *([portrait_action(sid)] if sid else [])])
    if tool == "student_process_attribution":
        data = build_student_process_insight(db, actor, sid, include_attribution=True)
        return result(data, [("培养过程与归因", f"/api/process-insights/students/{sid}")], [portrait_action(sid)])
    if tool == "thesis_blind_review_summary":
        return thesis_summary(db, actor, student, plan.paper_version_id)
    if tool == "knowledge_base_search":
        if not set(roles).intersection(ROLES - {"student"}):
            raise PermissionError
        query = urlencode({"q": plan.query_text})
        return result({"items": retrieve_rag_context(db, plan.query_text, top_k=4)}, [
            ("评价知识库检索", f"/api/knowledge/search?{query}"),
        ], [page("knowledge_base", "打开评价知识库")])
    if tool == "journal_citation_lookup":
        if not set(roles).intersection(ROLES - {"student"}):
            raise PermissionError
        catalogue = journal_catalogue(db, plan.journal_query)
        items = catalogue["items"][:10]
        links = [("期刊知识库", "/api/journal-knowledge?" + urlencode({"q": plan.journal_query}))]
        papers = []
        if admin or has_category_grant(db, actor, "research_papers", "analyze"):
            papers = citation_papers(db, actor, roles, student_id=sid, require_analysis=True)["items"]
            if plan.journal_query:
                query = plan.journal_query.casefold()
                papers = [row for row in papers if any(query in str(row[key]).casefold() for key in ("journal", "title", "doi"))]
            papers = sorted((row for row in papers if row["citation_count"] is not None),
                            key=lambda row: -row["citation_count"])[:10]
            links.append(("论文引用量", "/api/journal-knowledge/citations/papers"))
        return result({"journals": items, "papers": papers}, links,
                      [page("journal_knowledge", "打开期刊知识库")])
    assert tool == "platform_params_and_quality"
    if plan.section == "completeness" and not admin:
        raise PermissionError
    data, links, actions = {}, [], []
    if plan.section != "completeness":
        if not admin and not has_category_grant(db, actor, "talent_evaluation", "view"):
            raise PermissionError
        snapshot = params_snapshot(db)
        data["params"] = {key: snapshot[key] for key in ("version", "weights", "top_threshold", "warning_threshold")}
        if admin:
            links.append(("当前评价参数", "/api/evaluation/params"))
            actions.append(page("eval_params", "打开评价参数"))
    if plan.section != "params":
        if admin:
            data["completeness"] = completeness_report(db)
            links.append(("数据导入完整性", "/api/import-wizard/completeness"))
            actions.append(page("import_wizard", "打开导入向导"))
        else:
            data["notice"] = "导入完整性总检需平台管理员权限。"
    return result(data, links, actions)

