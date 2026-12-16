"""Item 8 (Blind-review -> Mentor Group academic ability & student potential)
and Item 9 (Multi-source comprehensive thesis quality evaluation with papers, patents, OpenAlex & RAG).
"""
from __future__ import annotations

import json
import sqlite3
import urllib.parse
import urllib.request
from collections import defaultdict
from collections.abc import Callable
from http.client import HTTPException as HTTPClientError
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request

from aqp.authorization import allowed, has_category_grant, student_allowed
from aqp.knowledge_base import retrieve_rag_context
from aqp.mentor_groups import relation_allowed
from aqp.model_connection import ensure_model_ready, invoke_model
from aqp.store import audit, connection, memo

REVIEW_OPERATIONS = (("papers", "view"), ("papers", "analyze"), ("basic", "identity"))


def _review_scope_allowed(db: sqlite3.Connection, actor: int, student_id: int) -> bool:
    student = db.execute(
        "SELECT * FROM students WHERE id=? AND active=1", (student_id,)
    ).fetchone()
    return student is not None and student_allowed(db, actor, student_id) and all(
        allowed(db, actor, category, operation, student["college"], student["major"])
        for category, operation in REVIEW_OPERATIONS
    )


def _search_related_literature(title: str, top_k: int = 3) -> list[dict[str, Any]]:
    try:
        url = (
            f"https://api.openalex.org/works?per-page={top_k}&sort=cited_by_count:desc&search="
            + urllib.parse.quote(title.strip()[:120])
        )
        req = urllib.request.Request(url, headers={"User-Agent": "AQP-PGS/1.0 (mailto:research@tongji.edu.cn)"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        out = []
        for w in (data.get("results") or [])[:top_k]:
            out.append(
                {
                    "title": str(w.get("title") or ""),
                    "year": w.get("publication_year"),
                    "cited_by_count": int(w.get("cited_by_count", 0)),
                    "source": "OpenAlex",
                }
            )
        return out
    except (OSError, HTTPClientError, ValueError, TypeError, AttributeError, OverflowError, RecursionError):
        return []


def _blind_evidence(db):
    def load():
        group_scores = {
            int(r["group_id"]): float(r["score"])
            for r in db.execute(
                "SELECT group_id, AVG(score) AS score FROM stage_simulation_group_scores GROUP BY group_id"
            )
        }
        # Latest standard blind review per student
        rev_rows = db.execute(
            """SELECT pv.student_id, pv.covered_student_ids, r.overall_score, r.result
               FROM paper_thesis_reviews r
               JOIN paper_versions pv ON pv.id = r.version_id
               WHERE r.status = 'succeeded' AND r.overall_score IS NOT NULL
               ORDER BY r.id DESC"""
        ).fetchall()
        student_blind = {}
        for r in rev_rows:
            try:
                res_obj = json.loads(r["result"]) if isinstance(r["result"], str) else {}
            except (ValueError, RecursionError):
                res_obj = {}
            role = res_obj.get("review_role") if isinstance(res_obj, dict) else None
            if role and role != "standard":
                continue
            sid = int(r["student_id"])
            if sid not in student_blind:
                student_blind[sid] = (float(r["overall_score"]), r["covered_student_ids"])
        return group_scores, student_blind
    return memo(db, "mentor_group_blind_evidence", load)


def visible_student_blind_score(db, actor, student, student_id):
    evidence = _blind_evidence(db)[1].get(student_id)
    if not evidence or not allowed(db, actor, "blind_reviews", "view", student["college"], student["major"]):
        return None
    score, coverage = evidence
    try:
        covered = json.loads(coverage)
    except (TypeError, ValueError):
        return None
    if not isinstance(covered, list):
        return None
    # Legacy single-student reviews may have an empty coverage list.
    for sid in covered or [student_id]:
        if type(sid) is not int or not student_allowed(db, actor, sid):
            return None
        row = memo(db, ("active_student_row", sid), lambda sid=sid: db.execute(
            "SELECT * FROM students WHERE id=? AND active=1", (sid,),
        ).fetchone())
        if row is None or not allowed(db, actor, "blind_reviews", "view", row["college"], row["major"]):
            return None
    return score


def compute_mentor_group_blind_ability(db, group_id, visible_scores):
    group_scores, _ = _blind_evidence(db)
    scores = [score for score in visible_scores if score is not None]
    mean = round(sum(scores) / len(scores), 1) if scores else None
    base = group_scores.get(group_id, 80.0)
    index = round(0.65 * mean + 0.35 * base if mean is not None else base, 1)
    return {
        "base_group_score": base, "reviewed_count": len(scores), "mean_blind_score": mean,
        "excellent_rate": round(sum(score >= 85 for score in scores) / len(scores) * 100, 1) if scores else None,
        "ability_index": index,
        "potential_tag": "高发展潜力导师组" if index >= 86 else "稳健发展导师组" if index >= 78 else "需重点帮扶导师组",
    }


def register_thesis_insights(
    app: FastAPI,
    path: Path,
    current: Callable[[sqlite3.Connection, Request], tuple[sqlite3.Row, str]],
) -> None:
    @app.get("/api/thesis-insights/mentor-groups")
    def mentor_group_blind_ability(request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            if not all(
                has_category_grant(db, actor["id"], category, operation)
                for category in ("basic", "mentor_groups", "talent_evaluation")
                for operation in ("view", "identity", "analyze")
            ):
                audit(db, actor["id"], "thesis_insights.mentor_groups", "mentor-groups", "denied")
                db.commit()
                raise HTTPException(403, "导师组盲审能力查看授权不足")
            groups = {
                int(r["id"]): dict(r)
                for r in db.execute("SELECT id, group_number, name, college, major FROM research_groups")
            }
            rel_rows = db.execute(
                """SELECT r.group_id, r.mentor_id, s.id AS student_id,
                          s.name, s.student_number, s.level, s.college, s.major
                   FROM mentor_group_relations r
                   JOIN students s ON s.id = r.student_id"""
            ).fetchall()
            group_students: dict[int, list[dict[str, Any]]] = defaultdict(list)
            seen_pair: set[tuple[int, int]] = set()
            for row in rel_rows:
                gid, sid = int(row["group_id"]), int(row["student_id"])
                if (gid, sid) in seen_pair:
                    continue
                if not all(
                    relation_allowed(db, actor["id"], op, row)
                    for op in ("view", "identity", "analyze")
                ):
                    continue
                seen_pair.add((gid, sid))
                show_identity = allowed(
                    db, actor["id"], "basic", "identity", row["college"], row["major"]
                )
                group_students[gid].append(
                    {
                        "student_id": sid,
                        "name": row["name"] if show_identity else "",
                        "student_number": row["student_number"] if show_identity else "",
                        "level": row["level"],
                        "blind_score": visible_student_blind_score(db, actor["id"], row, sid),
                    }
                )

            ranked = []
            for gid, g in groups.items():
                if not allowed(db, actor["id"], "mentor_groups", "view", g["college"], g["major"]):
                    continue
                stus = group_students.get(gid, [])
                ability = compute_mentor_group_blind_ability(db, gid, [student["blind_score"] for student in stus])
                ranked.append(
                    {
                        "group_id": gid,
                        "group_number": g["group_number"],
                        "group_name": g["name"],
                        "college": g["college"],
                        "major": g["major"],
                        "student_count": len(stus),
                        **{key: value for key, value in ability.items() if key != "base_group_score"},
                        "students": stus,
                    }
                )
            ranked.sort(key=lambda item: float(item["ability_index"]), reverse=True)
            for idx, item in enumerate(ranked, 1):
                item["rank"] = idx
            audit(db, actor["id"], "thesis_insights.mentor_groups", "mentor-groups")
            db.commit()
            return {"items": ranked, "total": len(ranked)}

    @app.post("/api/thesis-insights/comprehensive-review/{version_id}")
    def comprehensive_thesis_review(version_id: int, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            pv = db.execute(
                """SELECT pv.id, pv.version, pv.student_id, pv.covered_student_ids, pv.title, s.name AS student_name, s.major, s.level
                   FROM paper_versions pv
                   LEFT JOIN students s ON s.id = pv.student_id
                   WHERE pv.id = ?""",
                (version_id,),
            ).fetchone()
            if pv is None:
                raise HTTPException(404, "未找到该学位论文版本")
            sid = int(pv["student_id"])
            covered_ids = json.loads(pv["covered_student_ids"] or "[]") or [sid]
            title = str(pv["title"] or "")

            def _covered_review_allowed(conn: sqlite3.Connection, actor_id: int) -> bool:
                return all(_review_scope_allowed(conn, actor_id, int(cid)) for cid in covered_ids)

            def _covered_blind_allowed(conn: sqlite3.Connection, actor_id: int) -> bool:
                for cid in covered_ids:
                    st = conn.execute(
                        "SELECT college, major FROM students WHERE id=? AND active=1", (int(cid),)
                    ).fetchone()
                    if st is None or not allowed(
                        conn, actor_id, "blind_reviews", "analyze", st["college"], st["major"]
                    ):
                        return False
                return True

            def deny_review(reason: str) -> HTTPException:
                audit(db, actor["id"], "thesis_insights.review", f"version:{version_id}", "denied")
                db.commit()
                return HTTPException(403, reason)

            if not _covered_review_allowed(db, actor["id"]):
                raise deny_review("论文综合评审授权不足")
            blind_scope = _covered_blind_allowed(db, actor["id"])

            from aqp.stage_scoring import stage_portrait
            try:
                p_data = stage_portrait(db, actor["id"], sid)
            except PermissionError:
                raise deny_review("论文综合评审授权不足") from None
            all_research = (p_data or {}).get("research_scores", [])
            student_papers = [
                {"title": r.get("title", ""), "kind": r.get("kind", ""), "role": r.get("role", ""), "points": r.get("personal")}
                for r in all_research
                if "专利" not in str(r.get("kind", ""))
            ]
            student_patents = [
                str(r.get("title") or r.get("key") or "已登记专利")
                for r in all_research
                if "专利" in str(r.get("kind", ""))
            ]

            # Latest succeeded standard blind review, only within blind-review authority.
            blind_summary = None
            for rev in (
                db.execute(
                    "SELECT overall_score, summary, result FROM paper_thesis_reviews WHERE version_id=? AND status='succeeded' ORDER BY id DESC",
                    (version_id,),
                ).fetchall()
                if blind_scope
                else []
            ):
                try:
                    res_obj = json.loads(rev["result"]) if isinstance(rev["result"], str) else {}
                except (ValueError, RecursionError):
                    res_obj = {}
                role = res_obj.get("review_role") if isinstance(res_obj, dict) else None
                if role and role != "standard":
                    continue
                blind_summary = {"overall_score": rev["overall_score"], "summary": rev["summary"]}
                break

            rag_hits = retrieve_rag_context(db, f"{pv['level'] or ''} 学位论文 科学问题 创新点 撰写质量 盲审", top_k=3)

        # Recheck authorization before any external dispatch (OpenAlex or model).
        with connection(path) as db:
            actor, _ = current(db, request)
            if not _covered_review_allowed(db, actor["id"]):
                audit(db, actor["id"], "thesis_insights.review", f"version:{version_id}", "denied")
                db.commit()
                raise HTTPException(403, "论文综合评审授权已变更，未发送外部请求")
        ensure_model_ready(path, "review", require_external_review_text=True)
        related_lit = _search_related_literature(title, top_k=3)
        prompt = (
            "你是高校学位评定委员会资深评审专家。请综合该生的学位论文题名与盲审概况、在读期间已发表论文与专利成果、OpenAlex 同主题高引文献以及知识库 RAG 评审标准，"
            "从「科学问题」「创新点」「撰写质量」「成果支撑度」四个维度给出综合质量评价。\n"
            "请只返回 JSON 对象：{\"overall_score\": 0-100数字, \"verdict\": \"优秀学位论文潜力|良好·同意答辩|合格·修改后答辩|需大修重审\", "
            "\"summary\": \"3-4句综合评语\", \"dimensions\": ["
            "{\"name\": \"科学问题\", \"score\": 0-100, \"comment\": \"...\"},"
            "{\"name\": \"创新点\", \"score\": 0-100, \"comment\": \"...\"},"
            "{\"name\": \"撰写质量\", \"score\": 0-100, \"comment\": \"...\"},"
            "{\"name\": \"成果支撑度\", \"score\": 0-100, \"comment\": \"...\"}"
            "]}\n"
            + "输入事实："
            + json.dumps(
                {
                    "thesis_title": title,
                    "level": pv["level"],
                    "major": pv["major"],
                    "blind_review": blind_summary,
                    "published_papers": student_papers,
                    "patents": student_patents,
                    "related_literature_openalex": related_lit,
                    "rag_standards": [{"title": h["doc_title"], "content": h["content"]} for h in rag_hits],
                },
                ensure_ascii=False,
            )
        )
        external_prompt = (
            "你是高校学位评定委员会资深评审专家。请仅依据下方脱敏结构化统计事实，从「科学问题」「创新点」「撰写质量」「成果支撑度」四个维度给出模拟综合质量评价。\n"
            "请只返回 JSON 对象：{\"overall_score\": 0-100数字, \"verdict\": \"优秀学位论文潜力|良好·同意答辩|合格·修改后答辩|需大修重审\", "
            "\"summary\": \"3-4句综合评语\", \"dimensions\": ["
            "{\"name\": \"科学问题\", \"score\": 0-100, \"comment\": \"...\"},"
            "{\"name\": \"创新点\", \"score\": 0-100, \"comment\": \"...\"},"
            "{\"name\": \"撰写质量\", \"score\": 0-100, \"comment\": \"...\"},"
            "{\"name\": \"成果支撑度\", \"score\": 0-100, \"comment\": \"...\"}"
            "]}\n"
            + "脱敏模拟事实："
            + json.dumps(
                {
                    "level": pv["level"],
                    "major": pv["major"],
                    "blind_review_score": blind_summary.get("overall_score") if isinstance(blind_summary, dict) else None,
                    "published_paper_count": len(student_papers),
                    "patent_count": len(student_patents),
                    "related_literature_count": len(related_lit),
                    "rag_standard_count": len(rag_hits),
                },
                ensure_ascii=False,
            )
        )
        # Recheck before dispatching to model.
        with connection(path) as db:
            actor, _ = current(db, request)
            if not _covered_review_allowed(db, actor["id"]) or (
                blind_summary is not None and not _covered_blind_allowed(db, actor["id"])
            ):
                audit(db, actor["id"], "thesis_insights.review", f"version:{version_id}", "denied")
                db.commit()
                raise HTTPException(403, "论文综合评审授权已变更，未外发模型")
        raw = invoke_model(path, "review", prompt, external_review_text=external_prompt)
        try:
            parsed = json.loads(raw)
        except (ValueError, RecursionError):
            parsed = None
        if not isinstance(parsed, dict):
            parsed = {
                "overall_score": None,
                "verdict": "模型响应格式异常 · 请重试",
                "summary": raw[:360],
                "dimensions": [],
            }
        # Recheck before delivering model output; a revoked scope never sees results.
        with connection(path) as db:
            actor, _ = current(db, request)
            if not _covered_review_allowed(db, actor["id"]) or (
                blind_summary is not None and not _covered_blind_allowed(db, actor["id"])
            ):
                audit(db, actor["id"], "thesis_insights.review", f"version:{version_id}", "denied")
                db.commit()
                raise HTTPException(403, "论文综合评审授权已变更，结果未返回")
            audit(
                db,
                actor["id"],
                "thesis_insights.review",
                f"version:{version_id}",
                details={"openalex_hits": len(related_lit), "blind_review": bool(blind_summary)},
            )
            db.commit()
        return {
            "version_id": version_id,
            "title": title,
            "student_name": pv["student_name"],
            "published_papers": student_papers,
            "patents": student_patents,
            "related_literature": related_lit,
            "rag_standards": [{"title": h["doc_title"], "content": h["content"]} for h in rag_hits],
            "evaluation": parsed,
        }
